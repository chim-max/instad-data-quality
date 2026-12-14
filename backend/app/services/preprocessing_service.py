"""Prétraitement des données avant l'analyse de qualité (demande du mentor).

Étapes : taille, doublons (afficher / supprimer), valeurs manquantes
(afficher / supprimer), balises HTML, dates aberrantes, fichier nettoyé.
Les données de travail sont gardées en mémoire (prototype local) ;
le fichier original n'est jamais modifié.
"""

from __future__ import annotations

import html
import io
import json
import os
import re
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from app.core.upload_security import neutralize_formulas

BLANK = r"^\s*$"
MAX_SESSIONS = 20
SESSION_TTL_SECONDS = 60 * 60  # sessions inactives purgées après 1 h (remplacé par les réglages)
PREVIEW_ROWS = 20
TABLE_ROWS = 100
ALLOWED_EXTENSIONS = {".csv", ".xlsx", ".xls"}
DATE_KEYWORDS = ("date", "naissance", "jour", "time")


class SessionNotFound(Exception):
    """Session de prétraitement inconnue ou expirée."""


class InvalidFile(Exception):
    """Fichier non lisible ou format non supporté."""


@dataclass
class _Session:
    filename: str
    original: pd.DataFrame
    current: pd.DataFrame
    last_used: float = 0.0


