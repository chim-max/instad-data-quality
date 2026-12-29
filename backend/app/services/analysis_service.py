"""Orchestrates import → profile → anomalies → score → persistence."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from pathlib import Path
from typing import Any, Literal

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import get_extension
from app.core.upload_security import neutralize_formulas
from app.models.analysis import Analysis, Anomaly
from app.schemas.analysis import (
    AnalysisDetail,
    AnalysisSummary,
    AnomalyOut,
    DatasetProfile,
    DatasetRow,
    DatasetRowsOut,
    DuplicateRow,
    DuplicatesOut,
    FileStructure,
    StructureCheck,
    RulesProfileInfo,
    ScoreBreakdown,
    SpssDictionary,
)
from app.rules.profiles import resolve_profile
from app.services.anomaly_service import AnomalyService, detect_id_column
from app.services.coherence_service import CoherenceService
from app.services.comparison_service import ComparisonService
from app.services.correction_service import CorrectionService
from app.services import excel_audit_service as excel_audit
from app.services.file_service import FileService
from app.services.format_service import FormatService
from app.services.missing_suggest_service import add_missing_suggestions
from app.services.outlier_service import OutlierService
from app.services.profile_rules_service import SUMMARY_CATEGORY as PROFILE_SUMMARY, ProfileRulesService
from app.services.profiling_service import ProfilingService
from app.services.report_service import ReportService
from app.services.scoring_service import ScoringService
from app.services.spss_service import SpssService
from app.services.structure_service import StructureService, assess_structure
from app.services.validation_service import ValidationService
from app.services.working_copy_service import WorkingCopyService
from app.services.yaml_rules_service import YamlRulesService

logger = logging.getLogger(__name__)

# Résultat du calcul : (chargé, profil, anomalies, score, aperçu, colonnes, id, raison, structure).
_Computed = tuple

# Sémaphore partagé par tout le processus, recréé seulement si la limite change.
_slots_lock = threading.Lock()
_slots: tuple[int, threading.BoundedSemaphore] | None = None


def _analysis_slots(limit: int) -> threading.BoundedSemaphore:
    global _slots
    with _slots_lock:
        if _slots is None or _slots[0] != limit:
            _slots = (limit, threading.BoundedSemaphore(max(1, limit)))
        return _slots[1]


class AnalysisService:
    def __init__(self, settings: Settings, db: Session):
        self.settings = settings
        self.db = db
        self.files = FileService(settings)
        self.profiling = ProfilingService(settings)
        self.anomalies = AnomalyService()
        self.validation = ValidationService()
        self.coherence = CoherenceService()
        self.formats = FormatService()
        self.yaml_rules = YamlRulesService()
        self.profile_rules = ProfileRulesService()
        self.outliers = OutlierService(
            max_if_rows=getattr(settings, "outlier_max_if_rows", 4000),
            n_estimators=getattr(settings, "outlier_n_estimators", 40),
        )
        self.scoring = ScoringService(settings)
        self.spss = SpssService()
        self.corrections = CorrectionService(settings, db)
        self.working = WorkingCopyService(settings, db)
        self.cases = self.corrections.cases
        self.reports = ReportService(settings, db)
        self.structure = StructureService(settings)

    async def create_from_upload(
        self,
        upload: UploadFile,
        id_column: str | None = None,
        rules_profile: str | None = None,
        sheet_name: str | None = None,
        header_row: int | None = None,
    ) -> AnalysisDetail:
        """`rules_profile` : None / « auto » (détection d'après les colonnes), « aucun », ou l'id d'un profil.

        `sheet_name` / `header_row` (numéro de ligne Excel, 1 = première) : lecture choisie par
        l'utilisateur. Sans valeur : Excel → feuille et en-tête détectés ; CSV → en-tête ligne 1.
        """
        # 1. Validation (taille, extension, octets magiques, archive xlsx) AVANT toute
        #    lecture par pandas/pyreadstat, puis stockage sous un nom uuid.
        stored = await self.files.save_upload(upload)

        # 2. Limite d'analyses simultanées : on refuse plutôt que d'empiler les calculs.
        slots = _analysis_slots(self.settings.max_concurrent_analyses)
        if not slots.acquire(blocking=False):
            self.files.discard(stored)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "code": "too_many_analyses",
                    "message": "Trop d'analyses en cours. Réessayez dans un instant.",
                },
            )

        # 3. Calcul lourd dans un thread, borné par un délai. Le créneau est libéré par le
        #    thread lui-même (finally) : même après un dépassement de délai, il reste occupé
        #    tant que le calcul n'est pas réellement terminé.
        def run() -> _Computed:
            try:
                return self._compute(stored, id_column, rules_profile, sheet_name, header_row)
            finally:
                slots.release()

        try:
            computed = await asyncio.wait_for(
                asyncio.to_thread(run), timeout=self.settings.analysis_timeout_seconds
            )
        except asyncio.TimeoutError:
            self.files.discard(stored)
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail={
                    "code": "analysis_timeout",
                    "message": "L'analyse a dépassé le délai autorisé. Essayez avec un fichier plus petit.",
                },
            ) from None
        except HTTPException:
            self.files.discard(stored)
            raise
        except Exception as exc:  # noqa: BLE001
            # Jamais de trace ni de chemin renvoyés au client ; seul le type est journalisé.
            self.files.discard(stored)
            logger.error("Échec de l'analyse (%s)", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "analysis_failed",
                    "message": "Impossible d'analyser ce fichier : contenu illisible ou non pris en charge.",
                },
            ) from None

        analysis, anomaly_rows = self.persist(stored, computed)
        loaded, profile, detected, score, preview, columns, id_column, id_reason, structure = computed
        return self._to_detail(analysis, profile, score, preview, columns, anomaly_rows)

    def persist(
        self, stored, computed: _Computed, workbook_id: str | None = None, sheet_index: int | None = None
    ) -> tuple[Analysis, list[Anomaly]]:
        """Enregistre une analyse calculée (et son instantané « avant »). Partagé avec les classeurs."""
        loaded, profile, detected, score, preview, columns, id_column, id_reason, structure = computed

        analysis = Analysis(
            id=stored.analysis_id,
            original_filename=stored.original_filename,
            stored_filename=stored.stored_filename,
            original_path=str(stored.original_path),
            working_path=str(stored.working_path),
            sha256=stored.sha256,
            file_size_bytes=stored.file_size_bytes,
            mime_hint=stored.mime_hint,
            status="completed",
            row_count=profile.row_count,
            column_count=profile.column_count,
            quality_score=score.total,
            score_detail_json=score.model_dump_json(),
            profile_json=profile.model_dump_json(),
            dictionary_json=(
                loaded.dictionary.model_dump_json() if loaded.dictionary is not None else None
            ),
            preview_json=json.dumps(preview, ensure_ascii=False),
            id_column=id_column,
            id_column_reason=id_reason,
            structure_json=json.dumps(structure, ensure_ascii=False) if structure else None,
            workbook_id=workbook_id,
            sheet_index=sheet_index,
        )
        self.db.add(analysis)

        anomaly_rows: list[Anomaly] = []
        for item in detected:
            anomaly_rows.append(
                Anomaly(
                    analysis_id=analysis.id,
                    category=item.category,
                    severity=item.severity,
                    column_name=item.column_name,
                    row_index=item.row_index,
                    current_value=item.current_value,
                    explanation=item.explanation,
                    proposed_action=item.proposed_action,
                    method=item.method,
                    extra_json=json.dumps(item.extra, ensure_ascii=False) if item.extra else None,
                )
            )
        self.db.add_all(anomaly_rows)
        self.db.commit()
        self.db.refresh(analysis)
        # Instantané « AVANT » pour la comparaison avant / après (sans risque pour l'analyse).
        ComparisonService(self.settings, self.db).record_snapshot(analysis)
        return analysis, anomaly_rows

    def _compute(
        self,
        stored,
        id_column: str | None,
        rules_profile: str | None = None,
        sheet_name: str | None = None,
        header_row: int | None = None,
        structure_override: dict[str, Any] | None = None,
    ) -> _Computed:
        """Partie purement calculatoire (aucune écriture en base) : exécutée dans un thread.

        `structure_override` : lecture déjà faite (feuille d'un classeur, copie de travail écrite).
        """
        # Feuille et ligne d'en-tête : la copie de travail devient un tableau simple (l'original
        # n'est pas touché). Les lectures suivantes de la copie restent donc inchangées.
        structure = structure_override or self.structure.prepare_working_copy(
            stored.working_path,
            get_extension(stored.stored_filename),
            sheet_name,
            header_row,
            original_path=stored.original_path,
        )
        loaded = self.files.load_dataset(stored.working_path)
        df = loaded.dataframe
        if structure is not None and "unnamed_columns" not in structure:
            structure["unnamed_columns"] = [str(c) for c in df.columns if str(c).startswith("Unnamed:")]
        self.files.check_limits(df)  # nombre maximal de lignes / colonnes

        # Colonne identifiant : celle demandée si elle existe, sinon détection automatique
        # (nom évocateur — id, identifiant, id_menage, NUMSEQ… — ou valeurs 100 % uniques).
        if id_column and id_column in df.columns:
            id_reason: str | None = "choisie"
        else:
            id_column, id_reason = detect_id_column(df)

        profile = self.profiling.profile(df)
        # Profil de règles métier (ex. journaux de sécurité) : choisi à l'import ou détecté d'après
        # les colonnes. Aucun profil reconnu → rien n'est ajouté (comportement habituel).
        active = resolve_profile(df.columns, rules_profile)
        # Excel : une formule sans résultat enregistré n'est pas une valeur manquante.
        uncached = excel_audit.uncached_exempt(structure)
        exempt = excel_audit.merge_exempt(self.profile_rules.missing_exempt(df, active), uncached)
        detected = self.anomalies.detect_all(df, id_column=id_column, missing_exempt=exempt)
        detected.extend(self.validation.validate(df, dictionary=loaded.dictionary))
        detected.extend(self.coherence.detect_all(df))
        # balises HTML, dates invalides ; Excel : date future « à vérifier », sauf colonne d’échéance
        detected.extend(self.formats.detect_all(df, future_check=excel_audit.has_audit(structure)))
        detected.extend(self.yaml_rules.detect_all(df))
        detected.extend(self.profile_rules.detect_all(df, active))
        # Excel : formules, ligne TOTAL, récapitulatif, erreurs Excel (lus à l'import, sur l'original).
        # La règle d'un profil l'emporte sur le contrôle générique qui jugerait la même chose.
        covered = excel_audit.covered_by_profile(detected)
        detected.extend(excel_audit.detect(structure, df, covered))
        detected = excel_audit.drop_covered_missing(detected, covered)
        excel_audit.place_profile_cards(detected, structure)
        # Prefer YAML-guided columns for outliers when configured
        preferred = self.yaml_rules.preferred_iqr_columns()
        excluded = list(self.yaml_rules.excluded_columns()) + excel_audit.outlier_excluded(structure)
        numeric_hint = None
        if preferred:
            numeric_hint = [c for c in preferred if c in df.columns and c not in excluded]
        detected.extend(self.outliers.detect_all(df, columns=numeric_hint, exclude=excluded))
        detected = excel_audit.drop_covered_outliers(detected, covered)
        # Valeur proposée pour une cellule vide quand les données donnent la réponse (calcul, suite, constante).
        add_missing_suggestions(df, detected)
        # Complétude : cellules vides légitimes du profil de règles (ex. notes) non comptées.
        score = self.profile_rules.score(self.scoring, profile, df, active, detected, extra_exempt=uncached)
        preview = self.profiling.preview(df)
        columns = [str(c) for c in df.columns]
        return (loaded, profile, detected, score, preview, columns, id_column, id_reason, structure)

    def list_analyses(self) -> list[AnalysisSummary]:
        rows = self.db.query(Analysis).order_by(Analysis.created_at.desc()).all()
        return [self._to_summary(row) for row in rows]

    def get_analysis(self, analysis_id: str) -> AnalysisDetail | None:
        row = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not row:
            return None
        profile = DatasetProfile.model_validate_json(row.profile_json) if row.profile_json else None
        score = ScoreBreakdown.model_validate_json(row.score_detail_json) if row.score_detail_json else None

        # Prefer cached preview — avoid reloading large .sav on every page view
        preview: list[dict[str, Any]] = []
        columns: list[str] = []
        if row.preview_json:
            try:
                preview = json.loads(row.preview_json)
            except Exception:  # noqa: BLE001
                preview = []
        if profile:
            columns = [c.name for c in profile.columns]
        elif preview:
            columns = list(preview[0].keys()) if preview else []

        # Cap anomalies in detail payload for UI speed (full list via /anomalies)
        anomalies = list(row.anomalies or [])
        if len(anomalies) > 250:
            summaries = [a for a in anomalies if a.row_index is None]
            details = [a for a in anomalies if a.row_index is not None][:200]
            anomalies = summaries + details

        return self._to_detail(row, profile, score, preview, columns, anomalies)

    def get_dictionary(self, analysis_id: str) -> SpssDictionary:
        row = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Analyse introuvable.",
            )
        dictionary = self._dictionary_from_row(row)
        if dictionary is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Aucun dictionnaire SPSS pour cette analyse.",
            )
        return dictionary

    def export_dictionary(
        self,
        analysis_id: str,
        export_format: Literal["csv", "xlsx"] = "csv",
    ) -> Path:
        """Write dictionary-only export under data/exports/ — never microdata rows."""
        dictionary = self.get_dictionary(analysis_id)
        frame = neutralize_formulas(self.spss.dictionary_to_frame(dictionary))
        safe_stem = Path(dictionary.source_filename).stem
        out_name = f"{analysis_id}__dictionnaire_{safe_stem}.{export_format}"
        out_path = self.settings.exports_dir / out_name
        self.settings.exports_dir.mkdir(parents=True, exist_ok=True)
        if export_format == "csv":
            frame.to_csv(out_path, index=False, encoding="utf-8-sig")
        else:
            frame.to_excel(out_path, index=False, engine="openpyxl")
        return out_path

    def get_rows(
        self,
        analysis_id: str,
        indices: list[int],
        limit: int = 200,
        first: int = 0,
    ) -> DatasetRowsOut | None:
        """Lignes de la copie de travail corrigée, en lecture seule (plafonnées à `limit`).

        - `indices` : lignes précises (mise en évidence hors de l'aperçu) ;
        - sinon `first` : les N premières lignes encore présentes (aperçu à jour).
        Les lignes supprimées (doublons) ne sont jamais renvoyées.
        """
        row = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not row:
            return None
        df, deleted = self.working.effective(row)
        total = len(df)
        if indices:
            wanted = sorted({i for i in indices if 0 <= i < total and i not in deleted})
        else:
            wanted = []
            for i in range(total):
                if len(wanted) >= first:
                    break
                if i not in deleted:
                    wanted.append(i)
        selected = wanted[:limit]
        return DatasetRowsOut(
            total_rows=total - len(deleted),
            requested=len(wanted),
            returned=len(selected),
            limit=limit,
            columns=[str(c) for c in df.columns],
            rows=[DatasetRow(row_index=i, values=values) for i, values in self._row_values(df, selected)],
            deleted_rows=len(deleted),
        )

    def get_duplicates(self, analysis_id: str, limit: int = 200) -> DuplicatesOut | None:
        """Groupes de doublons restants, groupe par groupe, 1re occurrence en tête."""
        row = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not row:
            return None
        df, _ = self.working.effective(row)
        groups = self.working.duplicate_groups(row)
        selected: list[tuple[int, int]] = []  # (ligne, 1re occurrence)
        for group in groups:
            if len(selected) + len(group) > limit and selected:
                break
            selected.extend((i, group[0]) for i in group)
        selected = selected[:limit]
        values = dict(self._row_values(df, [i for i, _ in selected]))
        return DuplicatesOut(
            total_groups=len(groups),
            total_to_remove=sum(len(g) - 1 for g in groups),
            returned=len(selected),
            limit=limit,
            columns=[str(c) for c in df.columns],
            rows=[
                DuplicateRow(row_index=i, values=values[i], first_row=first, is_first=i == first)
                for i, first in selected
            ],
            can_undo=self.working.can_undo_drop(analysis_id),
        )

    def _row_values(self, df, positions: list[int]) -> list[tuple[int, dict[str, Any]]]:
        if not positions:
            return []
        subset = df.iloc[positions]
        return [
            (int(position), {str(k): self.profiling._json_safe(v) for k, v in series.items()})
            for position, (_, series) in zip(positions, subset.iterrows())
        ]

    def get_anomalies(
        self,
        analysis_id: str,
        category: str | None = None,
        severity: str | None = None,
    ) -> list[AnomalyOut] | None:
        row = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not row:
            return None
        query = self.db.query(Anomaly).filter(Anomaly.analysis_id == analysis_id)
        if category:
            query = query.filter(Anomaly.category == category)
        if severity:
            query = query.filter(Anomaly.severity == severity)
        items = query.order_by(Anomaly.created_at.asc()).all()
        info = self.cases.describe(row, items)
        # Les anomalies devenues obsolètes (valeur re-corrigée depuis) ne sont plus listées.
        return [self._anomaly_out(a, info[a.id]) for a in items if info[a.id]["status"] != "obsolete"]

    def original_preserved(self, analysis_id: str) -> bool | None:
        row = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not row:
            return None
        if row.workbook_id:  # original partagé par les feuilles du classeur : vérifié une fois
            return self.files.shared_original_intact(Path(row.original_path), row.sha256)
        return self.files.assert_original_intact(Path(row.original_path), row.sha256)

    def _to_summary(self, row: Analysis) -> AnalysisSummary:
        anomalies = row.anomalies or []
        return AnalysisSummary(
            id=row.id,
            original_filename=row.original_filename,
            sha256=row.sha256,
            file_size_bytes=row.file_size_bytes,
            status=row.status,
            row_count=row.row_count,
            column_count=row.column_count,
            quality_score=row.quality_score,
            created_at=row.created_at,
            anomaly_count=len(anomalies),
            error_count=sum(1 for a in anomalies if a.severity == "error"),
            to_verify_count=sum(1 for a in anomalies if a.severity == "to_verify"),
            id_column=row.id_column,
            id_column_reason=row.id_column_reason,
            workbook_id=row.workbook_id,
            sheet_index=row.sheet_index,
            sheet_name=self._sheet_name(row),
        )

    @staticmethod
    def _sheet_name(row: Analysis) -> str | None:
        if not row.workbook_id or not row.structure_json:
            return None
        try:
            return json.loads(row.structure_json).get("sheet_name")
        except ValueError:
            return None

    def _to_detail(
        self,
        row: Analysis,
        profile: DatasetProfile | None,
        score: ScoreBreakdown | None,
        preview: list[dict[str, Any]],
        columns: list[str],
        anomalies: list[Anomaly],
    ) -> AnalysisDetail:
        summary = self._to_summary(row)
        dictionary = self._dictionary_from_row(row)
        info = self.cases.describe(row, anomalies)
        return AnalysisDetail(
            **summary.model_dump(),
            score=score,
            profile=profile,
            preview=preview,
            columns=columns,
            anomalies=[
                self._anomaly_out(a, info[a.id]) for a in anomalies if info[a.id]["status"] != "obsolete"
            ],
            has_spss_dictionary=dictionary is not None,
            dictionary=dictionary,
            source_format=self._source_format(row),
            rules_profile=self._rules_profile(row),
            structure=self._structure(row),
            structure_check=StructureCheck.model_validate(
                assess_structure(json.loads(row.structure_json) if row.structure_json else None, columns)
            ),
        )

    @staticmethod
    def _structure(row: Analysis) -> FileStructure | None:
        if not getattr(row, "structure_json", None):
            return None
        try:
            return FileStructure.model_validate_json(row.structure_json)
        except ValueError:
            return None

    @staticmethod
    def _rules_profile(row: Analysis) -> RulesProfileInfo | None:
        card = next((a for a in row.anomalies or [] if a.category == PROFILE_SUMMARY), None)
        if card is None or not card.extra_json:
            return None
        extra = json.loads(card.extra_json)
        if "profile_columns" not in extra:  # analyse antérieure : lu dans la définition du profil
            from app.rules.profiles import get_profile

            known = get_profile(str(extra.get("profile")))
            if known is not None:
                extra["profile_columns"], extra["min_columns"] = len(known.activation_columns), known.min_columns
        return RulesProfileInfo(
            id=str(extra.get("profile")),
            label=str(extra.get("profile_label") or extra.get("profile")),
            mode="choisi" if extra.get("mode") == "choisi" else "auto",
            matched_columns=list(extra.get("matched_columns") or []),
            profile_columns=int(extra.get("profile_columns") or 0),
            min_columns=int(extra.get("min_columns") or 0),
            rules_applied=int(extra.get("rules_applied") or 0),
            rules_broken=int(extra.get("rules_broken") or 0),
        )

    def _dictionary_from_row(self, row: Analysis) -> SpssDictionary | None:
        if not row.dictionary_json:
            return None
        try:
            return SpssDictionary.model_validate_json(row.dictionary_json)
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _source_format(row: Analysis) -> str:
        ext = get_extension(row.original_filename).lstrip(".")
        return ext or "unknown"

    @staticmethod
    def _anomaly_out(a: Anomaly, case: dict[str, Any] | None = None) -> AnomalyOut:
        extra = json.loads(a.extra_json) if a.extra_json else None
        case = dict(case or {})
        # Carte « colonne entière » recalculée sur la copie de travail corrigée (voir CaseService.live_cards).
        explanation = case.pop("live_explanation", None) or a.explanation
        live_extra = case.pop("live_extra", None)
        if live_extra is not None:
            extra = {**(extra or {}), **live_extra, "recounted": True}
        return AnomalyOut(
            id=a.id,
            analysis_id=a.analysis_id,
            category=a.category,
            severity=a.severity,  # type: ignore[arg-type]
            column_name=a.column_name,
            row_index=a.row_index,
            current_value=a.current_value,
            explanation=explanation,
            proposed_action=a.proposed_action,  # type: ignore[arg-type]
            method=a.method,
            extra=extra,
            **case,
        )
