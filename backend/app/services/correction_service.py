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
from app.services.working_copy_service import WorkingCopyService, latest_statuses


class CorrectionService:
    def __init__(self, settings: Settings, db: Session):
        self.settings = settings
        self.db = db
        self.files = FileService(settings)
        self.working = WorkingCopyService(settings, db)

    def record_decision(
        self,
        analysis_id: str,
        anomaly_id: str,
        decision: str,
        comment: str | None = None,
        corrected_value: str | None = None,
        decided_by: str = "agent_humain",
        apply_to_column: bool = False,
        commit: bool = True,
    ) -> tuple[Decision, int]:
        """Record a human decision.

        Returns (primary_decision, cascaded_count).
        When apply_to_column is True, or the anomaly is already column-level
        (no row_index), the same decision is applied to all related anomalies
        of the same analysis + category + column that are not yet decided.
        """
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
        # Rejeter = déclarer un faux positif : la justification est obligatoire.
        # Approuver et Ignorer fonctionnent sans justification.
        if decision == "reject" and not (comment or "").strip():
            raise HTTPException(
                status_code=400,
                detail="Une justification est obligatoire pour rejeter une anomalie (faux positif).",
            )

        note = comment or ""
        if corrected_value is not None and corrected_value != "":
            note = f"{note}\ncorrected_value={corrected_value}".strip()

        cascade = bool(apply_to_column) or (
            anomaly.column_name is not None and anomaly.row_index is None
        )

        targets = self._targets_for_decision(anomaly, cascade=cascade)
        primary: Decision | None = None
        for target in targets:
            row = Decision(
                analysis_id=analysis_id,
                anomaly_id=target.id,
                decision=decision,
                comment=note or None,
                decided_by=decided_by,
            )
            self.db.add(row)
            # Journal de la copie de travail (+ modification si valeur corrigée approuvée)
            self.working.log_decision(analysis, target, decision, corrected_value, comment)
            if primary is None:
                primary = row

        assert primary is not None
        if commit:
            self.db.commit()
            self.db.refresh(primary)
        return primary, max(0, len(targets) - 1)

    def record_decisions(self, analysis_id: str, items: list[dict]) -> int:
        """Plusieurs décisions en une seule transaction (sélection de lignes dans le tableau).

        Tout ou rien : si une décision est refusée (ex. rejet sans justification), aucune
        n'est enregistrée.
        """
        total = 0
        try:
            for item in items:
                _, cascaded = self.record_decision(analysis_id=analysis_id, commit=False, **item)
                total += 1 + cascaded
        except Exception:
            self.db.rollback()
            raise
        self.db.commit()
        return total

    def _targets_for_decision(self, anomaly: Anomaly, *, cascade: bool) -> list[Anomaly]:
        if not cascade or not anomaly.column_name:
            return [anomaly]

        # Déjà traitées = dernière décision différente de « pending » (une annulation remet en attente)
        already = {
            anomaly_id
            for anomaly_id, state in latest_statuses(self.db, anomaly.analysis_id).items()
            if state != "pending"
        }

        siblings = (
            self.db.query(Anomaly)
            .filter(
                Anomaly.analysis_id == anomaly.analysis_id,
                Anomaly.column_name == anomaly.column_name,
                Anomaly.category == anomaly.category,
            )
            .all()
        )

        targets: list[Anomaly] = [anomaly]
        for sibling in siblings:
            if sibling.id == anomaly.id:
                continue
            if sibling.id in already:
                continue
            targets.append(sibling)
        return targets

    def undo_decision(self, analysis_id: str, anomaly_id: str, decided_by: str = "agent_humain") -> None:
        """« Annuler la décision » : l'anomalie repasse en attente, ses corrections sont retirées.

        L'historique est conservé : on ajoute une décision « pending » au lieu d'effacer.
        """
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
        if latest_statuses(self.db, analysis_id).get(anomaly_id, "pending") == "pending":
            raise HTTPException(status_code=400, detail="Aucune décision à annuler pour cette anomalie.")
        self.db.add(
            Decision(
                analysis_id=analysis_id,
                anomaly_id=anomaly_id,
                decision="pending",
                comment="Décision annulée",
                decided_by=decided_by,
            )
        )
        self.working.undo_anomaly(analysis, anomaly)
        self.db.commit()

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
        # Ignore les approbations annulées ensuite (dernière décision ≠ approve)
        statuses = latest_statuses(self.db, analysis_id)
        latest_approve: dict[str, Decision] = {}
        for d in sorted(decisions, key=lambda d: d.created_at):
            if d.anomaly_id and statuses.get(d.anomaly_id) == "approved":
                latest_approve[d.anomaly_id] = d
        decisions = list(latest_approve.values())
        if not decisions:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Aucune décision « approve » à appliquer.",
            )

        df = self.files.load_dataframe(Path(analysis.working_path)).copy()
        applied = 0
        # Prefer column-level approvals first (fill all nulls once)
        column_filled: set[str] = set()

        ordered = sorted(
            decisions,
            key=lambda d: 0 if self._is_column_level(d.anomaly_id) else 1,
        )

        for decision in ordered:
            if not decision.anomaly_id:
                continue
            anomaly = self.db.query(Anomaly).filter(Anomaly.id == decision.anomaly_id).first()
            if not anomaly or not anomaly.column_name:
                continue
            if anomaly.column_name not in df.columns:
                continue

            corrected = self._extract_corrected_value(decision.comment)

            if anomaly.row_index is None:
                # Whole-column: fill every currently missing cell
                mask = df[anomaly.column_name].isna()
                if corrected is None:
                    # Documented approve without replacement value — nothing to write
                    column_filled.add(anomaly.column_name)
                    applied += 1
                    continue
                n = int(mask.sum())
                if n:
                    df.loc[mask, anomaly.column_name] = corrected
                    applied += n
                column_filled.add(anomaly.column_name)
                continue

            if anomaly.column_name in column_filled:
                continue
            if anomaly.row_index is None:
                continue
            if corrected is None:
                df.at[anomaly.row_index, anomaly.column_name] = pd.NA
            else:
                df.at[anomaly.row_index, anomaly.column_name] = corrected
            applied += 1

        if applied == 0:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Aucune correction applicable (il faut des anomalies ligne+colonne "
                    "ou colonne entière approuvées, avec corrected_value optionnel)."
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

    def _is_column_level(self, anomaly_id: str | None) -> bool:
        if not anomaly_id:
            return False
        anomaly = self.db.query(Anomaly).filter(Anomaly.id == anomaly_id).first()
        return bool(anomaly and anomaly.column_name and anomaly.row_index is None)

    @staticmethod
    def _extract_corrected_value(comment: str | None) -> str | None:
        if not comment:
            return None
        for line in comment.splitlines():
            if line.startswith("corrected_value="):
                return line.split("=", 1)[1]
        return None
