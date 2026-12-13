"""Orchestrates import → profile → anomalies → score → persistence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import pandas as pd

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import get_extension
from app.models.analysis import Analysis, Anomaly
from app.schemas.analysis import (
    AnalysisDetail,
    AnalysisSummary,
    AnomalyOut,
    DatasetProfile,
    DatasetRow,
    DatasetRowsOut,
    ScoreBreakdown,
    SpssDictionary,
)
from app.services.anomaly_service import AnomalyService
from app.services.coherence_service import CoherenceService
from app.services.correction_service import CorrectionService
from app.services.file_service import FileService
from app.services.outlier_service import OutlierService
from app.services.profiling_service import ProfilingService
from app.services.report_service import ReportService
from app.services.scoring_service import ScoringService
from app.services.spss_service import SpssService
from app.services.validation_service import ValidationService
from app.services.yaml_rules_service import YamlRulesService

# Petit cache (lecture seule) des copies de travail déjà chargées : évite de relire un gros
# fichier (100 000 lignes) à chaque demande de lignes. Clé : chemin + date de modification.
_FRAME_CACHE: dict[tuple[str, float], pd.DataFrame] = {}
_FRAME_CACHE_MAX = 2


def _cached_working_frame(files: FileService, path: Path) -> pd.DataFrame:
    key = (str(path), path.stat().st_mtime)
    frame = _FRAME_CACHE.get(key)
    if frame is None:
        frame = files.load_dataframe(path)
        if len(_FRAME_CACHE) >= _FRAME_CACHE_MAX:
            _FRAME_CACHE.pop(next(iter(_FRAME_CACHE)))
        _FRAME_CACHE[key] = frame
    return frame


class AnalysisService:
    def __init__(self, settings: Settings, db: Session):
        self.settings = settings
        self.db = db
        self.files = FileService(settings)
        self.profiling = ProfilingService(settings)
        self.anomalies = AnomalyService()
        self.validation = ValidationService()
        self.coherence = CoherenceService()
        self.yaml_rules = YamlRulesService()
        self.outliers = OutlierService(
            max_if_rows=getattr(settings, "outlier_max_if_rows", 4000),
            n_estimators=getattr(settings, "outlier_n_estimators", 40),
        )
        self.scoring = ScoringService(settings)
        self.spss = SpssService()
        self.corrections = CorrectionService(settings, db)
        self.reports = ReportService(settings, db)

    async def create_from_upload(self, upload: UploadFile, id_column: str | None = "identifiant") -> AnalysisDetail:
        stored = await self.files.save_upload(upload)
        loaded = self.files.load_dataset(stored.working_path)
        df = loaded.dataframe

        # Prefer configured id column if present
        if id_column and id_column not in df.columns:
            id_column = None
        # SPSS surveys often use NUMSEQ
        if id_column is None and "NUMSEQ" in df.columns:
            id_column = "NUMSEQ"

        profile = self.profiling.profile(df)
        detected = self.anomalies.detect_all(df, id_column=id_column)
        detected.extend(self.validation.validate(df, dictionary=loaded.dictionary))
        detected.extend(self.coherence.detect_all(df))
        detected.extend(self.yaml_rules.detect_all(df))
        # Prefer YAML-guided columns for outliers when configured
        preferred = self.yaml_rules.preferred_iqr_columns()
        excluded = self.yaml_rules.excluded_columns()
        numeric_hint = None
        if preferred:
            numeric_hint = [c for c in preferred if c in df.columns and c not in excluded]
        detected.extend(self.outliers.detect_all(df, columns=numeric_hint, exclude=excluded))
        score = self.scoring.compute(profile, detected)
        preview = self.profiling.preview(df)
        columns = [str(c) for c in df.columns]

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

        return self._to_detail(analysis, profile, score, preview, columns, anomaly_rows)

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
        frame = self.spss.dictionary_to_frame(dictionary)
        safe_stem = Path(dictionary.source_filename).stem
        out_name = f"{analysis_id}__dictionnaire_{safe_stem}.{export_format}"
        out_path = self.settings.exports_dir / out_name
        self.settings.exports_dir.mkdir(parents=True, exist_ok=True)
        if export_format == "csv":
            frame.to_csv(out_path, index=False, encoding="utf-8-sig")
        else:
            frame.to_excel(out_path, index=False, engine="openpyxl")
        return out_path

    def get_rows(self, analysis_id: str, indices: list[int], limit: int = 200) -> DatasetRowsOut | None:
        """Renvoie des lignes précises de la copie de travail, en lecture seule.

        Sert à la mise en évidence des anomalies hors de l'aperçu. Le fichier n'est jamais
        modifié ; le résultat est plafonné à `limit` lignes.
        """
        row = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not row:
            return None
        df = _cached_working_frame(self.files, Path(row.working_path))
        total = len(df)
        wanted = sorted({i for i in indices if 0 <= i < total})
        selected = wanted[:limit]
        rows: list[DatasetRow] = []
        if selected:
            subset = df.iloc[selected]
            for position, (_, series) in zip(selected, subset.iterrows()):
                rows.append(
                    DatasetRow(
                        row_index=int(position),
                        values={str(k): self.profiling._json_safe(v) for k, v in series.items()},
                    )
                )
        return DatasetRowsOut(
            total_rows=total,
            requested=len(wanted),
            returned=len(rows),
            limit=limit,
            columns=[str(c) for c in df.columns],
            rows=rows,
        )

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
        return [self._anomaly_out(a) for a in query.order_by(Anomaly.created_at.asc()).all()]

    def original_preserved(self, analysis_id: str) -> bool | None:
        row = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not row:
            return None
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
        )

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
        return AnalysisDetail(
            **summary.model_dump(),
            score=score,
            profile=profile,
            preview=preview,
            columns=columns,
            anomalies=[self._anomaly_out(a) for a in anomalies],
            has_spss_dictionary=dictionary is not None,
            dictionary=dictionary,
            source_format=self._source_format(row),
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
    def _anomaly_out(a: Anomaly) -> AnomalyOut:
        extra = json.loads(a.extra_json) if a.extra_json else None
        return AnomalyOut(
            id=a.id,
            analysis_id=a.analysis_id,
            category=a.category,
            severity=a.severity,  # type: ignore[arg-type]
            column_name=a.column_name,
            row_index=a.row_index,
            current_value=a.current_value,
            explanation=a.explanation,
            proposed_action=a.proposed_action,  # type: ignore[arg-type]
            method=a.method,
            extra=extra,
        )
