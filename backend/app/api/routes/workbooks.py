"""Classeurs Excel multi-feuilles : une analyse par feuille, groupées sous un classeur."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.rate_limit import limiter, upload_limit
from app.database.session import get_db
from app.rules.profiles import is_valid_choice
from app.schemas.analysis import WorkbookCreated, WorkbookOut
from app.services.workbook_service import WorkbookService

router = APIRouter(prefix="/workbooks", tags=["workbooks"])


def get_workbook_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> WorkbookService:
    return WorkbookService(settings, db)


@router.post("", response_model=WorkbookCreated, status_code=status.HTTP_202_ACCEPTED)
@limiter.limit(upload_limit)  # même limitation de débit que POST /analyses
async def create_workbook(
    request: Request,  # requis par slowapi
    file: UploadFile = File(..., description="Classeur Excel (.xlsx)"),
    # Liste JSON des feuilles à analyser : [{"name": "jan", "header_row": 6}, …] (header_row facultatif).
    sheets: str = Form(...),
    id_column: str | None = Form(default=None),
    rules_profile: str | None = Form(default=None),
    service: WorkbookService = Depends(get_workbook_service),
) -> WorkbookCreated:
    if not is_valid_choice(rules_profile):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "unknown_rules_profile", "message": "Profil de règles inconnu."},
        )
    workbook = await service.create(file, sheets, id_column or None, rules_profile or None)
    overview = service.overview(workbook.id, light=True)
    return WorkbookCreated(workbook_id=workbook.id, sheets=overview.sheets)


@router.get("/{workbook_id}", response_model=WorkbookOut)
def get_workbook(
    workbook_id: str,
    light: bool = Query(default=False, description="Suivi de progression : sans recalcul des scores ni des cas"),
    service: WorkbookService = Depends(get_workbook_service),
) -> WorkbookOut:
    return service.overview(workbook_id, light=light)


@router.post("/{workbook_id}/sheets/{index}/retry", response_model=WorkbookOut)
def retry_sheet(
    workbook_id: str,
    index: int,
    service: WorkbookService = Depends(get_workbook_service),
) -> WorkbookOut:
    service.retry(workbook_id, index)
    return service.overview(workbook_id, light=True)