class PreprocessingService:
    def __init__(
        self,
        ttl_seconds: float = SESSION_TTL_SECONDS,
        max_rows: int | None = None,
        max_columns: int | None = None,
    ) -> None:
        self._sessions: OrderedDict[str, _Session] = OrderedDict()
        self._lock = threading.Lock()
        self.ttl_seconds = ttl_seconds
        self.max_rows = max_rows
        self.max_columns = max_columns

    # ---- gestion des sessions -------------------------------------------------
    def create(self, content: bytes, filename: str) -> dict[str, Any]:
        df = self._read(content, filename)
        self._check_limits(df)
        sid = uuid.uuid4().hex
        with self._lock:
            self._purge_expired()
            self._sessions[sid] = _Session(filename, df, df.copy(), time.monotonic())
            while len(self._sessions) > MAX_SESSIONS:
                self._sessions.popitem(last=False)
        return self._result(sid, "load", f"Fichier chargé : {self._size(df)}", df.head(PREVIEW_ROWS))

    def _get(self, sid: str) -> _Session:
        with self._lock:
            self._purge_expired()
            session = self._sessions.get(sid)
            if session is not None:
                session.last_used = time.monotonic()
                self._sessions.move_to_end(sid)
        if session is None:
            raise SessionNotFound(sid)
        return session

    def _purge_expired(self) -> None:
        """Libère la mémoire des sessions inactives depuis plus de `ttl_seconds` (verrou tenu)."""
        limit = time.monotonic() - self.ttl_seconds
        for sid in [k for k, s in self._sessions.items() if s.last_used < limit]:
            del self._sessions[sid]

    def _check_limits(self, df: pd.DataFrame) -> None:
        if self.max_columns is not None and df.shape[1] > self.max_columns:
            raise InvalidFile(f"Trop de colonnes : {self.max_columns} au maximum.")
        if self.max_rows is not None and df.shape[0] > self.max_rows:
            raise InvalidFile(f"Trop de lignes : {self.max_rows} au maximum.")

    # ---- étapes ---------------------------------------------------------------
    def size(self, sid: str) -> dict[str, Any]:
        s = self._get(sid)
        return self._result(sid, "size", f"Taille actuelle : {self._size(s.current)}", s.current.head(PREVIEW_ROWS))

    def show_duplicates(self, sid: str) -> dict[str, Any]:
        s = self._get(sid)
        df = s.current
        dup = df[df.duplicated(keep=False)]
        extra = int(df.duplicated().sum())
        msg = f"{extra} ligne(s) en double ({len(dup)} lignes concernées)."
        return self._result(sid, "duplicates", msg, dup.head(TABLE_ROWS))

    def remove_duplicates(self, sid: str) -> dict[str, Any]:
        s = self._get(sid)
        before = len(s.current)
        s.current = s.current.drop_duplicates().reset_index(drop=True)
        after = len(s.current)
        msg = f"Avant : {before} lignes | Après : {after} lignes | Supprimées : {before - after}"
        return self._result(sid, "remove_duplicates", msg, s.current.head(PREVIEW_ROWS), before)

    def show_missing(self, sid: str) -> dict[str, Any]:
        s = self._get(sid)
        clean = s.current.replace(BLANK, np.nan, regex=True)
        miss = clean.isna().sum()
        table = pd.DataFrame(
            {
                "Colonne": miss.index,
                "Manquantes / vides": miss.values,
                "%": (miss.values / max(len(s.current), 1) * 100).round(2),
            }
        )
        rows = int(clean.isna().any(axis=1).sum())
        msg = f"{rows} ligne(s) contiennent au moins une valeur manquante ou vide."
        return self._result(sid, "missing", msg, table)

    def remove_missing(self, sid: str) -> dict[str, Any]:
        s = self._get(sid)
        before = len(s.current)
        s.current = s.current.replace(BLANK, np.nan, regex=True).dropna().reset_index(drop=True)
        after = len(s.current)
        msg = f"Avant : {before} lignes | Après : {after} lignes | Supprimées : {before - after}"
        return self._result(sid, "remove_missing", msg, s.current.head(PREVIEW_ROWS), before)

    def clean_html(self, sid: str) -> dict[str, Any]:
        s = self._get(sid)
        new = s.current.copy()
        changed = 0
        for col in new.select_dtypes(include=["object", "string"]).columns:
            original = new[col]
            cleaned = original.map(
                lambda v: html.unescape(re.sub(r"<[^>]*>", "", v)).strip() if isinstance(v, str) else v
            )
            changed += int((original.astype(str) != cleaned.astype(str)).sum())
            new[col] = cleaned
        s.current = new
        return self._result(sid, "clean_html", f"{changed} cellule(s) nettoyée(s).", new.head(PREVIEW_ROWS))

    def bad_dates(self, sid: str) -> dict[str, Any]:
        s = self._get(sid)
        df = s.current
        this_year = datetime.now().year
        cols = [c for c in df.columns if any(k in str(c).lower() for k in DATE_KEYWORDS)]
        if not cols:
            return self._result(
                sid, "dates", "Aucune colonne de date trouvée (nom contenant 'date', 'naissance'...).",
                pd.DataFrame(columns=["Ligne", "Colonne", "Valeur", "Problème"]),
            )
        problems: list[tuple[int, str, Any, str]] = []
        for col in cols:
            raw = df[col]
            parsed = pd.to_datetime(raw, errors="coerce", dayfirst=True, format="mixed")
            for idx in df.index:
                value = raw[idx]
                if pd.isna(value) or str(value).strip() == "":
                    continue
                if pd.isna(parsed[idx]):
                    problems.append((int(idx) + 1, col, value, "Date illisible"))
                elif parsed[idx].year < 1900 or parsed[idx].year > this_year:
                    problems.append((int(idx) + 1, col, value, f"Année hors limites (1900-{this_year})"))
        table = pd.DataFrame(problems, columns=["Ligne", "Colonne", "Valeur", "Problème"])
        msg = f"{len(table)} date(s) aberrante(s) dans {cols}."
        return self._result(sid, "dates", msg, table.head(TABLE_ROWS))

    def reset(self, sid: str) -> dict[str, Any]:
        s = self._get(sid)
        s.current = s.original.copy()
        return self._result(
            sid, "reset", f"Données d'origine restaurées : {self._size(s.current)}", s.current.head(PREVIEW_ROWS)
        )

    def cleaned_csv(self, sid: str, bom: bool = False) -> tuple[bytes, str]:
        s = self._get(sid)
        base = os.path.splitext(s.filename)[0]
        # Formules (=, +, -, @) neutralisées : le CSV s'ouvre sans danger dans un tableur.
        text = neutralize_formulas(s.current).to_csv(index=False)
        data = text.encode("utf-8-sig" if bom else "utf-8")
        return data, f"{base}_nettoye.csv"

    # ---- utilitaires ----------------------------------------------------------
    @staticmethod
    def _size(df: pd.DataFrame) -> str:
        return f"{df.shape[0]} lignes x {df.shape[1]} colonnes"

    @staticmethod
    def _read(content: bytes, filename: str) -> pd.DataFrame:
        ext = os.path.splitext(filename or "")[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise InvalidFile(
                "Format non supporté pour le prétraitement (CSV ou Excel). "
                "Les fichiers SPSS (.sav) se téléversent directement à l'analyse."
            )
        try:
            if ext == ".csv":
                try:
                    df = pd.read_csv(io.BytesIO(content), sep=None, engine="python", encoding="utf-8")
                except UnicodeDecodeError:
                    df = pd.read_csv(io.BytesIO(content), sep=None, engine="python", encoding="latin-1")
            else:
                df = pd.read_excel(io.BytesIO(content))
        except Exception as exc:  # fichier corrompu, séparateur introuvable, etc.
            # Message générique : jamais le détail de l'exception (chemins, contenu).
            raise InvalidFile("Fichier illisible : contenu corrompu ou format non reconnu.") from exc
        df.columns = [str(c) for c in df.columns]
        # Pandas lit une colonne d'entiers contenant des vides comme des décimaux (34 -> 34.0).
        # On repasse ces colonnes en entiers « nullables » pour que le CSV nettoyé reste fidèle.
        for col in df.select_dtypes(include=["float"]).columns:
            values = df[col].dropna()
            if not values.empty and (values == values.round()).all():
                df[col] = df[col].astype("Int64")
        return df

    def _result(
        self,
        sid: str,
        step: str,
        message: str,
        table: pd.DataFrame,
        rows_before: int | None = None,
    ) -> dict[str, Any]:
        s = self._get(sid)
        records = json.loads(table.to_json(orient="records", date_format="iso", force_ascii=False))
        return {
            "session_id": sid,
            "filename": s.filename,
            "step": step,
            "message": message,
            "rows": int(s.current.shape[0]),
            "columns": int(s.current.shape[1]),
            "rows_before": rows_before,
            "rows_after": int(s.current.shape[0]) if rows_before is not None else None,
            "table_columns": [str(c) for c in table.columns],
            "table": records,
        }
