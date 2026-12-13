"""Prétraitement des données — étape 1 avant l'analyse de qualité."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response

from app.schemas.preprocessing import StepResult
from app.services.preprocessing_service import (
    InvalidFile,
    PreprocessingService,
    SessionNotFound,
)

router = APIRouter(prefix="/preprocessing", tags=["preprocessing"])

MAX_UPLOAD_BYTES = 50 * 1024 * 1024

_service = PreprocessingService()  # un seul magasin de sessions partagé (prototype local)


def get_preprocessing_service() -> PreprocessingService:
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
async def create_session(
    file: UploadFile = File(..., description="Fichier CSV ou Excel (.xlsx)"),
    service: PreprocessingService = Depends(get_preprocessing_service),
) -> StepResult:
    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Fichier trop volumineux (50 Mo maximum).")
    try:
        return StepResult(**service.create(content, file.filename or "data.csv"))
    except InvalidFile as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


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
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
