"""Copie de travail « effective » = fichier de travail + journal des corrections.

Principes :
- Le fichier ORIGINAL n'est jamais lu ni écrit ici (son SHA-256 est revérifié à l'export).
- Le fichier de travail sur disque n'est pas réécrit à chaque clic : les corrections
  (cellules modifiées, doublons supprimés) sont enregistrées dans la table `corrections`
  puis rejouées en mémoire. Le fichier corrigé est produit à la demande (export).
- Les suppressions de lignes sont logiques : les numéros de ligne des anomalies restent
  donc valables et l'annulation consiste simplement à désactiver l'entrée du journal.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import get_extension
from app.models.analysis import Analysis, Anomaly, Correction, Decision
from app.services.file_service import FileService

# Statut d'une anomalie = dernière décision enregistrée (aucune décision → « pending »).
DECISION_TO_STATUS = {
    "approve": "approved",
    "reject": "rejected",
    "ignore": "ignored",
    "pending": "pending",
}

# Entrées du journal qui modifient réellement la copie de travail.
_EFFECT_KINDS = ("cell", "fill_column", "drop_rows")

# Petit cache (lecture seule) des fichiers de travail déjà chargés : évite de relire un gros
# fichier (100 000 lignes) à chaque requête. Clé : chemin + date de modification.
_FRAME_CACHE: dict[tuple[str, float], pd.DataFrame] = {}
# Cache de la copie effective. Clé : analyse + fichier + numéro de la dernière entrée du journal.
_EFFECTIVE_CACHE: dict[tuple[str, str, float, int], tuple[pd.DataFrame, frozenset[int]]] = {}
_CACHE_MAX = 2


def _remember(cache: dict, key, value) -> None:
    if len(cache) >= _CACHE_MAX:
        cache.pop(next(iter(cache)))
    cache[key] = value


def cached_working_frame(files: FileService, path: Path) -> pd.DataFrame:
    key = (str(path), path.stat().st_mtime)
    frame = _FRAME_CACHE.get(key)
    if frame is None:
        frame = files.load_dataframe(path).reset_index(drop=True)
        _remember(_FRAME_CACHE, key, frame)
    return frame


def latest_statuses(db: Session, analysis_id: str) -> dict[str, str]:
    """{anomaly_id: pending|approved|rejected|ignored} d'après la dernière décision."""
    rows = (
        db.query(Decision.anomaly_id, Decision.decision)
        .filter(Decision.analysis_id == analysis_id, Decision.anomaly_id.isnot(None))
        .order_by(Decision.created_at.asc())
        .all()
    )
    statuses: dict[str, str] = {}
    for anomaly_id, decision in rows:
        statuses[anomaly_id] = DECISION_TO_STATUS.get(decision, "pending")
    return statuses


def _cell_text(value: Any) -> str | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return str(value)


def _set_cell(df: pd.DataFrame, row: int, column: str, value: str) -> None:
    """Écrit `value` dans la cellule en respectant le type de la colonne si possible."""
    series = df[column]
    is_numeric = pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series)
    new: Any = value
    if is_numeric:
        try:
            number = float(value.strip().replace(",", "."))
        except ValueError:
            number = None
        if number is not None:
            if pd.api.types.is_integer_dtype(series) and number.is_integer():
                new = int(number)
            else:
                if pd.api.types.is_integer_dtype(series):
                    df[column] = series.astype("float64")
                new = number
        else:
            df[column] = series.astype(object)
    elif not (pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)):
        df[column] = series.astype(object)
    df.iloc[row, df.columns.get_loc(column)] = new


