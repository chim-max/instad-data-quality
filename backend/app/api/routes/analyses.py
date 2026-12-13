"""Analysis endpoints — Phase 1 + Phase 2 (validity, coherence, outliers, decisions, report)."""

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
    DatasetRowsOut,
    DecisionCreate,
    DecisionOut,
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
        headers={"X-Export-Scope": "dictionary-only"},
    )


@router.get("/{analysis_id}/rows", response_model=DatasetRowsOut)
def get_rows(
    analysis_id: str,
    indices: str = Query(default="", description="Index de lignes (0-based) séparés par des virgules"),
    limit: int = Query(default=200, ge=1, le=200),
    service: AnalysisService = Depends(get_analysis_service),
) -> DatasetRowsOut:
    """Lignes précises de la copie de travail — lecture seule, plafonnées à 200."""
    parsed: list[int] = []
    for part in indices.split(","):
        part = part.strip()
        if not part:
            continue
        if not part.lstrip("-").isdigit():
            raise HTTPException(status_code=400, detail=f"Index de ligne invalide : {part}")
        parsed.append(int(part))
    result = service.get_rows(analysis_id, parsed, limit=limit)
    if result is None:
        raise HTTPException(status_code=404, detail="Analyse introuvable.")
    return result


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


@router.get("/{analysis_id}/decisions", response_model=list[DecisionOut])
def list_decisions(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> list[DecisionOut]:
    items = service.corrections.list_decisions(analysis_id)
    if items is None:
        raise HTTPException(status_code=404, detail="Analyse introuvable.")
    return [DecisionOut.model_validate(d) for d in items]


@router.post("/{analysis_id}/decisions", response_model=DecisionOut, status_code=status.HTTP_201_CREATED)
def create_decision(
    analysis_id: str,
    body: DecisionCreate,
    service: AnalysisService = Depends(get_analysis_service),
) -> DecisionOut:
    row, cascaded = service.corrections.record_decision(
        analysis_id=analysis_id,
        anomaly_id=body.anomaly_id,
        decision=body.decision,
        comment=body.comment,
        corrected_value=body.corrected_value,
        decided_by=body.decided_by,
        apply_to_column=body.apply_to_column,
    )
    out = DecisionOut.model_validate(row)
    out.cascaded_count = cascaded
    return out


@router.post("/{analysis_id}/corrections/apply")
def apply_corrections(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    path = service.corrections.apply_approved(analysis_id)
    return {
        "analysis_id": analysis_id,
        "export_path": str(path),
        "filename": path.name,
        "message": "Copie corrigée générée. Le fichier original n'a pas été modifié.",
    }


@router.get("/{analysis_id}/corrections/download")
def download_corrected(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> FileResponse:
    path = service.corrections.apply_approved(analysis_id)
    media = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if path.suffix.lower() == ".xlsx"
        else "text/csv"
    )
    return FileResponse(path=path, media_type=media, filename=path.name)


@router.get("/{analysis_id}/report")
def download_report(
    analysis_id: str,
    format: Literal["json", "html"] = Query(default="html", alias="format"),
    service: AnalysisService = Depends(get_analysis_service),
) -> FileResponse:
    path = service.reports.generate(analysis_id, fmt=format)
    media = "text/html; charset=utf-8" if format == "html" else "application/json"
    return FileResponse(path=path, media_type=media, filename=path.name)
