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

        from app.services import excel_audit_service as xl

        completeness = self._score_completeness(profile, weights["completeness"])
        # Excel : chaque constat compte dans sa dimension (excel_audit_service.dimension_of).
        excel_repeated, excel_repeated_detail = xl.uniqueness_rows(anomalies)
        uniqueness = self._score_uniqueness(profile, weights["uniqueness"], excel_repeated)
        validity, validity_note, validity_active = self._score_validity(anomalies, weights["validity"])
        coherence, coherence_note, coherence_active = self._score_coherence(
            anomalies, profile, weights["coherence"]
        )
        # Excel : constats « à vérifier » de cohérence (formules, totaux, ordre des dates, vides conditionnels…).
        audit_penalty, audit_detail = xl.coherence_penalty(anomalies, profile.row_count, weights["coherence"])
        prof = next((a for a in anomalies if a.category == "profile_summary"), None)
        if prof is not None and (prof.extra or {}).get("scoring") == "lignes":
            # Profil à concepts : part des lignes en défaut (règles du profil ∪ contrôles Excel), une ligne n'est
            # comptée qu'une fois ; les règles de cohérence génériques gardent leurs 4 points.
            coherence, coherence_note, coherence_active = self._score_coherence_rows(
                anomalies, profile, weights["coherence"], prof
            )
        elif audit_penalty > 0:
            coherence = max(0.0, coherence - audit_penalty)
            coherence_active = True
        far_rows, far_detail = xl.plausibility_rows(anomalies)
        outliers, outliers_note, outliers_active = self._score_outliers(
            anomalies, profile, weights["outliers"], far_rows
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
        if far_detail:
            notes["outliers_detail"] = f"{far_rows} ligne(s) avec un contrôle Excel à vérifier ({far_detail})."
        # Taux de doublons (section D) : doublons exacts + lignes répétées repérées par les contrôles Excel.
        repeated = profile.duplicate_row_count + excel_repeated
        notes["duplicate_rate"] = f"{(repeated / profile.row_count * 100) if profile.row_count else 0.0:.1f}"
        if excel_repeated:
            notes["uniqueness_detail"] = (
                f"{profile.duplicate_row_count} ligne(s) en double exact + {excel_repeated} ligne(s) répétée(s) "
                f"repérée(s) par les contrôles Excel ({excel_repeated_detail}) ; l'original n'est pas compté."
            )
        notes.update(self.levels(profile, anomalies))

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
        from app.services import excel_audit_service as xl

        x_invalid, x_checked, _ = xl.validity_cells(anomalies)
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
        if x_checked > 0:
            checked += x_checked
            invalid += x_invalid
            parts.append("types et formats Excel")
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
    def _score_uniqueness(profile: DatasetProfile, weight: float, excel_repeated: int = 0) -> float:
        if profile.row_count == 0:
            return 0.0
        unique_rate = 1.0 - ((profile.duplicate_row_count + excel_repeated) / profile.row_count)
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
    def _score_coherence_rows(
        anomalies: list[DetectedAnomaly], profile: DatasetProfile, weight: float, prof: DetectedAnomaly
    ) -> tuple[float, str, bool]:
        from app.services import excel_audit_service as xl

        summary = next((a for a in anomalies if a.category == "coherence_summary"), None)
        count = int(((summary.extra or {}) if summary else {}).get("incoherence_count") or 0)
        extra = prof.extra or {}
        rows = {int(r) for r in extra.get("rule_rows") or []}
        excel = next((a for a in anomalies if a.category == xl.SUMMARY_CATEGORY), None)
        excel_extra = (excel.extra or {}) if excel is not None else {}
        rows |= {int(r) for r in excel_extra.get("flagged_rows") or []}
        outside = int(excel_extra.get("outside_findings") or 0)
        share = min(1.0, (len(rows) + outside) / max(profile.row_count, 1))
        score = max(0.0, weight - min(weight, count * 4.0) - weight * share)
        label = extra.get("profile_label") or "profil"
        return (
            score,
            f"20 points — {len(rows)} ligne(s) sur {profile.row_count} avec une règle du profil {label} ou un contrôle "
            f"Excel à vérifier" + (f", {count} règle(s) de cohérence enfreinte(s)" if count else "") + ".",
            True,
        )

    @staticmethod
    def _score_outliers(
        anomalies: list[DetectedAnomaly],
        profile: DatasetProfile,
        weight: float,
        far_rows: int = 0,
    ) -> tuple[float, str, bool]:
        summary = next((a for a in anomalies if a.category == "outlier_summary"), None)
        if far_rows:  # Excel : dates loin des autres, ajoutées aux atypiques (même pénalité douce)
            flagged = far_rows + sum(
                int((a.extra or {}).get("invalid_count") or 0)
                for a in anomalies
                if a.category in {"outlier_iqr", "outlier_iforest"} and a.row_index is None
            )
            rate = min(1.0, flagged / max(profile.row_count, 1))
            return max(0.0, weight * (1.0 - 0.5 * rate)), f"10 points — plausibilité à vérifier (≈{flagged} signalement(s)).", True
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

    # ------------------------------------------------------------------ dimensions mesurées
    @staticmethod
    def levels(profile: DatasetProfile, anomalies: list[DetectedAnomaly]) -> dict[str, str]:
        """Six dimensions : mesurée (« measured »), en partie (« partial ») ou non mesurée (« not_measured »).

        Dit honnêtement ce qui a été contrôlé : 20/20 sur une dimension que rien n'a contrôlée n'est pas un bon
        résultat. L'actualité n'a pas de points : seule la date la plus récente du fichier est indiquée."""
        from app.services import excel_audit_service as xl
        from app.services.coherence_service import AGE_RE, INCOME_RE, SIZE_RE

        out: dict[str, str] = {}

        def level(dim: str, value: str, why: str) -> None:
            out[f"level_{dim}"] = value
            out[f"level_{dim}_why"] = why

        has_rows = profile.row_count > 0
        level("completeness", "measured" if has_rows else "not_measured", "cellules vides comptées sur tout le tableau")
        excel = xl.learned(anomalies)
        level("uniqueness", "measured" if has_rows else "not_measured",
              "lignes en double" + (" et valeurs en double des colonnes presque uniques (contrôles Excel)" if excel else ""))

        prof = next((a for a in anomalies if a.category == "profile_summary"), None)
        pextra = (prof.extra or {}) if prof is not None else {}
        prof_rules = int(pextra.get("rules_applied") or 0)
        # Contrôles de valeurs du profil vraiment appliqués à une colonne (IP, CVE, CVSS, liste…) ; le contrôle
        # « formule » de toute colonne de texte (injection =, +, -, @) ne suffit pas à dire la validité mesurée.
        domain_rules = [r for r in pextra.get("rules") or [] if r.get("kind") == "valeur" and r.get("column")
                        and not r.get("skipped") and r.get("id") != "formule"]
        profile_note = ""
        if prof is not None and not pextra.get("matched_columns"):
            profile_note = "Profil choisi, mais aucune de ses colonnes n'est dans cette feuille : aucune règle appliquée"
        elif prof is not None and prof_rules == 0 and not domain_rules:
            profile_note = (f"Profil « {pextra.get('profile_label') or pextra.get('profile')} » : aucune de ses règles "
                            "ne s'applique aux colonnes de cette feuille")
        if prof is None and any(a.category == xl.SUMMARY_CATEGORY for a in anomalies):
            # Classeur Excel sans profil activé (ex. feuille de récapitulatif) : le dire, sans rien pénaliser.
            out["profile_status"] = "Aucun profil métier reconnu dans cette feuille : aucune règle appliquée"
        if profile_note:
            out["profile_status"] = profile_note
        _, _, parts = ScoringService.validity_counts(anomalies)
        if "domaines SPSS" in parts or domain_rules:
            level("validity", "measured", "valeurs comparées aux valeurs permises (" + ", ".join(parts) + ")")
        elif parts:
            level("validity", "partial", "formats seulement (" + ", ".join(parts) + ") : pas de liste de valeurs permises"
                  + (f" ({profile_note})" if profile_note else ""))
        else:
            level("validity", "not_measured", "aucun contrôle de format possible sur ces colonnes"
                  + (f" ({profile_note})" if profile_note else ""))

        names = [c.name for c in profile.columns]
        rules = any(r.search(n) for n in names for r in (AGE_RE, SIZE_RE, INCOME_RE))
        coherence_kinds = {k for k in (excel or {}).get("by_kind", {}) if xl.dimension_of(k) == "coherence"}
        excel_ran = bool(excel) and (
            any(int(excel.get(k) or 0) for k in ("formula_columns", "order_pairs", "conditional_rules"))
            or bool(excel.get("total_row")) or excel.get("summary_sheet") or bool(coherence_kinds)
        )
        # « Mesurée » seulement si au moins une règle métier a vraiment été appliquée.
        suffix = f" ({profile_note})" if profile_note else ""
        if prof_rules > 0 or rules:
            level("coherence", "measured", "règles métier appliquées aux colonnes" + (" et contrôles Excel" if excel_ran else ""))
        elif excel_ran:
            level("coherence", "partial",
                  "contrôles Excel seulement (formules, totaux, ordre des dates, vides conditionnels) : pas de règle métier"
                  + suffix)
        else:
            level("coherence", "not_measured", "aucune règle de cohérence ne s'applique à ces colonnes" + suffix)

        numeric = any(c.dtype.startswith(("int", "float", "Int", "Float")) for c in profile.columns)
        outliers_ran = any(a.category == "outlier_summary" for a in anomalies) or (profile.row_count >= 15 and numeric)
        if outliers_ran:
            level("plausibility", "measured", "valeurs atypiques (IQR / Isolation Forest)"
                  + (" et dates loin des autres (contrôles Excel)" if excel and int(excel.get("far_date_columns") or 0) else ""))
        elif excel and int(excel.get("far_date_columns") or 0):
            level("plausibility", "partial", "dates loin des autres seulement : trop peu de lignes ou pas de colonne numérique")
        else:
            level("plausibility", "not_measured", "trop peu de lignes ou pas de colonne numérique")

        fmt = next((a for a in anomalies if a.category == "format_summary"), None)
        latest = (fmt.extra or {}).get("latest_date") if fmt is not None else None
        if latest:
            column = (fmt.extra or {}).get("latest_column")
            out["timeliness_latest"] = str(latest)
            out["timeliness_column"] = str(column or "")
            level("timeliness", "partial", "date la plus récente du fichier, indiquée sans points")
        else:
            level("timeliness", "not_measured", "aucune colonne de dates")

        # « Contrôles de cohérence non évalués » seulement quand aucun contrôle de cohérence n'a tourné.
        if out["level_coherence"] == "not_measured":
            out["verdict"] = "coherence_not_evaluated"
        return out
