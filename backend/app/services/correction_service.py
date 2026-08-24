"""Human-validated corrections — never mutates the original file."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import get_extension
from app.models.analysis import Analysis, Anomaly, Decision
from app.services.file_service import FileService


class CorrectionService:
    def __init__(self, settings: Settings, db: Session):
        self.settings = settings
        self.db = db
        self.files = FileService(settings)

    def record_decision(
        self,
        analysis_id: str,
        anomaly_id: str,
        decision: str,
        comment: str | None = None,
        corrected_value: str | None = None,
        decided_by: str = "agent_humain",
    ) -> Decision:
        analysis = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not analysis:
            raise HTTPException(status_code=404, detail="Analyse introuvable.")
        anomaly = (
            self.db.query(Anomaly)
            .filter(Anomaly.id == anomaly_id, Anomaly.analysis_id == analysis_id)
            .first()
        )
        if not anomaly:
            raise HTTPException(status_code=404, detail="Anomalie introuvable.")
        if decision not in {"approve", "ignore", "reject"}:
            raise HTTPException(status_code=400, detail="Décision invalide.")

        note = comment or ""
        if corrected_value is not None and corrected_value != "":
            note = f"{note}\ncorrected_value={corrected_value}".strip()

        row = Decision(
            analysis_id=analysis_id,
            anomaly_id=anomaly_id,
            decision=decision,
            comment=note or None,
            decided_by=decided_by,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def list_decisions(self, analysis_id: str) -> list[Decision] | None:
        analysis = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not analysis:
            return None
        return (
            self.db.query(Decision)
            .filter(Decision.analysis_id == analysis_id)
            .order_by(Decision.created_at.asc())
            .all()
        )

    def apply_approved(self, analysis_id: str) -> Path:
        """Write a corrected COPY under exports/. Original remains untouched."""
        analysis = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not analysis or not analysis.working_path:
            raise HTTPException(status_code=404, detail="Analyse introuvable.")

        decisions = (
            self.db.query(Decision)
            .filter(Decision.analysis_id == analysis_id, Decision.decision == "approve")
            .all()
        )
        if not decisions:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Aucune décision « approve » à appliquer.",
            )

        df = self.files.load_dataframe(Path(analysis.working_path)).copy()
        applied = 0
        for decision in decisions:
            if not decision.anomaly_id:
                continue
            anomaly = self.db.query(Anomaly).filter(Anomaly.id == decision.anomaly_id).first()
            if not anomaly or anomaly.row_index is None or not anomaly.column_name:
                continue
            if anomaly.column_name not in df.columns:
                continue
            corrected = self._extract_corrected_value(decision.comment)
            if corrected is None:
                # approve without value → blank the cell (explicit human choice)
                df.at[anomaly.row_index, anomaly.column_name] = pd.NA
            else:
                df.at[anomaly.row_index, anomaly.column_name] = corrected
            applied += 1

        if applied == 0:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Aucune correction applicable (il faut des anomalies ligne+colonne "
                    "approuvées, avec corrected_value optionnel)."
                ),
            )

        self.settings.exports_dir.mkdir(parents=True, exist_ok=True)
        ext = get_extension(analysis.original_filename) or ".csv"
        if ext == ".sav":
            ext = ".csv"  # never overwrite/export binary SPSS as corrected silently
        out = self.settings.exports_dir / f"{analysis_id}__corrected{ext}"
        if ext == ".xlsx":
            df.to_excel(out, index=False, engine="openpyxl")
        else:
            df.to_csv(out, index=False, encoding="utf-8-sig")

        # Integrity check: original must still match stored hash
        if not self.files.assert_original_intact(Path(analysis.original_path), analysis.sha256):
            raise HTTPException(
                status_code=409,
                detail="Refus : l'original ne correspond plus à l'empreinte SHA-256.",
            )
        return out

    @staticmethod
    def _extract_corrected_value(comment: str | None) -> str | None:
        if not comment:
            return None
        for line in comment.splitlines():
            if line.startswith("corrected_value="):
                return line.split("=", 1)[1]
        return None
