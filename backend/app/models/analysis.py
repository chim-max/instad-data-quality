"""SQLAlchemy models for analyses, anomalies and human decisions."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid.uuid4())


class Workbook(Base):
    """Classeur Excel dont plusieurs feuilles sont analysées, chacune comme une analyse.

    Un seul fichier original (une empreinte SHA-256), partagé par les analyses des feuilles.
    """

    __tablename__ = "workbooks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    original_path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_hint: Mapped[str] = mapped_column(String(64), nullable=False)
    # « en cours » pendant l'analyse des feuilles, puis « terminé ».
    status: Mapped[str] = mapped_column(String(32), default="en cours", nullable=False)
    # Une entrée par feuille du fichier : nom, position, statut, raison, en-tête choisi, analyse.
    sheets_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    id_column: Mapped[str | None] = mapped_column(String(255), nullable=True)
    rules_profile: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Analysis(Base):
    """One analysis run for an uploaded original file."""

    __tablename__ = "analyses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    original_path: Mapped[str] = mapped_column(Text, nullable=False)
    working_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_hint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="completed", nullable=False)
    row_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    column_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_detail_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    profile_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    dictionary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    preview_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Instantané de la PREMIÈRE analyse (score, dimensions, totaux par type) pour la
    # « Comparaison avant / après ». Jamais modifié ensuite (sauf reconstruction approximative).
    initial_summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Lecture du fichier : feuille, ligne d'en-tête, lignes écartées (voir StructureService).
    structure_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Feuille d'un classeur multi-feuilles (None : fichier simple, comportement habituel).
    workbook_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    sheet_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Colonne identifiant détectée automatiquement et la raison (« nom » ou « unicité »).
    id_column: Mapped[str | None] = mapped_column(String(255), nullable=True)
    id_column_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    anomalies: Mapped[list[Anomaly]] = relationship(
        "Anomaly",
        back_populates="analysis",
        cascade="all, delete-orphan",
    )
    decisions: Mapped[list[Decision]] = relationship(
        "Decision",
        back_populates="analysis",
        cascade="all, delete-orphan",
    )


class Anomaly(Base):
    """Detected anomaly (certain error or value to verify)."""

    __tablename__ = "anomalies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    analysis_id: Mapped[str] = mapped_column(String(36), ForeignKey("analyses.id"), index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)  # missing, duplicate, ...
    severity: Mapped[str] = mapped_column(String(32), nullable=False)  # error | to_verify
    column_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    row_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    current_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    proposed_action: Mapped[str] = mapped_column(String(32), default="verify")  # correct|ignore|verify
    method: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extra_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    analysis: Mapped[Analysis] = relationship("Analysis", back_populates="anomalies")
    decisions: Mapped[list[Decision]] = relationship("Decision", back_populates="anomaly")


class Decision(Base):
    """Human validation trail (Phase 2 will write corrections here)."""

    __tablename__ = "decisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    analysis_id: Mapped[str] = mapped_column(String(36), ForeignKey("analyses.id"), index=True)
    anomaly_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("anomalies.id"), nullable=True)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)  # approve|reject|ignore|pending|delete
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[str] = mapped_column(String(128), default="agent_humain")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # --- Décisions par « cas » (cellule ligne + colonne) ---
    # Statut obtenu : pending | to_reevaluate | ignored | rejected | resolved_by_correction
    # | value_confirmed | resolved_row_deleted (vide pour les anciennes décisions).
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Valeur (forme canonique) sur laquelle porte la décision : si la copie de travail
    # change, la décision devient obsolète. Pour une anomalie de ligne : empreinte de la ligne.
    value_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    case_id: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Toutes les décisions produites par une même action partagent action_id (annulation groupée).
    action_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # Catégorie de l'anomalie sur laquelle l'utilisateur a agi (« Résolu via : … »).
    via_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    analysis: Mapped[Analysis] = relationship("Analysis", back_populates="decisions")
    anomaly: Mapped[Anomaly | None] = relationship("Anomaly", back_populates="decisions")


class Correction(Base):
    """Journal des corrections appliquées à la COPIE DE TRAVAIL (jamais à l'original).

    La copie de travail « effective » = fichier de travail + entrées actives de ce journal,
    rejouées dans l'ordre de `seq`. Les suppressions de lignes sont logiques : les numéros
    de ligne des anomalies restent ainsi valables, et l'annulation est triviale.

    kind : cell (valeur d'une cellule) | fill_column (remplir les manquants d'une colonne)
           | decision (décision sans modification) | drop_rows (suppression de doublons)
           | undo (trace d'une annulation)
    """

    __tablename__ = "corrections"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analysis_id: Mapped[str] = mapped_column(String(36), ForeignKey("analyses.id"), index=True)
    anomaly_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    row_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    column_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    justification: Mapped[str | None] = mapped_column(Text, nullable=True)
    rows_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # lignes supprimées
    case_id: Mapped[str | None] = mapped_column(String(300), nullable=True)
    action_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # {"closed": [{anomaly_id, category, status}], "new": [...], "reevaluated": [...]}
    closed_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
