"""Transparent quality score on 100 — Phase 2 dimensions activate with detectors."""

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
        validity, validity_note, validity_active = self._score_validity(anomalies, weights["validity"])
        coherence, coherence_note, coherence_active = self._score_coherence(
            anomalies, profile, weights["coherence"]
        )
        # Excel : constats « à vérifier » sur les formules et totaux, dans les 20 points de la Cohérence.
        from app.services.excel_audit_service import coherence_penalty

        audit_penalty, audit_detail = coherence_penalty(anomalies, profile.row_count, weights["coherence"])
        if audit_penalty > 0:
            coherence = max(0.0, coherence - audit_penalty)
            coherence_active = True
        outliers, outliers_note, outliers_active = self._score_outliers(
            anomalies, profile, weights["outliers"]
        )

        notes = {
            "completeness": "30 points selon le taux de cellules non vides.",
            "uniqueness": "20 points selon la part de lignes non dupliquées.",
            "validity": validity_note,
            "coherence": coherence_note,
            "outliers": outliers_note,
            "validity_status": "active" if validity_active else "reserved",
            "coherence_status": "active" if coherence_active else "reserved",
            "outliers_status": "active" if outliers_active else "reserved",
        }
        if audit_detail:
            notes["coherence_detail"] = audit_detail

        error_anomalies = [a for a in anomalies if a.severity == "error"]
        if error_anomalies:
            notes["detected_errors"] = f"{len(error_anomalies)} anomalie(s) de type erreur."

        total = round(completeness + uniqueness + validity + coherence + outliers, 2)
        invalid, checked, _ = self.validity_counts(anomalies)
        return ScoreBreakdown(
            completeness=round(completeness, 2),
            uniqueness=round(uniqueness, 2),
            validity=round(validity, 2),
            coherence=round(coherence, 2),
            outliers=round(outliers, 2),
            total=min(100.0, total),
            weights=weights,
            notes=notes,
            validity_cells={"invalid": invalid, "checked": checked} if validity_active else None,
        )

    @staticmethod
    def validity_counts(anomalies: list[DetectedAnomaly]) -> tuple[int, int, list[str]]:
        """(cellules invalides, cellules contrôlées, contrôles actifs) de la dimension validité.

        Domaines SPSS (si dictionnaire) + formats (balises HTML, dates invalides)
        + formats du profil de règles métier, s'il y en a un.
        """
        summary = next((a for a in anomalies if a.category == "validity_summary"), None)
        fmt = next((a for a in anomalies if a.category == "format_summary"), None)
        prof = next((a for a in anomalies if a.category == "profile_summary"), None)
        checked = 0
        invalid = 0
        parts: list[str] = []
        if summary is not None and (summary.extra or {}).get("validity_active"):
            checked += int((summary.extra or {}).get("checked_cells") or 0)
            invalid += int((summary.extra or {}).get("invalid_cells") or 0)
            parts.append("domaines SPSS")
        if fmt is not None and int((fmt.extra or {}).get("checked_cells") or 0) > 0:
            checked += int((fmt.extra or {}).get("checked_cells") or 0)
            invalid += int((fmt.extra or {}).get("invalid_cells") or 0)
            parts.append("balises HTML et dates")
        if prof is not None and int((prof.extra or {}).get("checked_cells") or 0) > 0:
            checked += int((prof.extra or {}).get("checked_cells") or 0)
            invalid += int((prof.extra or {}).get("invalid_cells") or 0)
            parts.append(f"formats du profil {(prof.extra or {}).get('profile_label') or ''}".strip())
        return invalid, checked, parts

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
        """Validité = domaines SPSS (si dictionnaire) + formats (balises HTML, dates invalides)."""
        invalid, checked, parts = ScoringService.validity_counts(anomalies)
        if not parts:
            return (
                weight,
                "20 points réservés — pas de contrôle de domaine SPSS sur ce fichier.",
                False,
            )
        if checked <= 0:
            return weight, "20 points — domaines contrôlés, rien à pénaliser.", True
        score = max(0.0, min(weight, weight * (1.0 - invalid / checked)))
        return score, f"20 points — {invalid}/{checked} cellule(s) invalide(s) ({', '.join(parts)}).", True

    @staticmethod
    def _score_coherence(
        anomalies: list[DetectedAnomaly],
        profile: DatasetProfile,
        weight: float,
    ) -> tuple[float, str, bool]:
        # Amélioration future (non appliquée) : 4 points par règle enfreinte saturent vite la dimension
        # (5 règles = 0/20), si bien que corriger quelques incohérences ne change pas le score.
        # Piste : pénalité proportionnelle à la part des lignes concernées, avec un plafond.
        _ = profile
        summary = next((a for a in anomalies if a.category == "coherence_summary"), None)
        prof = next((a for a in anomalies if a.category == "profile_summary"), None)
        if summary is None and prof is None:
            return weight, "20 points réservés — cohérence non exécutée.", False
        count = int(((summary.extra or {}) if summary else {}).get("incoherence_count") or 0)
        broken = int(((prof.extra or {}) if prof else {}).get("rules_broken") or 0)
        penalty = min(weight, (count + broken) * 4.0)
        score = max(0.0, weight - penalty)
        if prof is None:
            return score, f"20 points — {count} règle(s) de cohérence enfreinte(s).", True
        label = (prof.extra or {}).get("profile_label") or "profil"
        return (
            score,
            f"20 points — {count} règle(s) de cohérence + {broken} règle(s) métier du profil {label} enfreinte(s).",
            True,
        )

    @staticmethod
    def _score_outliers(
        anomalies: list[DetectedAnomaly],
        profile: DatasetProfile,
        weight: float,
    ) -> tuple[float, str, bool]:
        summary = next((a for a in anomalies if a.category == "outlier_summary"), None)
        if summary is None:
            if profile.row_count < 15:
                return (
                    weight,
                    "10 points réservés — échantillon trop petit pour IQR / Isolation Forest.",
                    False,
                )
            return weight, "10 points — atypiques exécutés, aucun signalement.", True

        # Mild penalty for to_verify outliers (don't crush the score)
        iqr_summaries = [
            a for a in anomalies if a.category == "outlier_iqr" and a.row_index is None
        ]
        if_summaries = [
            a for a in anomalies if a.category == "outlier_iforest" and a.row_index is None
        ]
        flagged_rows = 0
        for a in iqr_summaries + if_summaries:
            flagged_rows += int((a.extra or {}).get("invalid_count") or 0)
        rate = min(1.0, flagged_rows / max(profile.row_count, 1))
        score = max(0.0, weight * (1.0 - 0.5 * rate))
        return (
            score,
            f"10 points — atypiques à vérifier (≈{flagged_rows} signalement(s)).",
            True,
        )
