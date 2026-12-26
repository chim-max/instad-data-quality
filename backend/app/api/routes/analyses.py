"""Analysis endpoints — Phase 1 + Phase 2 (validity, coherence, outliers, decisions, report)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.rate_limit import limiter, upload_limit
from app.core.security import content_disposition
from app.database.session import get_db
from app.models.analysis import Analysis
from app.schemas.analysis import (
    AnalysisCreateResponse,
    FileInspection,
    AnalysisDetail,
    AnalysisSummary,
    AnomalyOut,
    CorrectionOut,
    DatasetRowsOut,
    DecisionBatch,
    DecisionBatchUndo,
    DecisionCreate,
    DecisionOut,
    DuplicatesOut,
    ScoreOut,
    RulesProfileOption,
    ScoreBreakdown,
    SpssDictionary,
)
from app.rules.profiles import is_valid_choice, list_profiles
from app.services.analysis_service import AnalysisService
from app.services.comparison_service import ComparisonService

router = APIRouter(prefix="/analyses", tags=["analyses"])


def get_analysis_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AnalysisService:
    return AnalysisService(settings, db)


@router.post("", response_model=AnalysisCreateResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit(upload_limit)
async def create_analysis(
    request: Request,  # requis par slowapi (limitation de débit par IP)
    file: UploadFile = File(..., description="Fichier CSV, Excel (.xlsx) ou SPSS (.sav)"),
    # Facultatif : sans valeur, la colonne identifiant est détectée automatiquement.
    id_column: str | None = Form(default=None),
    # Facultatif : « auto » (défaut, d'après les colonnes), « aucun », ou l'id d'un profil (ex. « cyber »).
    rules_profile: str | None = Form(default=None),
    # Facultatif : feuille du classeur Excel (sans valeur : feuille unique ou recommandée).
    sheet_name: str | None = Form(default=None),
    # Facultatif : numéro de la ligne d'en-tête (1 = première). Sans valeur : Excel → détectée,
    # CSV → ligne 1 (comportement habituel).
    header_row: int | None = Form(default=None),
    service: AnalysisService = Depends(get_analysis_service),
) -> AnalysisCreateResponse:
    if not is_valid_choice(rules_profile):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "unknown_rules_profile", "message": "Profil de règles inconnu."},
        )
    detail = await service.create_from_upload(
        file,
        id_column=id_column or None,
        rules_profile=rules_profile or None,
        sheet_name=sheet_name or None,
        header_row=header_row,
    )
    return AnalysisCreateResponse(analysis=detail)


@router.post("/inspect", response_model=FileInspection)
@limiter.limit(upload_limit)
async def inspect_file(
    request: Request,  # requis par slowapi
    file: UploadFile = File(..., description="Fichier à examiner avant l'analyse (rien n'est enregistré)"),
    service: AnalysisService = Depends(get_analysis_service),
) -> FileInspection:
    """Feuilles du classeur, ligne d'en-tête détectée et aperçu brut des premières lignes."""
    data, extension = await service.files.read_validated(file)
    try:
        result = await asyncio.to_thread(service.structure.inspect, data, extension)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 — jamais de trace renvoyée au client
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "inspect_failed", "message": "Impossible de lire la structure de ce fichier."},
        ) from None
    return FileInspection.model_validate(result)


@router.get("/rules-profiles", response_model=list[RulesProfileOption])
def list_rules_profiles() -> list[RulesProfileOption]:
    """Profils de règles métier disponibles (choix « Profil de règles » à l'import)."""
    return [
        RulesProfileOption(
            id=p.id,
            label=p.label,
            description=p.description,
            activation_columns=list(p.activation_columns),
            min_columns=p.min_columns,
        )
        for p in list_profiles()
    ]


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
    first: int = Query(default=0, ge=0, le=200, description="Sans indices : N premières lignes"),
    service: AnalysisService = Depends(get_analysis_service),
) -> DatasetRowsOut:
    """Lignes de la copie de travail corrigée — lecture seule, plafonnées à 200."""
    parsed: list[int] = []
    for part in indices.split(","):
        part = part.strip()
        if not part:
            continue
        if not part.lstrip("-").isdigit():
            raise HTTPException(status_code=400, detail=f"Index de ligne invalide : {part}")
        parsed.append(int(part))
    result = service.get_rows(analysis_id, parsed, limit=limit, first=first)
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
        also_apply=body.also_apply,
        clear_value=body.clear_value,
    )
    out = DecisionOut.model_validate(row)
    out.cascaded_count = cascaded
    return out


