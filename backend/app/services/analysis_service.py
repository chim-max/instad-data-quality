"""Orchestrates import → profile → anomalies → score → persistence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.analysis import Analysis, Anomaly
from app.schemas.analysis import (
    AnalysisDetail,
    AnalysisSummary,
    AnomalyOut,
    DatasetProfile,
    ScoreBreakdown,
)
from app.services.anomaly_service import AnomalyService
from app.services.file_service import FileService
from app.services.profiling_service import ProfilingService
from app.services.scoring_service import ScoringService
from app.services.validation_service import ValidationService


class AnalysisService:
    def __init__(self, settings: Settings, db: Session):
        self.settings = settings
        self.db = db
        self.files = FileService(settings)
        self.profiling = ProfilingService(settings)
        self.anomalies = AnomalyService()
        self.validation = ValidationService()
        self.scoring = ScoringService(settings)

    async def create_from_upload(self, upload: UploadFile, id_column: str | None = "identifiant") -> AnalysisDetail:
        stored = await self.files.save_upload(upload)
        df = self.files.load_dataframe(stored.working_path)

        # Prefer configured id column if present
        if id_column and id_column not in df.columns:
            id_column = None

        profile = self.profiling.profile(df)
        detected = self.anomalies.detect_all(df, id_column=id_column)
        detected.extend(self.validation.validate(df))
        score = self.scoring.compute(profile, detected)
        preview = self.profiling.preview(df)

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

        return self._to_detail(analysis, profile, score, preview, list(df.columns), anomaly_rows)

    def list_analyses(self) -> list[AnalysisSummary]:
        rows = self.db.query(Analysis).order_by(Analysis.created_at.desc()).all()
        return [self._to_summary(row) for row in rows]

    def get_analysis(self, analysis_id: str) -> AnalysisDetail | None:
        row = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not row:
            return None
        profile = DatasetProfile.model_validate_json(row.profile_json) if row.profile_json else None
        score = ScoreBreakdown.model_validate_json(row.score_detail_json) if row.score_detail_json else None
        preview: list[dict[str, Any]] = []
        columns: list[str] = []
        if row.working_path:
            try:
                df = self.files.load_dataframe(Path(row.working_path))
                preview = self.profiling.preview(df)
                columns = [str(c) for c in df.columns]
            except Exception:  # noqa: BLE001
                preview = []
                columns = [c.name for c in profile.columns] if profile else []
        return self._to_detail(row, profile, score, preview, columns, row.anomalies)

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
        return AnalysisDetail(
            **summary.model_dump(),
            score=score,
            profile=profile,
            preview=preview,
            columns=columns,
            anomalies=[self._anomaly_out(a) for a in anomalies],
        )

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
