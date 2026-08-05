"""Transparent quality score on 100 (Phase 1: completeness + uniqueness active)."""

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

        # Phase 1: other dimensions reserved (full points until detectors exist)
        validity = weights["validity"]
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
            "validity": "20 points réservés (formats/types) — Phase 2. Score plein pour l'instant.",
            "coherence": "20 points réservés (règles inter-colonnes) — Phase 2. Score plein pour l'instant.",
            "outliers": "10 points réservés (IQR / Isolation Forest) — Phase 2. Score plein pour l'instant.",
        }

        # Slight penalty note from anomaly counts for transparency (does not alter reserved dims yet)
        error_anomalies = [a for a in anomalies if a.severity == "error"]
        if error_anomalies:
            notes["phase1_detected_errors"] = (
                f"{len(error_anomalies)} anomalie(s) de type erreur détectée(s) "
                "(manquantes / doublons)."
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
        # duplicate_row_count counts all rows in duplicate groups (keep=False)
        unique_rate = 1.0 - (profile.duplicate_row_count / profile.row_count)
        return max(0.0, min(weight, weight * unique_rate))