@router.post("/{analysis_id}/decisions/batch", status_code=status.HTTP_201_CREATED)
def create_decisions_batch(
    analysis_id: str,
    body: DecisionBatch,
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    """Valider / Rejeter / Ignorer plusieurs lignes d'un coup (une seule transaction).

    `action_ids` identifie le lot : à renvoyer à /decisions/batch/undo pour l'annuler en entier.
    """
    count, action_ids = service.corrections.record_decisions(
        analysis_id, [item.model_dump() for item in body.decisions]
    )
    return {"recorded": count, "action_ids": action_ids, "message": f"{count} décision(s) enregistrée(s)."}


@router.post("/{analysis_id}/decisions/batch/undo")
def undo_decisions_batch(
    analysis_id: str,
    body: DecisionBatchUndo,
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    """« Annuler la décision » d'un lot entier (une seule transaction, historique conservé)."""
    reopened = service.corrections.undo_actions(analysis_id, body.action_ids)
    return {"reopened": reopened, "message": f"Décision annulée : {reopened} anomalie(s) de nouveau en attente."}


@router.delete("/{analysis_id}/decisions/{anomaly_id}")
def undo_decision(
    analysis_id: str,
    anomaly_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    """« Annuler la décision » : annule toute l'action (cas, correction, re-détection)."""
    reopened = service.corrections.undo_decision(analysis_id, anomaly_id)
    return {"anomaly_id": anomaly_id, "reopened": reopened, "message": "Décision annulée."}


@router.get("/{analysis_id}/duplicates", response_model=DuplicatesOut)
def list_duplicates(
    analysis_id: str,
    limit: int = Query(default=200, ge=1, le=200),
    service: AnalysisService = Depends(get_analysis_service),
) -> DuplicatesOut:
    result = service.get_duplicates(analysis_id, limit=limit)
    if result is None:
        raise HTTPException(status_code=404, detail="Analyse introuvable.")
    return result


def _analysis_or_404(service: AnalysisService, analysis_id: str):
    row = service.db.query(Analysis).filter(Analysis.id == analysis_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Analyse introuvable.")
    return row


@router.post("/{analysis_id}/duplicates/remove")
def remove_duplicates(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    """Supprime les doublons de la copie de travail (1re occurrence conservée). Original intact."""
    removed = service.cases.drop_duplicates(_analysis_or_404(service, analysis_id))
    return {"removed": removed, "message": f"{removed} doublon(s) supprimé(s) de la copie de travail."}


@router.post("/{analysis_id}/duplicates/undo")
def undo_remove_duplicates(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    restored = service.cases.undo_drop(_analysis_or_404(service, analysis_id))
    return {"restored": restored, "message": f"{restored} ligne(s) restaurée(s)."}


@router.get("/{analysis_id}/corrections/log", response_model=list[CorrectionOut])
def correction_log(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> list[CorrectionOut]:
    """Journal d'audit : cas, ligne, colonne, ancienne/nouvelle valeur, décision, justification,
    détecteurs fermés, nouvelles détections, horodatage."""
    _analysis_or_404(service, analysis_id)
    out: list[CorrectionOut] = []
    for entry in service.working.log(analysis_id):
        item = CorrectionOut.model_validate(entry)
        payload = json.loads(entry.closed_json or "{}")
        item.detectors_closed = [
            f"{c.get('category')} → {c.get('status')}" for c in payload.get("closed", []) + payload.get("reevaluated", [])
        ]
        item.new_detections = list(payload.get("new", []))
        out.append(item)
    return out


@router.get("/{analysis_id}/score", response_model=ScoreOut)
def current_score(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> ScoreOut:
    """Score initial et score actuel (copie de travail corrigée + décisions humaines)."""
    analysis = _analysis_or_404(service, analysis_id)
    initial = (
        ScoreBreakdown.model_validate_json(analysis.score_detail_json) if analysis.score_detail_json else None
    )
    return ScoreOut(initial=initial, current=service.cases.current_score(analysis))


@router.get("/{analysis_id}/changes")
def changes_summary(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    """« Résumé des modifications » : Avant → Après (lignes supprimées, cellules corrigées,
    anomalies traitées par catégorie)."""
    return service.cases.changes_summary(_analysis_or_404(service, analysis_id))


@router.get("/{analysis_id}/comparison")
def comparison(
    analysis_id: str,
    cells_offset: int = Query(default=0, ge=0),
    cells_limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """« Comparaison avant / après » : première analyse (instantané) face à l'état actuel
    (copie de travail corrigée + décisions). Vue en direct, calculée depuis les données stockées."""
    analysis = db.query(Analysis).filter(Analysis.id == analysis_id).first()
    if not analysis:
        raise HTTPException(status_code=404, detail="Analyse introuvable.")
    return ComparisonService(settings, db).compare(analysis, cells_offset=cells_offset, cells_limit=cells_limit)


def _no_store(headers: dict[str, str]) -> dict[str, str]:
    # Téléchargement uniquement (attachment) ; nosniff est ajouté à toute réponse par le middleware.
    return {**headers, "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


@router.get("/{analysis_id}/original")
def download_original(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> FileResponse:
    """« Télécharger le fichier original » : octets identiques au fichier déposé.
    L'empreinte SHA-256 est revérifiée juste avant l'envoi : 409 si le fichier a été altéré."""
    analysis = _analysis_or_404(service, analysis_id)
    path = Path(analysis.original_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Fichier original introuvable sur le serveur.")
    if not service.files.assert_original_intact(path, analysis.sha256):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "original_altered",
                "message": "Téléchargement refusé : l'empreinte SHA-256 du fichier original ne correspond plus.",
            },
        )
    return FileResponse(
        path=path,
        media_type="application/octet-stream",
        headers=_no_store({"Content-Disposition": content_disposition(analysis.original_filename)}),
    )


@router.get("/{analysis_id}/corrected")
def download_corrected_copy(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> FileResponse:
    """« Télécharger le fichier corrigé » : copie de travail avec toutes les corrections
    (formules neutralisées, original vérifié avant et après l'écriture)."""
    analysis = _analysis_or_404(service, analysis_id)
    path = service.working.export(analysis)
    stem = Path(analysis.original_filename).stem or "fichier"
    media = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if path.suffix.lower() == ".xlsx"
        else "text/csv; charset=utf-8"
    )
    return FileResponse(
        path=path,
        media_type=media,
        headers=_no_store({"Content-Disposition": content_disposition(f"{stem}_corrige{path.suffix.lower()}")}),
    )


@router.get("/{analysis_id}/comparison/report")
def download_comparison_report(
    analysis_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    """« Télécharger le rapport de comparaison » (CSV, sections A à C)."""
    analysis = db.query(Analysis).filter(Analysis.id == analysis_id).first()
    if not analysis:
        raise HTTPException(status_code=404, detail="Analyse introuvable.")
    content = ComparisonService(settings, db).report_csv(analysis)
    stem = Path(analysis.original_filename).stem or "fichier"
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers=_no_store({"Content-Disposition": content_disposition(f"{stem}_comparaison.csv")}),
    )


@router.post("/{analysis_id}/corrections/reset")
def reset_corrections(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    """« Annuler toutes les corrections » : la copie de travail redevient le fichier importé.
    Le fichier original n'est jamais modifié ; l'historique reste dans le journal."""
    analysis = _analysis_or_404(service, analysis_id)
    try:
        counts = service.cases.reset_all(analysis)
        service.db.commit()
    except Exception:
        service.db.rollback()
        service.cases.forget_cache(analysis_id)
        raise
    return {
        **counts,
        "message": (
            f"Toutes les corrections ont été annulées ({counts['decisions']} décision(s)). "
            "Le fichier original n'a jamais été modifié."
        ),
    }


@router.get("/{analysis_id}/working-copy/download")
def download_working_copy(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> FileResponse:
    """« Télécharger le fichier corrigé » : la copie de travail avec toutes les corrections."""
    path = service.working.export(_analysis_or_404(service, analysis_id))
    media = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if path.suffix.lower() == ".xlsx"
        else "text/csv"
    )
    return FileResponse(path=path, media_type=media, filename=path.name)


@router.post("/{analysis_id}/corrections/apply")
def apply_corrections(
    analysis_id: str,
    service: AnalysisService = Depends(get_analysis_service),
) -> dict:
    path = service.corrections.apply_approved(analysis_id)
    return {
        "analysis_id": analysis_id,
        # Nom seul : jamais le chemin absolu du serveur dans une réponse.
        "export_path": path.name,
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