class WorkingCopyService:
    def __init__(self, settings: Settings, db: Session):
        self.settings = settings
        self.db = db
        self.files = FileService(settings)

    # ------------------------------------------------------------------ lecture
    def _version(self, analysis_id: str) -> int:
        return int(
            self.db.query(func.max(Correction.seq))
            .filter(Correction.analysis_id == analysis_id)
            .scalar()
            or 0
        )

    def effective(self, analysis: Analysis) -> tuple[pd.DataFrame, frozenset[int]]:
        """(copie de travail corrigée, lignes supprimées). Ne jamais modifier le résultat."""
        path = Path(analysis.working_path)
        base = cached_working_frame(self.files, path)
        key = (analysis.id, str(path), path.stat().st_mtime, self._version(analysis.id))
        hit = _EFFECTIVE_CACHE.get(key)
        if hit is not None:
            return hit

        entries = (
            self.db.query(Correction)
            .filter(
                Correction.analysis_id == analysis.id,
                Correction.active.is_(True),
                Correction.kind.in_(_EFFECT_KINDS),
            )
            .order_by(Correction.seq.asc())
            .all()
        )
        df = base
        copied = False
        deleted: set[int] = set()
        for entry in entries:
            if entry.kind == "drop_rows":
                payload = json.loads(entry.rows_json or "{}")
                deleted.update(int(i) for i in payload.get("rows", []))
                continue
            if not entry.column_name or entry.column_name not in df.columns or entry.new_value is None:
                continue
            if not copied:
                df = base.copy()
                copied = True
            if entry.kind == "cell":
                if entry.row_index is not None and 0 <= entry.row_index < len(df):
                    _set_cell(df, entry.row_index, entry.column_name, entry.new_value)
            elif entry.kind == "fill_column":
                for position in np.flatnonzero(df[entry.column_name].isna().to_numpy()):
                    _set_cell(df, int(position), entry.column_name, entry.new_value)

        result = (df, frozenset(deleted))
        _remember(_EFFECTIVE_CACHE, key, result)
        return result

    def materialize(self, analysis: Analysis) -> pd.DataFrame:
        """Copie de travail corrigée, lignes supprimées retirées (pour l'export)."""
        df, deleted = self.effective(analysis)
        if not deleted:
            return df
        keep = np.ones(len(df), dtype=bool)
        keep[[i for i in deleted if 0 <= i < len(df)]] = False
        return df[keep].reset_index(drop=True)

    def current_value(self, analysis: Analysis, row: int | None, column: str | None) -> str | None:
        if row is None or not column:
            return None
        df, _ = self.effective(analysis)
        if column not in df.columns or not 0 <= row < len(df):
            return None
        return _cell_text(df.iloc[row, df.columns.get_loc(column)])

    def log(self, analysis_id: str) -> list[Correction]:
        return (
            self.db.query(Correction)
            .filter(Correction.analysis_id == analysis_id)
            .order_by(Correction.seq.asc())
            .all()
        )

    # ----------------------------------------------------- décisions → journal
    def log_decision(
        self,
        analysis: Analysis,
        anomaly: Anomaly,
        decision: str,
        corrected_value: str | None,
        justification: str | None,
    ) -> None:
        """Trace une décision ; « approve » + valeur corrigée modifie la copie de travail.

        Ne fait pas de commit : l'appelant valide la transaction.
        """
        has_value = corrected_value is not None and corrected_value.strip() != ""
        if decision == "approve" and has_value and anomaly.column_name:
            kind = "cell" if anomaly.row_index is not None else "fill_column"
        else:
            kind = "decision"
        old = (
            self.current_value(analysis, anomaly.row_index, anomaly.column_name)
            if anomaly.row_index is not None
            else anomaly.current_value
        )
        self.db.add(
            Correction(
                analysis_id=analysis.id,
                anomaly_id=anomaly.id,
                kind=kind,
                row_index=anomaly.row_index,
                column_name=anomaly.column_name,
                old_value=old,
                new_value=corrected_value.strip() if has_value else None,
                decision=decision,
                justification=justification or None,
            )
        )

    def undo_anomaly(self, analysis: Analysis, anomaly: Anomaly) -> None:
        """Annule les modifications liées à une anomalie (sans commit)."""
        for entry in (
            self.db.query(Correction)
            .filter(
                Correction.analysis_id == analysis.id,
                Correction.anomaly_id == anomaly.id,
                Correction.active.is_(True),
            )
            .all()
        ):
            entry.active = False
        self.db.add(
            Correction(
                analysis_id=analysis.id,
                anomaly_id=anomaly.id,
                kind="undo",
                row_index=anomaly.row_index,
                column_name=anomaly.column_name,
                decision="pending",
                justification="Décision annulée",
            )
        )

    # ---------------------------------------------------------------- doublons
    def duplicate_groups(self, analysis: Analysis) -> list[list[int]]:
        """Groupes de lignes identiques encore présents (numéros de ligne 0-based, triés)."""
        df, deleted = self.effective(analysis)
        if df.empty:
            return []
        positions = np.arange(len(df))
        if deleted:
            keep = np.ones(len(df), dtype=bool)
            keep[[i for i in deleted if 0 <= i < len(df)]] = False
            view = df[keep]
            view.index = positions[keep]
        else:
            view = df.set_axis(positions, axis=0)
        mask = view.duplicated(keep=False)
        if not mask.any():
            return []
        dup = view[mask]
        grouped = dup.groupby(list(view.columns), dropna=False, sort=False).indices
        groups = [sorted(int(i) for i in dup.index[pos]) for pos in grouped.values()]
        return sorted((g for g in groups if len(g) > 1), key=lambda g: g[0])

    def can_undo_drop(self, analysis_id: str) -> bool:
        return self._last_drop(analysis_id) is not None

    def _last_drop(self, analysis_id: str) -> Correction | None:
        return (
            self.db.query(Correction)
            .filter(
                Correction.analysis_id == analysis_id,
                Correction.kind == "drop_rows",
                Correction.active.is_(True),
            )
            .order_by(Correction.seq.desc())
            .first()
        )

    def drop_duplicates(self, analysis: Analysis, decided_by: str = "agent_humain") -> int:
        """Supprime (logiquement) les doublons de la copie de travail ; garde la 1re occurrence."""
        groups = self.duplicate_groups(analysis)
        to_drop = [i for group in groups for i in group[1:]]
        if not to_drop:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Aucun doublon à supprimer.")

        # Les anomalies « doublon » encore en attente passent en « approuvé ».
        statuses = latest_statuses(self.db, analysis.id)
        pending_ids = [
            a.id
            for a in self.db.query(Anomaly)
            .filter(Anomaly.analysis_id == analysis.id, Anomaly.category == "duplicate")
            .all()
            if statuses.get(a.id, "pending") == "pending"
        ]
        note = "Doublons supprimés de la copie de travail (première occurrence conservée)."
        for anomaly_id in pending_ids:
            self.db.add(
                Decision(
                    analysis_id=analysis.id,
                    anomaly_id=anomaly_id,
                    decision="approve",
                    comment=note,
                    decided_by=decided_by,
                )
            )
        self.db.add(
            Correction(
                analysis_id=analysis.id,
                kind="drop_rows",
                decision="delete",
                new_value=f"{len(to_drop)} ligne(s) supprimée(s)",
                justification=note,
                rows_json=json.dumps({"rows": to_drop, "anomalies": pending_ids, "groups": len(groups)}),
            )
        )
        self.db.commit()
        return len(to_drop)

    def undo_drop(self, analysis: Analysis, decided_by: str = "agent_humain") -> int:
        """Annule la dernière suppression de doublons (les lignes réapparaissent)."""
        entry = self._last_drop(analysis.id)
        if entry is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Aucune suppression de doublons à annuler.",
            )
        payload = json.loads(entry.rows_json or "{}")
        entry.active = False
        for anomaly_id in payload.get("anomalies", []):
            self.db.add(
                Decision(
                    analysis_id=analysis.id,
                    anomaly_id=anomaly_id,
                    decision="pending",
                    comment="Suppression des doublons annulée.",
                    decided_by=decided_by,
                )
            )
        restored = len(payload.get("rows", []))
        self.db.add(
            Correction(
                analysis_id=analysis.id,
                kind="undo",
                decision="restore",
                new_value=f"{restored} ligne(s) restaurée(s)",
                justification="Annulation de la suppression des doublons",
            )
        )
        self.db.commit()
        return restored

    # ------------------------------------------------------------------ export
    def export(self, analysis: Analysis) -> Path:
        """Écrit la copie de travail corrigée sous exports/. L'original reste intact."""
        if not self.files.assert_original_intact(Path(analysis.original_path), analysis.sha256):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Refus : l'original ne correspond plus à l'empreinte SHA-256.",
            )
        df = self.materialize(analysis)
        ext = get_extension(analysis.original_filename) or ".csv"
        if ext not in (".csv", ".xlsx"):
            ext = ".csv"  # .sav : export texte, jamais de SPSS binaire réécrit
        stem = Path(analysis.original_filename).stem
        self.settings.exports_dir.mkdir(parents=True, exist_ok=True)
        out = self.settings.exports_dir / f"{analysis.id}__{stem}_corrige{ext}"
        if ext == ".xlsx":
            df.to_excel(out, index=False, engine="openpyxl")
        else:
            df.to_csv(out, index=False, encoding="utf-8-sig")
        if not self.files.assert_original_intact(Path(analysis.original_path), analysis.sha256):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Refus : l'original ne correspond plus à l'empreinte SHA-256.",
            )
        return out
