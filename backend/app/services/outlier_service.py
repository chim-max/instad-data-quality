"""Phase 2 outlier detection — IQR (univariate) + Isolation Forest (multivariate)."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from app.services.anomaly_service import DetectedAnomaly


class OutlierService:
    def __init__(self, max_detail_rows: int = 20, max_columns_iqr: int = 12):
        self.max_detail_rows = max_detail_rows
        self.max_columns_iqr = max_columns_iqr

    def detect_all(self, df: pd.DataFrame) -> list[DetectedAnomaly]:
        results: list[DetectedAnomaly] = []
        numeric_cols = self._numeric_columns(df)
        if not numeric_cols:
            return results

        results.extend(self.detect_iqr(df, numeric_cols))
        results.extend(self.detect_isolation_forest(df, numeric_cols))

        flagged = sum(
            1
            for a in results
            if a.category in {"outlier_iqr", "outlier_iforest"} and a.row_index is None
        )
        if flagged:
            results.append(
                DetectedAnomaly(
                    category="outlier_summary",
                    severity="to_verify",
                    explanation=(
                        "Contrôle des valeurs atypiques activé (IQR + Isolation Forest). "
                        "Les signalements sont en « à vérifier » (faux positifs possibles)."
                    ),
                    proposed_action="verify",
                    method="outlier_summary",
                    extra={"outliers_active": True, "summary_count": flagged},
                )
            )
        return results

    def detect_iqr(self, df: pd.DataFrame, columns: list[str] | None = None) -> list[DetectedAnomaly]:
        results: list[DetectedAnomaly] = []
        cols = (columns or self._numeric_columns(df))[: self.max_columns_iqr]
        for col in cols:
            series = pd.to_numeric(df[col], errors="coerce")
            clean = series.dropna()
            if len(clean) < 8:
                continue
            q1 = float(clean.quantile(0.25))
            q3 = float(clean.quantile(0.75))
            iqr = q3 - q1
            if iqr == 0:
                continue
            low, high = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            mask = series.notna() & ((series < low) | (series > high))
            if not mask.any():
                continue
            idxs = df.index[mask].tolist()
            results.append(
                DetectedAnomaly(
                    category="outlier_iqr",
                    severity="to_verify",
                    column_name=str(col),
                    explanation=(
                        f"IQR sur « {col} » : {len(idxs)} valeur(s) hors "
                        f"[{low:.2f} ; {high:.2f}] (Q1={q1:.2f}, Q3={q3:.2f})."
                    ),
                    proposed_action="verify",
                    method="iqr_1_5",
                    extra={
                        "invalid_count": len(idxs),
                        "q1": q1,
                        "q3": q3,
                        "low": low,
                        "high": high,
                        "row_indices": idxs[:100],
                    },
                )
            )
            for idx in idxs[: self.max_detail_rows]:
                results.append(
                    DetectedAnomaly(
                        category="outlier_iqr",
                        severity="to_verify",
                        column_name=str(col),
                        row_index=int(idx),
                        current_value=str(df.at[idx, col]),
                        explanation=(
                            f"Valeur atypique (IQR) à la ligne {int(idx) + 1} "
                            f"dans « {col} »."
                        ),
                        proposed_action="verify",
                        method="iqr_1_5",
                    )
                )
        return results

    def detect_isolation_forest(
        self,
        df: pd.DataFrame,
        columns: list[str] | None = None,
    ) -> list[DetectedAnomaly]:
        cols = columns or self._numeric_columns(df)
        if len(cols) < 2 or len(df) < 15:
            return []

        frame = df[cols].apply(pd.to_numeric, errors="coerce")
        # Drop columns that are almost empty
        usable = [c for c in cols if frame[c].notna().sum() >= 10]
        if len(usable) < 2:
            return []
        matrix = np.array(frame[usable].to_numpy(dtype=float), copy=True)
        # Simple median imputation for IF only (does not mutate working file)
        col_medians = np.nanmedian(matrix, axis=0)
        inds = np.where(np.isnan(matrix))
        if inds[0].size:
            matrix[inds] = np.take(col_medians, inds[1])

        model = IsolationForest(
            n_estimators=100,
            contamination=0.05,
            random_state=42,
            n_jobs=1,
        )
        preds = model.fit_predict(matrix)
        scores = model.decision_function(matrix)
        outlier_idx = [int(i) for i, p in enumerate(preds) if p == -1]
        if not outlier_idx:
            return []

        results = [
            DetectedAnomaly(
                category="outlier_iforest",
                severity="to_verify",
                explanation=(
                    f"Isolation Forest : {len(outlier_idx)} ligne(s) atypique(s) "
                    f"sur {len(usable)} variable(s) numériques (contamination≈5 %)."
                ),
                proposed_action="verify",
                method="isolation_forest",
                extra={
                    "invalid_count": len(outlier_idx),
                    "features": usable,
                    "row_indices": outlier_idx[:100],
                },
            )
        ]
        for i in outlier_idx[: self.max_detail_rows]:
            results.append(
                DetectedAnomaly(
                    category="outlier_iforest",
                    severity="to_verify",
                    row_index=i,
                    explanation=(
                        f"Ligne {i + 1} signalée par Isolation Forest "
                        f"(score={float(scores[i]):.3f})."
                    ),
                    proposed_action="verify",
                    method="isolation_forest",
                    extra={"score": float(scores[i])},
                )
            )
        return results

    @staticmethod
    def _numeric_columns(df: pd.DataFrame) -> list[str]:
        cols: list[str] = []
        for col in df.columns:
            series = pd.to_numeric(df[col], errors="coerce")
            if series.notna().sum() >= 5 and series.nunique(dropna=True) >= 3:
                cols.append(str(col))
        return cols
