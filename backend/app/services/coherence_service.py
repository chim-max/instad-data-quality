"""Phase 2 coherence rules — deterministic cross-field / range checks."""

from __future__ import annotations

import re

import pandas as pd

from app.services.anomaly_service import DetectedAnomaly


AGE_RE = re.compile(r"(^|_)(age|AGE|Age)(_|$)|âge|AGE_ANS", re.IGNORECASE)
SIZE_RE = re.compile(r"taille|menage|household|HHSIZE|nbre|nb_", re.IGNORECASE)
INCOME_RE = re.compile(r"revenu|income|salaire", re.IGNORECASE)


class CoherenceService:
    """Lightweight business-style rules (no auto-correction)."""

    def __init__(self, max_detail_rows: int = 25):
        self.max_detail_rows = max_detail_rows

    def detect_all(self, df: pd.DataFrame) -> list[DetectedAnomaly]:
        results: list[DetectedAnomaly] = []
        results.extend(self._impossible_ages(df))
        results.extend(self._non_positive_sizes(df))
        results.extend(self._negative_incomes(df))
        results.extend(self._student_age_rule(df))
        n_err = sum(1 for a in results if a.severity == "error" and a.category == "incoherence")
        results.append(
            DetectedAnomaly(
                category="coherence_summary",
                severity="to_verify",
                explanation=(
                    f"Contrôle de cohérence exécuté : {n_err} anomalie(s) de règle métier."
                ),
                proposed_action="verify",
                method="coherence_summary",
                extra={"coherence_active": True, "incoherence_count": n_err},
            )
        )
        return results

    def _impossible_ages(self, df: pd.DataFrame) -> list[DetectedAnomaly]:
        results: list[DetectedAnomaly] = []
        for col in df.columns:
            if not AGE_RE.search(str(col)):
                continue
            series = pd.to_numeric(df[col], errors="coerce")
            bad = series.notna() & ((series < 0) | (series > 120))
            if not bad.any():
                continue
            idxs = df.index[bad].tolist()
            results.append(
                DetectedAnomaly(
                    category="incoherence",
                    severity="error",
                    column_name=str(col),
                    explanation=(
                        f"La colonne « {col} » contient {len(idxs)} âge(s) impossible(s) "
                        f"(hors intervalle 0–120)."
                    ),
                    proposed_action="correct",
                    method="age_range",
                    extra={"row_indices": idxs[:100], "invalid_count": len(idxs)},
                )
            )
            for idx in idxs[: self.max_detail_rows]:
                results.append(
                    DetectedAnomaly(
                        category="incoherence",
                        severity="error",
                        column_name=str(col),
                        row_index=int(idx),
                        current_value=str(df.at[idx, col]),
                        explanation=f"Âge impossible à la ligne {int(idx) + 1} (colonne « {col} »).",
                        proposed_action="correct",
                        method="age_range",
                    )
                )
        return results

    def _non_positive_sizes(self, df: pd.DataFrame) -> list[DetectedAnomaly]:
        results: list[DetectedAnomaly] = []
        for col in df.columns:
            if not SIZE_RE.search(str(col)):
                continue
            series = pd.to_numeric(df[col], errors="coerce")
            bad = series.notna() & (series <= 0)
            if not bad.any():
                continue
            idxs = df.index[bad].tolist()
            results.append(
                DetectedAnomaly(
                    category="incoherence",
                    severity="error",
                    column_name=str(col),
                    explanation=(
                        f"La colonne « {col} » contient {len(idxs)} valeur(s) ≤ 0 "
                        f"(taille / effectif attendu positif)."
                    ),
                    proposed_action="correct",
                    method="positive_size",
                    extra={"invalid_count": len(idxs)},
                )
            )
        return results

    def _negative_incomes(self, df: pd.DataFrame) -> list[DetectedAnomaly]:
        results: list[DetectedAnomaly] = []
        for col in df.columns:
            if not INCOME_RE.search(str(col)):
                continue
            series = pd.to_numeric(df[col], errors="coerce")
            bad = series.notna() & (series < 0)
            if not bad.any():
                continue
            idxs = df.index[bad].tolist()
            results.append(
                DetectedAnomaly(
                    category="incoherence",
                    severity="error",
                    column_name=str(col),
                    explanation=f"La colonne « {col} » contient {len(idxs)} revenu(s) négatif(s).",
                    proposed_action="correct",
                    method="non_negative_income",
                    extra={"invalid_count": len(idxs)},
                )
            )
        return results

    def _student_age_rule(self, df: pd.DataFrame) -> list[DetectedAnomaly]:
        """If statut + age exist (synthetic INSTAD samples): étudiant > 35 → incoherence."""
        statut_col = next((c for c in df.columns if str(c).lower() in {"statut", "status"}), None)
        age_col = next((c for c in df.columns if AGE_RE.search(str(c))), None)
        if not statut_col or not age_col:
            return []
        ages = pd.to_numeric(df[age_col], errors="coerce")
        statut = df[statut_col].astype(str).str.lower()
        mask = statut.str.contains("étudi|etudi|student", na=False) & ages.notna() & (ages > 35)
        if not mask.any():
            return []
        idxs = df.index[mask].tolist()
        return [
            DetectedAnomaly(
                category="incoherence",
                severity="error",
                column_name=str(age_col),
                explanation=(
                    f"{len(idxs)} ligne(s) avec statut étudiant et âge > 35 "
                    f"(règle de cohérence inter-colonnes)."
                ),
                proposed_action="verify",
                method="student_age_cross",
                extra={"row_indices": idxs[:100], "invalid_count": len(idxs)},
            )
        ]
