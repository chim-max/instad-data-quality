"""Human-validated corrections — never mutates the original file."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.analysis import Analysis, Anomaly, Correction, Decision
from app.services.case_service import CaseService
from app.services.file_service import FileService
from app.services.working_copy_service import WorkingCopyService


class CorrectionService:
    def __init__(self, settings: Settings, db: Session):
        self.settings = settings
        self.db = db
        self.files = FileService(settings)
        self.working = WorkingCopyService(settings, db)
        self.cases = CaseService(settings, db)

    def record_decision(
        self,
        analysis_id: str,
        anomaly_id: str,
        decision: str,
        comment: str | None = None,
        corrected_value: str | None = None,
        decided_by: str = "agent_humain",
        apply_to_column: bool = False,
        also_apply: list[str] | None = None,
        clear_value: bool = False,
        commit: bool = True,
        batch=None,
    ) -> tuple[Decision | None, int]:
        """Enregistre une décision humaine.

        - Anomalie d'une ligne : décision par CAS (cellule), voir CaseService.
        - Anomalie résumé de colonne (sans ligne) : comportement historique ; avec
          apply_to_column, la même décision est appliquée aux anomalies de ligne de la
          même colonne + catégorie encore ouvertes.
        Renvoie (décision principale, nombre d'anomalies fermées en plus).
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
        if decision == "reject" and not (comment or "").strip():
            raise HTTPException(
                status_code=400,
                detail="Une justification est obligatoire pour rejeter une anomalie (faux positif).",
            )

        own_batch = batch is None
        batch = batch or self.cases.new_batch()
        closed = 0
        try:
            if anomaly.row_index is not None:
                closed += self.cases.decide(
                    analysis,
                    anomaly,
                    decision,
                    corrected_value=corrected_value,
                    justification=comment,
                    also_apply=also_apply,
                    clear_value=clear_value,
                    decided_by=decided_by,
                    batch=batch,
                )
            else:
                closed += self._decide_column_summary(
                    analysis, anomaly, decision, comment, corrected_value, decided_by, batch
                )
            html_cleaned = anomaly.row_index is None and anomaly.category == "html_tags" and decision == "approve"
            # Carte « colonne entière » (ou carte globale sans colonne : Isolation Forest, doublons).
            if apply_to_column and anomaly.row_index is None and not html_cleaned:
                states = self.cases.states(analysis)
                for sibling in self._column_siblings(anomaly):
                    if states.get(sibling.id) is None or states[sibling.id].status not in {"pending", "to_reevaluate"}:
                        continue
                    closed += self.cases.decide(
                        analysis,
                        sibling,
                        decision,
                        corrected_value=corrected_value,
                        justification=comment,
                        decided_by=decided_by,
                        batch=batch,
                    )
            if own_batch:
                self.cases.finish(analysis, batch)
                if commit:
                    self.db.commit()
        except Exception:
            if own_batch:
                self.db.rollback()
                self.cases.forget_cache(analysis_id)
            raise
        primary = (
            self.db.query(Decision)
            .filter(Decision.anomaly_id == anomaly.id, Decision.active.is_(True))
            .order_by(Decision.created_at.desc())
            .first()
        )
        return primary, max(0, closed - 1)

    def _decide_column_summary(
        self,
        analysis: Analysis,
        anomaly: Anomaly,
        decision: str,
        comment: str | None,
        corrected_value: str | None,
        decided_by: str,
        batch,
    ) -> int:
        """Carte « colonne entière » (anomalie sans ligne).

        - Valeurs manquantes + Valider avec une valeur : remplit les manquants de la colonne ;
        - Balises HTML + Valider : retire les balises de toute la colonne ;
        - sinon : décision simple sur la carte (confirmer / rejeter / ignorer la colonne).
        Un action_id commun permet d'annuler la décision ET la correction de colonne.
        """
        action_id = str(uuid.uuid4())
        batch.action_ids.append(action_id)
        note = comment or ""
        if corrected_value:
            note = f"{note}\ncorrected_value={corrected_value}".strip()
        self.db.add(
            Decision(
                analysis_id=analysis.id,
                anomaly_id=anomaly.id,
                decision=decision,
                status={"approve": "approved", "reject": "rejected", "ignore": "ignored"}[decision],
                comment=note or None,
                decided_by=decided_by,
                via_category=anomaly.category,
                action_id=action_id,
            )
        )
        batch.decided.add(anomaly.id)
        if decision == "approve" and anomaly.category == "html_tags" and anomaly.column_name:
            return 1 + self.cases.clean_html_column(
                analysis, anomaly, action_id=action_id, comment=comment, decided_by=decided_by, batch=batch
            )
        has_value = corrected_value is not None and corrected_value.strip() != ""
        fill = decision == "approve" and has_value and anomaly.column_name and anomaly.category == "missing"
        self.db.add(
            Correction(
                analysis_id=analysis.id,
                anomaly_id=anomaly.id,
                kind="fill_column" if fill else "decision",
                column_name=anomaly.column_name,
                old_value=anomaly.current_value,
                new_value=corrected_value.strip() if has_value else None,
                decision=decision,
                justification=comment or None,
                action_id=action_id,
            )
        )
        return 1

    def _column_siblings(self, anomaly: Anomaly) -> list[Anomaly]:
        same_column = (
            Anomaly.column_name.is_(None) if anomaly.column_name is None else Anomaly.column_name == anomaly.column_name
        )
        return (
            self.db.query(Anomaly)
            .filter(
                Anomaly.analysis_id == anomaly.analysis_id,
                same_column,
                Anomaly.category == anomaly.category,
                Anomaly.id != anomaly.id,
                Anomaly.row_index.isnot(None),
            )
            .all()
        )

    def record_decisions(self, analysis_id: str, items: list[dict]) -> tuple[int, list[str]]:
        """Plusieurs décisions en une seule transaction (sélection de lignes dans le tableau).

        Tout ou rien : si une décision est refusée (ex. rejet sans justification), aucune
        n'est enregistrée. La re-détection est faite une seule fois pour tout le lot.
        Renvoie (nombre d'anomalies fermées, actions du lot) : les actions permettent
        d'annuler le lot entier (`undo_actions`).
        """
        analysis = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not analysis:
            raise HTTPException(status_code=404, detail="Analyse introuvable.")
        batch = self.cases.new_batch()
        total = 0
        try:
            for item in items:
                _, cascaded = self.record_decision(analysis_id=analysis_id, batch=batch, **item)
                total += 1 + cascaded
            self.cases.finish(analysis, batch)
        except Exception:
            self.db.rollback()
            self.cases.forget_cache(analysis_id)
            raise
        self.db.commit()
        return total, list(batch.action_ids)

    def undo_actions(self, analysis_id: str, action_ids: list[str]) -> int:
        """« Annuler la décision » d'un lot entier (actions renvoyées par `record_decisions`).

        Une seule transaction ; les actions déjà annulées sont ignorées. Renvoie le nombre
        d'anomalies rouvertes. L'historique est conservé (décisions désactivées, pas effacées).
        """
        analysis = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not analysis:
            raise HTTPException(status_code=404, detail="Analyse introuvable.")
        reopened = self.cases.undo_actions(analysis, action_ids)
        if reopened == 0:
            raise HTTPException(status_code=400, detail="Aucune décision active à annuler pour ce lot.")
        self.db.commit()
        self.cases.forget_cache(analysis_id)
        return reopened

    def undo_decision(self, analysis_id: str, anomaly_id: str, decided_by: str = "agent_humain") -> int:
        """« Annuler la décision » : annule toute l'action (cas, correction, re-détection).

        L'historique est conservé : les décisions sont désactivées, pas effacées.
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
        reopened = self.cases.undo(analysis, anomaly, decided_by=decided_by)
        self.db.commit()
        return reopened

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
        """Copie corrigée sous exports/ = copie de travail avec toutes les corrections validées.

        Même contenu que « Télécharger le fichier corrigé ». L'original reste intact (SHA-256
        vérifié avant et après l'écriture).
        """
        analysis = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not analysis or not analysis.working_path:
            raise HTTPException(status_code=404, detail="Analyse introuvable.")
        has_decision = (
            self.db.query(Decision.id)
            .filter(Decision.analysis_id == analysis_id, Decision.active.is_(True))
            .first()
        )
        if not has_decision:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Aucune décision à appliquer.",
            )
        return self.working.export(analysis)
