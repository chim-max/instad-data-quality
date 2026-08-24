"""Phase 2 outlier detection — IQR + Isolation Forest (explicable, perf-tuned)."""

from __future__ import annotations

import re

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from app.services.anomaly_service import DetectedAnomaly


ID_LIKE = re.compile(
    r"(^id$|identifiant|numseq|numero|code_|\buid\b|uuid|gps_|lat|lon|telephone|tel_|nom_|prenom)",
    re.IGNORECASE,
)


class OutlierService:
    def __init__(
        self,
        max_detail_rows: int = 12,
        max_columns_iqr: int = 8,
        max_if_rows: int = 4000,
        max_if_features: int = 8,
        n_estimators: int = 40,
    ):
        self.max_detail_rows = max_detail_rows
        self.max_columns_iqr = max_columns_iqr
        self.max_if_rows = max_if_rows
        self.max_if_features = max_if_features
        self.n_estimators = n_estimators

    def detect_all(
        self,
        df: pd.DataFrame,
        columns: list[str] | None = None,
        exclude: set[str] | None = None,
    ) -> list[DetectedAnomaly]:
        results: list[DetectedAnomaly] = []
        excluded = exclude or set()
        numeric_cols = columns or self._numeric_columns(df)
        numeric_cols = [c for c in numeric_cols if c not in excluded]
        continuous_cols = self._continuous_columns(df, numeric_cols)

        if not numeric_cols:
            results.append(
                DetectedAnomaly(
                    category="outlier_summary",
                    severity="to_verify",
                    explanation=(
                        "Contrôle atypiques non applicable : aucune variable numérique "
                        "exploitable (hors identifiants). IQR / Isolation Forest non lancés."
                    ),
                    proposed_action="verify",
                    method="outlier_summary",
                    extra={"outliers_active": False, "reason": "no_numeric"},
                )
            )
            return results

        iqr_cols = continuous_cols[: self.max_columns_iqr] or numeric_cols[: self.max_columns_iqr]
        results.extend(self.detect_iqr(df, iqr_cols))
        results.extend(self.detect_isolation_forest(df, continuous_cols or numeric_cols))

        iqr_n = sum(1 for a in results if a.category == "outlier_iqr" and a.row_index is None)
        if_n = sum(1 for a in results if a.category == "outlier_iforest" and a.row_index is None)
        results.append(
            DetectedAnomaly(
                category="outlier_summary",
                severity="to_verify",
                explanation=(
                    "Contrôle atypiques exécuté. "
                    f"IQR : {iqr_n} variable(s) signalée(s) · "
                    f"Isolation Forest : {'oui' if if_n else 'aucun cluster atypique'}. "
                    "Sévérité « À vérifier » (pas une erreur certaine) — "
                    "à confirmer par un agent humain."
                ),
                proposed_action="verify",
                method="outlier_summary",
                extra={
                    "outliers_active": True,
                    "iqr_variable_count": iqr_n,
                    "iforest_triggered": bool(if_n),
                    "features_considered": (continuous_cols or numeric_cols)[:12],
                },
            )
        )
        return results

    def detect_iqr(self, df: pd.DataFrame, columns: list[str]) -> list[DetectedAnomaly]:
        results: list[DetectedAnomaly] = []
        for col in columns:
            series = pd.to_numeric(df[col], errors="coerce")
            clean = series.dropna()
            if len(clean) < 8:
                continue
            if len(clean) > 20_000:
                clean = clean.sample(n=20_000, random_state=42)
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
                        f"Atypique univarié (IQR) sur « {col} » : {len(idxs)} ligne(s) "
                        f"hors de l’intervalle [{low:.2f} ; {high:.2f}]. "
                        f"Argument : Q1={q1:.2f}, Q3={q3:.2f}, IQR={iqr:.2f}, "
                        f"seuil = Q1−1,5×IQR / Q3+1,5×IQR. "
                        "Ce n’est pas une erreur certaine : valeur extrême possible ou erreur de saisie."
                    ),
                    proposed_action="verify",
                    method="iqr_1_5",
                    extra={
                        "invalid_count": len(idxs),
                        "q1": q1,
                        "q3": q3,
                        "iqr": iqr,
                        "low": low,
                        "high": high,
                        "row_indices": idxs[:50],
                        "rule": "valeur < Q1-1.5*IQR ou valeur > Q3+1.5*IQR",
                    },
                )
            )
            for idx in idxs[: self.max_detail_rows]:
                val = series.loc[idx]
                side = "basse" if float(val) < low else "haute"
                results.append(
                    DetectedAnomaly(
                        category="outlier_iqr",
                        severity="to_verify",
                        column_name=str(col),
                        row_index=int(idx),
                        current_value=str(df.at[idx, col]),
                        explanation=(
                            f"Ligne {int(idx) + 1} · colonne « {col} » = {val} "
                            f"(extrémité {side} hors [{low:.2f} ; {high:.2f}]). "
                            "À vérifier avant correction."
                        ),
                        proposed_action="verify",
                        method="iqr_1_5",
                        extra={"low": low, "high": high, "side": side},
                    )
                )
        return results

    def detect_isolation_forest(self, df: pd.DataFrame, columns: list[str]) -> list[DetectedAnomaly]:
        cols = [c for c in columns if c in df.columns]
        if len(cols) < 2 or len(df) < 15:
            return []

        usable = cols[: self.max_if_features]
        work = df
        sampled = False
        if len(df) > self.max_if_rows:
            work = df.sample(n=self.max_if_rows, random_state=42)
            sampled = True

        frame = work[usable].apply(pd.to_numeric, errors="coerce")
        usable = [c for c in usable if int(frame[c].notna().sum()) >= 10]
        if len(usable) < 2:
            return []

        matrix = np.array(frame[usable].to_numpy(dtype=float), copy=True)
        col_medians = np.nanmedian(matrix, axis=0)
        col_scales = np.nanstd(matrix, axis=0)
        col_scales = np.where(col_scales < 1e-9, 1.0, col_scales)
        inds = np.where(np.isnan(matrix))
        if inds[0].size:
            matrix[inds] = np.take(col_medians, inds[1])

        model = IsolationForest(
            n_estimators=self.n_estimators,
            contamination=0.05,
            random_state=42,
            n_jobs=1,
            max_samples=min(256, len(matrix)),
        )
        preds = model.fit_predict(matrix)
        scores = model.decision_function(matrix)
        index_labels = list(work.index)
        outlier_pos = [i for i, p in enumerate(preds) if p == -1]
        if not outlier_pos:
            return []

        outlier_idx = [int(index_labels[i]) for i in outlier_pos]
        sample_note = f" (échantillon {len(work)}/{len(df)} lignes)" if sampled else ""
        results = [
            DetectedAnomaly(
                category="outlier_iforest",
                severity="to_verify",
                explanation=(
                    f"Atypique multivarié (Isolation Forest) : {len(outlier_idx)} ligne(s) "
                    f"inhabituelle(s) au regard de la combinaison des colonnes "
                    f"{', '.join(usable)}{sample_note}. "
                    "Argument : le modèle isole les points peu denses dans l’espace "
                    "multidimensionnel (contamination≈5 %). "
                    "Pas une erreur certaine — peut être un profil rare légitime."
                ),
                proposed_action="verify",
                method="isolation_forest",
                extra={
                    "invalid_count": len(outlier_idx),
                    "features": usable,
                    "row_indices": outlier_idx[:50],
                    "sampled": sampled,
                    "sample_size": len(work),
                    "rule": "IsolationForest contamination=0.05 sur combinaison de variables",
                },
            )
        ]
        for pos in outlier_pos[: self.max_detail_rows]:
            orig_i = int(index_labels[pos])
            z = (matrix[pos] - col_medians) / col_scales
            top = sorted(
                ((usable[j], float(matrix[pos][j]), float(z[j])) for j in range(len(usable))),
                key=lambda t: abs(t[2]),
                reverse=True,
            )[:3]
            drivers = ", ".join(f"{name}={val:.3g} (écart≈{zval:.1f}σ)" for name, val, zval in top)
            results.append(
                DetectedAnomaly(
                    category="outlier_iforest",
                    severity="to_verify",
                    row_index=orig_i,
                    explanation=(
                        f"Ligne {orig_i + 1} atypique (Isolation Forest, score={float(scores[pos]):.3f}). "
                        f"Variables les plus contributives : {drivers}. "
                        "Vérifier la cohérence de cette combinaison de réponses."
                    ),
                    proposed_action="verify",
                    method="isolation_forest",
                    extra={
                        "score": float(scores[pos]),
                        "drivers": [
                            {"column": n, "value": v, "z": zval} for n, v, zval in top
                        ],
                        "features": usable,
                    },
                )
            )
        return results

    def _numeric_columns(self, df: pd.DataFrame) -> list[str]:
        cols: list[str] = []
        for col in df.columns:
            if ID_LIKE.search(str(col)):
                continue
            series = df[col]
            if pd.api.types.is_numeric_dtype(series):
                if series.notna().sum() >= 5 and series.nunique(dropna=True) >= 3:
                    cols.append(str(col))
                continue
            sample = series.dropna().head(200)
            if sample.empty:
                continue
            converted = pd.to_numeric(sample, errors="coerce")
            if converted.notna().mean() < 0.8:
                continue
            full = pd.to_numeric(series, errors="coerce")
            if full.notna().sum() >= 5 and full.nunique(dropna=True) >= 3:
                cols.append(str(col))
        return cols

    @staticmethod
    def _continuous_columns(df: pd.DataFrame, numeric_cols: list[str]) -> list[str]:
        """Prefer higher-cardinality numerics (better for IQR / IF than 1/2/3 codes)."""
        ranked: list[tuple[int, str]] = []
        for col in numeric_cols:
            series = pd.to_numeric(df[col], errors="coerce")
            nunique = int(series.nunique(dropna=True))
            if nunique < 4:
                continue
            ranked.append((nunique, col))
        ranked.sort(reverse=True)
        return [c for _, c in ranked]
