"""Prétraitement des données — étape 1 avant l'analyse de qualité."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response

from app.core.config import Settings, get_settings
from app.core.rate_limit import limiter, preprocessing_limit
from app.core.security import check_upload, read_upload
from app.schemas.preprocessing import StepResult
from app.services.preprocessing_service import (
    InvalidFile,
    PreprocessingService,
    SessionNotFound,
)

router = APIRouter(prefix="/preprocessing", tags=["preprocessing"])

_service = PreprocessingService()  # un seul magasin de sessions partagé (prototype local)


def get_preprocessing_service(settings: Settings = Depends(get_settings)) -> PreprocessingService:
    # Limites relues depuis les réglages (variables d'environnement) à chaque requête.
    _service.ttl_seconds = settings.temp_ttl_minutes * 60
    _service.max_rows = settings.max_rows
    _service.max_columns = settings.max_columns
    return _service


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail="Session de prétraitement introuvable. Téléversez à nouveau le fichier.",
    )


@router.post(
    "",
    response_model=StepResult,
    status_code=status.HTTP_201_CREATED,
    summary="Charger un fichier et ouvrir une session de prétraitement",
    description=(
        "Reçoit un fichier CSV ou Excel, crée une session de prétraitement et renvoie "
        "sa taille et un aperçu. Conserver `session_id` pour les étapes suivantes. "
        "Le fichier original n'est jamais modifié."
    ),
)
@limiter.limit(preprocessing_limit)
async def create_session(
    request: Request,  # requis par slowapi (limitation de débit par IP)
    file: UploadFile = File(..., description="Fichier CSV ou Excel (.xlsx)"),
    service: PreprocessingService = Depends(get_preprocessing_service),
    settings: Settings = Depends(get_settings),
) -> StepResult:
    # Lecture bornée puis validation (taille, extension, octets magiques, archive xlsx,
    # antivirus optionnel) AVANT que pandas n'ouvre quoi que ce soit.
    content = await read_upload(file, settings)
    validated = check_upload(file.filename or "", content, settings)
    try:
        # Seul le nom nettoyé (display_name) est conservé, pour l'affichage.
        return StepResult(**service.create(content, validated.display_name))
    except InvalidFile as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_file", "message": str(exc)}) from exc


@router.get("/{session_id}/size", response_model=StepResult, summary="Afficher la taille actuelle")
def get_size(session_id: str, service: PreprocessingService = Depends(get_preprocessing_service)) -> StepResult:
    try:
        return StepResult(**service.size(session_id))
    except SessionNotFound as exc:
        raise _not_found() from exc


@router.get("/{session_id}/duplicates", response_model=StepResult, summary="Afficher les doublons")
def show_duplicates(
    session_id: str, service: PreprocessingService = Depends(get_preprocessing_service)
) -> StepResult:
    try:
        return StepResult(**service.show_duplicates(session_id))
    except SessionNotFound as exc:
        raise _not_found() from exc


@router.post(
    "/{session_id}/duplicates/remove",
    response_model=StepResult,
    summary="Supprimer les doublons",
    description="Supprime les lignes identiques et renvoie la taille avant et après (`rows_before`, `rows_after`).",
)
def remove_duplicates(
    session_id: str, service: PreprocessingService = Depends(get_preprocessing_service)
) -> StepResult:
    try:
        return StepResult(**service.remove_duplicates(session_id))
    except SessionNotFound as exc:
        raise _not_found() from exc


@router.get("/{session_id}/missing", response_model=StepResult, summary="Afficher les valeurs manquantes ou vides")
def show_missing(session_id: str, service: PreprocessingService = Depends(get_preprocessing_service)) -> StepResult:
    try:
        return StepResult(**service.show_missing(session_id))
    except SessionNotFound as exc:
        raise _not_found() from exc


@router.post(
    "/{session_id}/missing/remove",
    response_model=StepResult,
    summary="Supprimer les lignes avec valeurs manquantes ou vides",
    description="Les cellules vides ou ne contenant que des espaces comptent comme manquantes.",
)
def remove_missing(session_id: str, service: PreprocessingService = Depends(get_preprocessing_service)) -> StepResult:
    try:
        return StepResult(**service.remove_missing(session_id))
    except SessionNotFound as exc:
        raise _not_found() from exc


@router.post("/{session_id}/html/clean", response_model=StepResult, summary="Nettoyer les balises HTML")
def clean_html(session_id: str, service: PreprocessingService = Depends(get_preprocessing_service)) -> StepResult:
    try:
        return StepResult(**service.clean_html(session_id))
    except SessionNotFound as exc:
        raise _not_found() from exc


@router.get(
    "/{session_id}/dates",
    response_model=StepResult,
    summary="Détecter les dates aberrantes",
    description=(
        "Examine les colonnes dont le nom contient date, naissance, jour ou time. "
        "Signale les dates illisibles et les années hors de 1900 à l'année en cours."
    ),
)
def bad_dates(session_id: str, service: PreprocessingService = Depends(get_preprocessing_service)) -> StepResult:
    try:
        return StepResult(**service.bad_dates(session_id))
    except SessionNotFound as exc:
        raise _not_found() from exc


@router.post("/{session_id}/reset", response_model=StepResult, summary="Revenir aux données d'origine")
def reset(session_id: str, service: PreprocessingService = Depends(get_preprocessing_service)) -> StepResult:
    try:
        return StepResult(**service.reset(session_id))
    except SessionNotFound as exc:
        raise _not_found() from exc


@router.get(
    "/{session_id}/cleaned",
    summary="Télécharger le fichier nettoyé (CSV)",
    description="Renvoie les données actuelles en CSV. `bom=true` ajoute le BOM UTF-8 pour une ouverture correcte dans Excel.",
)
def download_cleaned(
    session_id: str,
    bom: bool = Query(default=False, description="Ajouter le BOM UTF-8 (accents dans Excel)"),
    service: PreprocessingService = Depends(get_preprocessing_service),
) -> Response:
    try:
        data, filename = service.cleaned_csv(session_id, bom=bom)
    except SessionNotFound as exc:
        raise _not_found() from exc
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": _attachment(filename)},
    )


def _attachment(filename: str) -> str:
    """En-tête Content-Disposition sûr : repli ASCII + nom UTF-8 encodé (RFC 6266)."""
    ascii_name = filename.encode("ascii", "ignore").decode() or "fichier_nettoye.csv"
    ascii_name = ascii_name.replace('"', "").replace("\\", "")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
