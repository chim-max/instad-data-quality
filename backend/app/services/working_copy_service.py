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
from app.core.upload_security import neutralize_formulas
from app.models.analysis import Analysis, Correction
from app.services.file_service import FileService

# Entrées du journal qui modifient réellement la copie de travail.
_EFFECT_KINDS = ("cell", "fill_column", "drop_rows", "strip_html")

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
    """Écrit `value` dans la cellule en respectant le type de la colonne si possible.

    Valeur vide (« Mettre à vide ») : la cellule devient manquante (NaN), comme dans le fichier lu.
    """
    series = df[column]
    if not value.strip():
        if pd.api.types.is_integer_dtype(series) or pd.api.types.is_bool_dtype(series):
            df[column] = series.astype("float64" if pd.api.types.is_integer_dtype(series) else object)
        df.iloc[row, df.columns.get_loc(column)] = np.nan
        return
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


def _strip_column(df: pd.DataFrame, column: str) -> None:
    """Retire balises et entités HTML de toutes les cellules texte d'une colonne (copie de travail)."""
    from app.services.format_service import HTML_ANY, strip_html  # import local : évite un cycle

    series = df[column]
    if not (pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)):
        return
    text = series.astype("string")
    mask = (text.str.contains(HTML_ANY, regex=True) & series.notna()).fillna(False).to_numpy(dtype=bool)
    if not mask.any():
        return
    cleaned = series.astype(object).copy()
    cleaned[mask] = [strip_html(str(v)) for v in series[mask]]
    df[column] = cleaned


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
            if entry.kind == "strip_html" and entry.column_name in df.columns:
                # Nettoyage des balises HTML de toute la colonne (validation de la carte « colonne »).
                if not copied:
                    df = base.copy()
                    copied = True
                _strip_column(df, entry.column_name)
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

    # ------------------------------------------------------------------ export
    def export(self, analysis: Analysis) -> Path:
        """Écrit la copie de travail corrigée sous exports/. L'original reste intact."""
        if not self.files.assert_original_intact(Path(analysis.original_path), analysis.sha256):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Refus : l'original ne correspond plus à l'empreinte SHA-256.",
            )
        # Cellules commençant par = + - @ préfixées d'une apostrophe : le tableur ne les
        # exécute pas comme formules (injection CSV/Excel).
        df = neutralize_formulas(self.materialize(analysis))
        ext = get_extension(analysis.original_filename) or ".csv"
        if ext not in (".csv", ".xlsx"):
            ext = ".csv"  # .sav : export texte, jamais de SPSS binaire réécrit
        stem = Path(analysis.original_filename).stem
        self.settings.exports_dir.mkdir(parents=True, exist_ok=True)
        self.files.purge_old_exports()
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
