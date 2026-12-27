"""Classeur Excel multi-feuilles : chaque feuille choisie devient une analyse, groupée sous un classeur.

- Un seul fichier original (une empreinte SHA-256), jamais modifié, partagé par les feuilles.
- Chaque feuille a sa propre copie de travail (nom uuid), ses décisions, son score : rien n'est
  additionné entre feuilles, sauf des totaux de même nature (lignes, cas à traiter).
- Les feuilles sont analysées une par une en arrière-plan (un seul créneau d'analyse occupé),
  avec le délai habituel par feuille. Une feuille en échec peut être relancée.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.security import get_extension
from app.models.analysis import Analysis, Workbook
from app.schemas.analysis import WorkbookOut, WorkbookSheetOut
from app.services.analysis_service import AnalysisService, _analysis_slots
from app.services.case_service import CaseService
from app.services.file_service import FileService, StoredFile
from app.services.structure_service import StructureError, analysable, iter_scans, sheet_names

logger = logging.getLogger(__name__)

MAX_SHEETS = 20
WAITING, RUNNING, DONE, SKIPPED, FAILED = "en attente", "en cours", "analysée", "non analysée", "échec"
FINISHED = {DONE, SKIPPED, FAILED}
WORKBOOK_DONE = "terminé"  # statut du classeur une fois toutes ses feuilles traitées

# Classeurs dont l'analyse tourne dans ce processus. Un classeur « en cours » absent d'ici a été
# interrompu (redémarrage du serveur) : ses feuilles passent en « échec » et peuvent être relancées.
_RUNNING: set[str] = set()
_RUNNING_LOCK = threading.Lock()


def _error(code: str, message: str, http: int = 422) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": code, "message": message})


def parse_sheet_choices(raw: str | None) -> list[dict[str, Any]]:
    """Formulaire « sheets » : liste JSON de {name, header_row?}. Contrôlée avant tout enregistrement."""
    try:
        data = json.loads(raw or "")
    except ValueError:
        raise _error("bad_sheets", "Liste des feuilles illisible.") from None
    if not isinstance(data, list) or not data:
        raise _error("bad_sheets", "Choisissez au moins une feuille.")
    if len(data) > MAX_SHEETS:
        raise _error("too_many_sheets", f"Au plus {MAX_SHEETS} feuilles par classeur.")
    choices: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in data:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"]:
            raise _error("bad_sheets", "Chaque feuille doit avoir un nom.")
        name = item["name"]
        if name in seen:
            raise _error("bad_sheets", f"Feuille en double : « {name} ».")
        seen.add(name)
        header = item.get("header_row")
        if header is not None and (not isinstance(header, int) or isinstance(header, bool) or header < 1):
            raise _error("bad_header_row", "La ligne d'en-tête doit être un nombre supérieur ou égal à 1.")
        choices.append({"name": name, "header_row": header})
    return choices


class WorkbookService:
    def __init__(self, settings: Settings, db: Session):
        self.settings = settings
        self.db = db
        self.files = FileService(settings)

    # ------------------------------------------------------------------ création

    async def create(
        self, upload: UploadFile, sheets_form: str | None, id_column: str | None, rules_profile: str | None
    ) -> Workbook:
        choices = parse_sheet_choices(sheets_form)
        # Mêmes contrôles que POST /analyses (taille, extension, octets magiques, archive, ClamAV),
        # puis stockage sous un nom uuid : les noms de feuilles ne touchent jamais le disque.
        stored = await self.files.save_upload(upload)
        try:
            if get_extension(stored.stored_filename) != ".xlsx":
                raise _error("workbook_xlsx_only", "L'analyse de plusieurs feuilles concerne les classeurs .xlsx.")
            names = sheet_names(stored.original_path)
            unknown = [c["name"] for c in choices if c["name"] not in names]
            if unknown:
                raise _error("unknown_sheet", f"Feuille introuvable dans le classeur : « {unknown[0]} ».")
            if len(choices) < 2:
                raise _error("too_few_sheets", "Une seule feuille choisie : utilisez l'analyse simple.")
        except Exception:
            self.files.discard(stored)
            raise
        # Chaque feuille aura sa propre copie de travail : la copie complète du classeur est inutile.
        stored.working_path.unlink(missing_ok=True)

        chosen = {c["name"]: c for c in choices}
        sheets = [
            {
                "index": i,
                "name": name,
                "selected": name in chosen,
                "status": WAITING if name in chosen else SKIPPED,
                "reason": None if name in chosen else "non sélectionnée",
                "header_row": chosen[name]["header_row"] if name in chosen else None,
                "analysis_id": None,
            }
            for i, name in enumerate(names)
        ]
        workbook = Workbook(
            id=stored.analysis_id,
            original_filename=stored.original_filename,
            stored_filename=stored.stored_filename,
            original_path=str(stored.original_path),
            sha256=stored.sha256,
            file_size_bytes=stored.file_size_bytes,
            mime_hint=stored.mime_hint,
            status=RUNNING,
            sheets_json=json.dumps(sheets, ensure_ascii=False),
            id_column=id_column,
            rules_profile=rules_profile,
        )
        self._reserve(workbook.id)
        try:
            self.db.add(workbook)
            self.db.commit()
        except Exception:
            self._release(workbook.id)
            self.files.discard(stored)
            raise
        self._start(workbook.id, [s["index"] for s in sheets if s["selected"]], describe_skipped=True)
        return workbook

    def retry(self, workbook_id: str, index: int) -> Workbook:
        workbook = self._get(workbook_id)
        self._recover_interrupted(workbook)
        sheets = json.loads(workbook.sheets_json)
        entry = next((s for s in sheets if s["index"] == index), None)
        if entry is None:
            raise _error("unknown_sheet", "Feuille introuvable.", status.HTTP_404_NOT_FOUND)
        if entry["status"] != FAILED:
            raise _error("not_failed", "Seule une feuille en échec peut être relancée.", status.HTTP_409_CONFLICT)
        self._reserve(workbook.id)
        try:
            entry.update(status=WAITING, reason=None)
            workbook.sheets_json = json.dumps(sheets, ensure_ascii=False)
            workbook.status = RUNNING
            self.db.commit()
        except Exception:
            self._release(workbook.id)
            raise
        self._start(workbook.id, [index], describe_skipped=False)
        return workbook

    # ------------------------------------------------------------------ tâche de fond

    @staticmethod
    def _reserve(workbook_id: str) -> None:
        with _RUNNING_LOCK:
            if workbook_id in _RUNNING:
                raise _error("workbook_busy", "Analyse du classeur déjà en cours.", status.HTTP_409_CONFLICT)
            _RUNNING.add(workbook_id)

    @staticmethod
    def _release(workbook_id: str) -> None:
        with _RUNNING_LOCK:
            _RUNNING.discard(workbook_id)

    def _start(self, workbook_id: str, indices: list[int], describe_skipped: bool) -> None:
        factory = sessionmaker(bind=self.db.get_bind(), autocommit=False, autoflush=False)
        _spawn(_run_job, (self.settings, factory, workbook_id, indices, describe_skipped), f"classeur-{workbook_id[:8]}")

    # ------------------------------------------------------------------ lecture

    def _get(self, workbook_id: str) -> Workbook:
        self.db.expire_all()  # la tâche de fond écrit avec sa propre session : relire la base
        workbook = self.db.get(Workbook, workbook_id)
        if workbook is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Classeur introuvable.")
        return workbook

    def _recover_interrupted(self, workbook: Workbook) -> None:
        if workbook.status != RUNNING:
            return
        with _RUNNING_LOCK:
            if workbook.id in _RUNNING:
                return
        sheets = json.loads(workbook.sheets_json)
        for entry in sheets:
            if entry["status"] in {WAITING, RUNNING}:
                entry.update(status=FAILED, reason="analyse interrompue (redémarrage du serveur) : relancez la feuille")
        workbook.sheets_json = json.dumps(sheets, ensure_ascii=False)
        workbook.status = WORKBOOK_DONE
        self.db.commit()

    def overview(self, workbook_id: str, light: bool = False) -> WorkbookOut:
        """Une ligne par feuille. `light` (suivi de progression) : score initial, sans compter les cas."""
        workbook = self._get(workbook_id)
        self._recover_interrupted(workbook)
        sheets = json.loads(workbook.sheets_json)
        analyses = {a.id: a for a in self.db.query(Analysis).filter(Analysis.workbook_id == workbook.id).all()}
        cases = CaseService(self.settings, self.db) if not light else None
        out: list[WorkbookSheetOut] = []
        for entry in sheets:
            analysis = analyses.get(entry.get("analysis_id") or "")
            score = pending = None
            if analysis is not None:
                score = analysis.quality_score
                if cases is not None:
                    current = cases.current_score(analysis)
                    score = current.total if current is not None else score
                    anomalies = list(analysis.anomalies or [])
                    pending = CaseService.case_counts(anomalies, cases.states(analysis, anomalies))["pending"]
            out.append(
                WorkbookSheetOut(
                    index=entry["index"],
                    name=entry["name"],
                    status=entry["status"],
                    reason=entry.get("reason"),
                    header_row=entry.get("header_row"),
                    analysis_id=analysis.id if analysis is not None else None,
                    rows=analysis.row_count if analysis is not None else None,
                    columns=analysis.column_count if analysis is not None else None,
                    score=round(score, 2) if score is not None else None,
                    pending_cases=pending,
                )
            )
        selected = [s for s in sheets if s.get("selected")]
        scored = [s for s in out if s.score is not None]
        lowest = min(scored, key=lambda s: s.score) if scored else None  # type: ignore[arg-type,return-value]
        return WorkbookOut(
            id=workbook.id,
            original_filename=workbook.original_filename,
            sha256=workbook.sha256,
            file_size_bytes=workbook.file_size_bytes,
            created_at=workbook.created_at,
            status=workbook.status,
            original_preserved=self.files.shared_original_intact(Path(workbook.original_path), workbook.sha256),
            sheets=out,
            done=sum(1 for s in selected if s["status"] in FINISHED),
            total=len(selected),
            total_rows=sum(s.rows or 0 for s in out),
            total_pending_cases=sum(s.pending_cases or 0 for s in out),
            lowest_score=lowest.score if lowest else None,
            lowest_score_sheet=lowest.name if lowest else None,
        )


# ---------------------------------------------------------------------- exécution (thread)


def _spawn(target, args: tuple, name: str) -> None:
    """Lance la tâche en arrière-plan (remplacé par une exécution directe dans les tests)."""
    threading.Thread(target=target, args=args, name=name, daemon=True).start()


def _save_entry(db: Session, workbook_id: str, index: int, **changes: Any) -> Workbook:
    workbook = db.get(Workbook, workbook_id)
    db.refresh(workbook)
    sheets = json.loads(workbook.sheets_json)
    for entry in sheets:
        if entry["index"] == index:
            entry.update(changes)
    workbook.sheets_json = json.dumps(sheets, ensure_ascii=False)
    db.commit()
    return workbook


def _run_job(settings: Settings, factory, workbook_id: str, indices: list[int], describe_skipped: bool) -> None:
    slots = _analysis_slots(settings.max_concurrent_analyses)
    slots.acquire()  # attend un créneau libre ; le classeur n'en occupe qu'un pour toutes ses feuilles
    db = factory()
    try:
        context = _workbook_context(settings, db, workbook_id)
        for index in indices:
            _run_sheet(settings, db, workbook_id, index, context)
        if describe_skipped:
            _describe_skipped(settings, db, workbook_id)
        workbook = db.get(Workbook, workbook_id)
        db.refresh(workbook)
        workbook.status = WORKBOOK_DONE
        db.commit()
    except Exception as exc:  # noqa: BLE001 — journalise le type seulement
        logger.error("Échec de l'analyse d'un classeur (%s)", type(exc).__name__)
        db.rollback()
    finally:
        db.close()
        slots.release()
        WorkbookService._release(workbook_id)


def _workbook_context(settings: Settings, db: Session, workbook_id: str) -> dict | None:
    """Résumé de toutes les feuilles choisies (lecture seule de l'original) : contrôles entre feuilles.
    En cas d'échec, les feuilles sont contrôlées seules (rien n'est bloqué)."""
    from app.services.excel_audit_service import workbook_context

    workbook = db.get(Workbook, workbook_id)
    db.refresh(workbook)
    choices = [s for s in json.loads(workbook.sheets_json) if s.get("selected")]
    try:
        return workbook_context(Path(workbook.original_path), choices, settings.max_rows, settings.max_columns + 50)
    except Exception as exc:  # noqa: BLE001 — type seulement
        logger.warning("Résumé du classeur impossible (%s) : feuilles contrôlées seules", type(exc).__name__)
        return None


def _run_sheet(settings: Settings, db: Session, workbook_id: str, index: int, context: dict | None = None) -> None:
    workbook = _save_entry(db, workbook_id, index, status=RUNNING, reason=None)
    entry = next(s for s in json.loads(workbook.sheets_json) if s["index"] == index)
    service = AnalysisService(settings, db)
    working = settings.working_dir / f"{uuid.uuid4().hex}.xlsx"  # nom uuid, jamais le nom de la feuille
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        structure = service.structure.extract_sheet(
            Path(workbook.original_path), entry["name"], entry.get("header_row"), working, context
        )
        stored = StoredFile(
            analysis_id=str(uuid.uuid4()),
            original_filename=workbook.original_filename,
            stored_filename=working.name,
            original_path=Path(workbook.original_path),
            working_path=working,
            sha256=workbook.sha256,
            file_size_bytes=workbook.file_size_bytes,
            mime_hint=workbook.mime_hint,
        )
        future = executor.submit(
            service._compute, stored, workbook.id_column, workbook.rules_profile, None, None, structure
        )
        computed = future.result(timeout=settings.analysis_timeout_seconds)
        analysis, _ = service.persist(stored, computed, workbook_id=workbook_id, sheet_index=index)
        _save_entry(db, workbook_id, index, status=DONE, reason=None, analysis_id=analysis.id)
    except StructureError as exc:
        db.rollback()
        working.unlink(missing_ok=True)
        message = exc.detail.get("message") if isinstance(exc.detail, dict) else str(exc.detail)
        _save_entry(db, workbook_id, index, status=SKIPPED, reason=message)
    except FutureTimeout:
        db.rollback()
        _save_entry(
            db, workbook_id, index, status=FAILED,
            reason=f"délai dépassé ({settings.analysis_timeout_seconds} s) : relancez la feuille",
        )
    except Exception as exc:  # noqa: BLE001 — jamais de trace renvoyée ; type journalisé
        logger.error("Échec de l'analyse d'une feuille (%s)", type(exc).__name__)
        db.rollback()
        try:
            working.unlink(missing_ok=True)
        except OSError:
            pass
        _save_entry(db, workbook_id, index, status=FAILED, reason="erreur pendant l'analyse : relancez la feuille")
    finally:
        executor.shutdown(wait=False)


def _describe_skipped(settings: Settings, db: Session, workbook_id: str) -> None:
    """Feuilles non sélectionnées : précise si elles contiennent un tableau (lecture seule)."""
    workbook = db.get(Workbook, workbook_id)
    db.refresh(workbook)
    sheets = json.loads(workbook.sheets_json)
    skipped = {s["name"] for s in sheets if not s.get("selected")}
    if not skipped:
        return
    reasons: dict[str, str] = {}
    max_cols = settings.max_columns + 50
    for scan in iter_scans(Path(workbook.original_path), settings.max_rows, max_cols, only=skipped):
        ok, reason = analysable(scan.guess)
        reasons[scan.name] = "non sélectionnée" if ok else (reason or "aucun tableau détecté")
    for entry in sheets:
        if entry["name"] in reasons:
            entry["reason"] = reasons[entry["name"]]
    workbook.sheets_json = json.dumps(sheets, ensure_ascii=False)
    db.commit()
