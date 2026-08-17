"""Analysis endpoints — Phase 1 + exploratory SPSS dictionary."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.schemas.analysis import (
    AnalysisCreateResponse,
    AnalysisDetail,
    AnalysisSummary,
    AnomalyOut,
    SpssDictionary,
)
from app.services.analysis_service import AnalysisService

router = APIRouter(prefix="/analyses", tags=["analyses"])


def get_analysis_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AnalysisService:
    return AnalysisService(settings, db)


@router.post("", response_model=AnalysisCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_analysis(
    file: UploadFile = File(..., description="Fichier CSV, Excel (.xlsx) ou SPSS (.sav)"),
    id_column: str | None = Form(default="identifiant"),
    service: AnalysisService = Depends(get_analysis_service),
) -> AnalysisCreateResponse:
    detail = await service.create_from_upload(file, id_column=id_column or None)
    return AnalysisCreateResponse(analysis=detail)


@router.get("", response_model=list[AnalysisSummary])
def list_analyses(service: AnalysisService = Depends(get_analysis_service)) -> list[AnalysisSummary]:
    return service.list_analyses()


@router.get("/{analysis_id}", response_model=AnalysisDetail)
def get_analysis(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> AnalysisDetail:
    detail = service.get_analysis(analysis_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Analyse introuvable.")
    return detail


@router.get("/{analysis_id}/dictionary", response_model=SpssDictionary)
def get_dictionary(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> SpssDictionary:
    return service.get_dictionary(analysis_id)


@router.get("/{analysis_id}/dictionary/export")
def export_dictionary(
    analysis_id: str,
    format: Literal["csv", "xlsx"] = Query(default="csv", alias="format"),
    service: AnalysisService = Depends(get_analysis_service),
) -> FileResponse:
    path = service.export_dictionary(analysis_id, export_format=format)
    media = (
        "text/csv"
        if format == "csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return FileResponse(
        path=path,
        media_type=media,
        filename=path.name,
        headers={
            "X-Export-Scope": "dictionary-only",
            "X-Content-Note": "Dictionary-only export; no individual data rows.",
        },
    )


@router.get("/{analysis_id}/anomalies", response_model=list[AnomalyOut])
def list_anomalies(
    analysis_id: str,
    category: str | None = None,
    severity: str | None = None,
    service: AnalysisService = Depends(get_analysis_service),
) -> list[AnomalyOut]:
    items = service.get_anomalies(analysis_id, category=category, severity=severity)
    if items is None:
        raise HTTPException(status_code=404, detail="Analyse introuvable.")
    return items


@router.get("/{analysis_id}/integrity")
def check_integrity(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    ok = service.original_preserved(analysis_id)
    if ok is None:
        raise HTTPException(status_code=404, detail="Analyse introuvable.")
    return {
        "analysis_id": analysis_id,
        "original_preserved": ok,
        "message": (
            "Le fichier original est intact (SHA-256 inchangé)."
            if ok
            else "Attention : l'empreinte du fichier original ne correspond plus."
        ),
    }
