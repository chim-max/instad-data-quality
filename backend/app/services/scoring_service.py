"""Transparent quality score on 100.

Phase 1: completeness + uniqueness.
Phase 2 (partial): validity active when SPSS domain checks ran.
"""

from __future__ import annotations

from app.core.config import Settings
from app.schemas.analysis import DatasetProfile, ScoreBreakdown
from app.services.anomaly_service import DetectedAnomaly


class ScoringService:
    def __init__(self, settings: Settings):
        self.settings = settings

    def compute(self, profile: DatasetProfile, anomalies: list[DetectedAnomaly]) -> ScoreBreakdown:
        weights = {
            "completeness": self.settings.weight_completeness,
            "uniqueness": self.settings.weight_uniqueness,
            "validity": self.settings.weight_validity,
            "coherence": self.settings.weight_coherence,
            "outliers": self.settings.weight_outliers,
        }

        completeness = self._score_completeness(profile, weights["completeness"])
        uniqueness = self._score_uniqueness(profile, weights["uniqueness"])
        validity, validity_note, validity_active = self._score_validity(
            anomalies, weights["validity"]
        )

        # Still reserved until dedicated detectors ship
        coherence = weights["coherence"]
        outliers = weights["outliers"]

        notes = {
            "completeness": (
                "30 points selon le taux moyen de cellules non vides "
                "(1 - taux_manquants)."
            ),
            "uniqueness": (
                "20 points selon la part de lignes non dupliquées "
                "(doublons exacts)."
            ),
            "validity": validity_note,
            "coherence": "20 points réservés (règles inter-colonnes) — Phase 2. Score plein pour l'instant.",
            "outliers": "10 points réservés (IQR / Isolation Forest) — Phase 2. Score plein pour l'instant.",
        }
        if validity_active:
            notes["validity_status"] = "active"
        else:
            notes["validity_status"] = "reserved"

        error_anomalies = [a for a in anomalies if a.severity == "error"]
        if error_anomalies:
            notes["detected_errors"] = (
                f"{len(error_anomalies)} anomalie(s) de type erreur détectée(s)."
            )

        total = round(completeness + uniqueness + validity + coherence + outliers, 2)
        return ScoreBreakdown(
            completeness=round(completeness, 2),
            uniqueness=round(uniqueness, 2),
            validity=round(validity, 2),
            coherence=round(coherence, 2),
            outliers=round(outliers, 2),
            total=min(100.0, total),
            weights=weights,
            notes=notes,
        )

    @staticmethod
    def _score_completeness(profile: DatasetProfile, weight: float) -> float:
        if profile.row_count == 0 or profile.column_count == 0:
            return 0.0
        total_cells = profile.row_count * profile.column_count
        missing = sum(profile.missing_by_column.values())
        fill_rate = 1.0 - (missing / total_cells)
        return max(0.0, min(weight, weight * fill_rate))

    @staticmethod
    def _score_uniqueness(profile: DatasetProfile, weight: float) -> float:
        if profile.row_count == 0:
            return 0.0
        unique_rate = 1.0 - (profile.duplicate_row_count / profile.row_count)
        return max(0.0, min(weight, weight * unique_rate))

    @staticmethod
    def _score_validity(
        anomalies: list[DetectedAnomaly],
        weight: float,
    ) -> tuple[float, str, bool]:
        summary = next((a for a in anomalies if a.category == "validity_summary"), None)
        if summary is None or not (summary.extra or {}).get("validity_active"):
            return (
                weight,
                "20 points réservés — aucun contrôle de domaine SPSS exécuté "
                "(fichier sans dictionnaire codé, ou CSV/Excel). Score plein.",
                False,
            )

        checked = int((summary.extra or {}).get("checked_cells") or 0)
        invalid = int((summary.extra or {}).get("invalid_cells") or 0)
        if checked <= 0:
            return (
                weight,
                "20 points — contrôle de domaine activé, aucune cellule codée à évaluer.",
                True,
            )

        valid_rate = 1.0 - (invalid / checked)
        score = max(0.0, min(weight, weight * valid_rate))
        return (
            score,
            (
                f"20 points selon le taux de valeurs dans le domaine SPSS "
                f"({invalid} hors domaine / {checked} contrôlée(s))."
            ),
            True,
        )
