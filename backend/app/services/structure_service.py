"""Lecture de la structure d'un fichier tabulaire : feuille, ligne d'en-tête, fin des données.

Un classeur Excel réel n'est pas toujours un tableau propre : récapitulatif en première feuille,
titre sur les premières lignes, en-têtes plus bas, lignes de formules vides, ligne TOTAL.

- Excel (.xlsx) : la feuille et la ligne d'en-tête sont détectées (ou choisies par l'utilisateur).
  Les lignes vides, les lignes « formules seules » (toutes les cellules sans formule sont vides)
  et la ligne TOTAL (avec ce qui la suit) sont écartées.
- CSV : comportement inchangé (en-tête en ligne 1) sauf si l'utilisateur choisit `header_row`.

Le fichier ORIGINAL n'est jamais modifié : seule la copie de travail est réécrite, et seulement
quand la lecture diffère de la lecture par défaut (pandas, première feuille, en-tête ligne 1).
"""

from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from collections.abc import Iterator

import pandas as pd
from fastapi import HTTPException, status

# Lignes examinées pour trouver l'en-tête.
HEADER_SCAN_ROWS = 30
# Lignes brutes renvoyées pour l'aperçu de la page d'import.
PREVIEW_RAW_ROWS = 15
PREVIEW_MAX_COLS = 15
# Texte des formules conservé pour le contrôle des formules (lu en texte, jamais évalué).
FORMULA_TEXT_MAX = 1000  # caractères gardés par formule
MAX_FORMULA_TEXTS = 200_000  # formules gardées par feuille ; au-delà, contrôle des formules non fait
TOTAL_RE = re.compile(r"^\s*(sous[\s-]*)?totaux?(\s+g[ée]n[ée]ral)?\b|^\s*totale?s?\b", re.IGNORECASE)


class StructureError(HTTPException):
    def __init__(self, code: str, message: str):
        super().__init__(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": code, "message": message})


def _is_formula(value: Any) -> bool:
    if isinstance(value, str):
        return value.startswith("=")
    return type(value).__name__ in {"ArrayFormula", "DataTableFormula"}


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, float) and math.isnan(value):
        return True
    return False


def _looks_numeric(text: str) -> bool:
    try:
        float(text.strip().replace(",", ".").replace(" ", ""))
        return True
    except ValueError:
        return False


def _is_header_text(value: Any) -> bool:
    """Texte plausible pour un nom de colonne (pas un nombre, pas une date)."""
    if not isinstance(value, str) or _is_empty(value):
        return False
    text = value.strip()
    if _looks_numeric(text):
        return False
    if re.fullmatch(r"\d{1,4}[/-]\d{1,2}[/-]\d{1,4}", text):
        return False
    return True


def _column_letter(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _cell_json(value: Any) -> Any:
    if _is_empty(value):
        return None
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (int, float, bool)):
        return value
    return str(value)[:80]


@dataclass
class _Row:
    number: int  # numéro de ligne Excel (1 = première ligne)
    values: list[Any]
    formulas: list[bool]
    # Texte des formules (None si pas de formule, ou texte non conservé : feuille trop grande).
    texts: list[str | None] = field(default_factory=list)

    def text(self, i: int) -> str | None:
        return self.texts[i] if i < len(self.texts) else None

    def filled(self) -> list[int]:
        return [i for i, v in enumerate(self.values) if not _is_empty(v)]

    def is_blank(self) -> bool:
        """Aucune valeur et aucune formule (une formule sans résultat en cache n'est pas « vide »)."""
        return not any(self.formulas) and all(_is_empty(v) for v in self.values)

    def is_formula_only(self) -> bool:
        """Au moins une formule et TOUTES les cellules sans formule sont vides.

        Une ligne avec une vraie donnée n'est jamais « formules seules », même si des valeurs valent 0.
        """
        has_formula = any(self.formulas)
        return has_formula and all(_is_empty(v) for v, f in zip(self.values, self.formulas) if not f)

    def first_text(self) -> str | None:
        for v, f in zip(self.values, self.formulas):
            if f or _is_empty(v):
                continue
            return v if isinstance(v, str) else None
        return None

    def is_total(self) -> bool:
        text = self.first_text()
        return bool(text and TOTAL_RE.match(text))


@dataclass
class TableGuess:
    header_row: int  # numéro Excel
    confidence: str  # « haute » / « faible »
    columns: list[str]
    column_indices: list[int]
    data: list[list[Any]]
    title_rows: int = 0
    blank_rows: int = 0
    formula_rows: int = 0
    total_rows: int = 0  # ligne TOTAL et lignes qui la suivent
    unnamed_columns: list[str] = field(default_factory=list)
    # Colonnes sans nom presque vides (> 90 % de cases vides ou de formules seules) : marges, notes.
    sparse_columns: list[str] = field(default_factory=list)
    dropped_columns: int = 0
    # Lignes lues (même ordre que `data`) : numéros Excel et formules, pour le contrôle des formules.
    source_rows: list[_Row] = field(default_factory=list, repr=False)
    header_pos: int = 0


@dataclass
class SheetScan:
    name: str
    rows: list[_Row]
    guess: TableGuess | None
    # Formules non conservées (plus de MAX_FORMULA_TEXTS) : contrôle des formules non fait.
    formulas_truncated: bool = False

    @property
    def score(self) -> float:
        """Taille du tableau détecté, divisée par deux si la détection est incertaine."""
        if self.guess is None or not self.guess.data:
            return 0.0
        size = len(self.guess.data) * len(self.guess.columns)
        return size * (1.0 if self.guess.confidence == "haute" else 0.5)


# ---------------------------------------------------------------------------- détection


def _is_header_candidate(row: _Row) -> bool:
    filled = row.filled()
    if len(filled) < 2:
        return False
    texts = [row.values[i] for i in filled if _is_header_text(row.values[i])]
    if len(texts) / len(filled) < 0.6:
        return False
    names = [str(t).strip().lower() for t in texts]
    return len(set(names)) >= 0.8 * len(names)


def _skippable(row: _Row) -> bool:
    return row.is_blank() or row.is_formula_only()


def _followed_by_data(rows: list[_Row], pos: int, header_width: int) -> tuple[bool, int]:
    """Les lignes suivant l'en-tête ressemblent-elles à des données ? Renvoie (oui/non, lignes vues)."""
    needed = max(2, math.ceil(0.4 * header_width))
    seen = good = 0
    for row in rows[pos + 1 :]:
        if _skippable(row):
            continue
        if row.is_total():
            break
        seen += 1
        if len(row.filled()) >= needed:
            good += 1
        if seen >= 5:
            break
    return (seen > 0 and good >= min(2, seen)), seen


def guess_header(rows: list[_Row]) -> tuple[int, str] | None:
    """Ligne d'en-tête probable (position dans `rows`) et confiance, en ignorant titres et vides."""
    first_filled: int | None = None
    for pos, row in enumerate(rows[:HEADER_SCAN_ROWS]):
        if _skippable(row):
            continue
        if first_filled is None:
            first_filled = pos
        if not _is_header_candidate(row):
            continue
        ok, _seen = _followed_by_data(rows, pos, len(row.filled()))
        if ok:
            all_text = all(_is_header_text(row.values[i]) for i in row.filled())
            confident = all_text and len(row.filled()) >= 2
            return pos, "haute" if confident else "faible"
    if first_filled is None:
        return None
    return first_filled, "faible"


def build_table(rows: list[_Row], header_pos: int, confidence: str) -> TableGuess:
    header = rows[header_pos]
    titles = sum(1 for r in rows[:header_pos] if not r.is_blank())
    blank = formula = total = 0
    data_rows: list[_Row] = []
    stopped = False  # la ligne TOTAL termine le tableau
    for row in rows[header_pos + 1 :]:
        if row.is_blank():
            if not stopped:
                blank += 1
            continue
        if stopped or row.is_total():
            # Ligne TOTAL puis tout ce qui suit (notes, signatures) : écartés.
            stopped = True
            total += 1
            continue
        if row.is_formula_only():
            formula += 1
            continue
        data_rows.append(row)

    width = max([len(header.values)] + [len(r.values) for r in data_rows]) if data_rows else len(header.values)
    indices: list[int] = []
    names: list[str] = []
    unnamed: list[str] = []
    sparse: list[str] = []
    dropped = 0
    for i in range(width):
        head = header.values[i] if i < len(header.values) else None
        has_data = any(i < len(r.values) and not _is_empty(r.values[i]) for r in data_rows)
        if _is_empty(head) and not has_data:
            dropped += 1
            continue
        if _is_empty(head):
            name = f"Sans en-tête ({_column_letter(i)})"
            unnamed.append(name)
            # Une case ne compte que si elle porte une valeur saisie (une formule seule ne compte pas).
            typed = sum(
                1
                for r in data_rows
                if i < len(r.values) and not _is_empty(r.values[i]) and not (i < len(r.formulas) and r.formulas[i])
            )
            if data_rows and typed / len(data_rows) < 1 - SPARSE_EMPTY_SHARE:
                sparse.append(name)
        else:
            name = head.strip() if isinstance(head, str) else str(head)
        indices.append(i)
        names.append(name)
    # Noms en double : suffixe comme pandas (« nom.1 », « nom.2 »).
    seen: dict[str, int] = {}
    unique: list[str] = []
    for name in names:
        if name in seen:
            seen[name] += 1
            unique.append(f"{name}.{seen[name]}")
        else:
            seen[name] = 0
            unique.append(name)
    data = [[r.values[i] if i < len(r.values) else None for i in indices] for r in data_rows]
    return TableGuess(
        header_row=header.number,
        confidence=confidence,
        columns=unique,
        column_indices=indices,
        data=data,
        title_rows=titles,
        blank_rows=blank,
        formula_rows=formula,
        total_rows=total,
        unnamed_columns=unnamed,
        sparse_columns=sparse,
        dropped_columns=dropped,
        source_rows=data_rows,
        header_pos=header_pos,
    )


# ---------------------------------------------------------------------------- lecture Excel


def _formula_text(value: Any) -> str | None:
    """Texte d'une formule, tel qu'enregistré dans le fichier. Jamais évalué ni exécuté."""
    if isinstance(value, str):
        return value[:FORMULA_TEXT_MAX] if value.startswith("=") else None
    if type(value).__name__ == "ArrayFormula":
        text = getattr(value, "text", None)
        return str(text)[:FORMULA_TEXT_MAX] if text else None
    return None  # table de données : forme inconnue, pas comparée


def _iter_sheets(
    source: Path | bytes,
    max_rows: int,
    max_cols: int,
    only: set[str] | None = None,
    truncated: list[str] | None = None,
) -> Iterator[tuple[str, list[_Row]]]:
    """Valeurs (résultats en cache des formules) et formules (texte), UNE feuille à la fois.

    `only` : noms des feuilles à lire (les autres ne sont pas parcourues).
    Les formules sont lues comme du texte : jamais calculées, jamais suivies (liens externes, DDE).
    `truncated` : reçoit le nom des feuilles dont les formules n'ont pas toutes été conservées.
    """
    import openpyxl

    def open_wb(data_only: bool):
        handle = io.BytesIO(source) if isinstance(source, bytes) else source
        return openpyxl.load_workbook(handle, read_only=True, data_only=data_only)

    values_wb, formulas_wb = open_wb(True), open_wb(False)
    try:
        for name in values_wb.sheetnames:
            if only is not None and name not in only:
                continue
            ws_v, ws_f = values_wb[name], formulas_wb[name]
            rows: list[_Row] = []
            limit = max_rows + HEADER_SCAN_ROWS + 1
            iter_v = ws_v.iter_rows(min_row=1, max_col=max_cols, values_only=True)
            iter_f = ws_f.iter_rows(min_row=1, max_col=max_cols, values_only=True)
            kept = 0
            for number, (vals, forms) in enumerate(zip(iter_v, iter_f), start=1):
                if number > limit:
                    break
                values = list(vals)
                flags = [_is_formula(v) for v in forms]
                flags += [False] * (len(values) - len(flags))
                flags = flags[: len(values)]
                # Le mode lecture seule complète chaque ligne jusqu'à max_col : on retire la fin vide.
                end = len(values)
                while end and _is_empty(values[end - 1]) and not flags[end - 1]:
                    end -= 1
                texts: list[str | None] = []
                if any(flags[:end]):
                    if kept < MAX_FORMULA_TEXTS:
                        texts = [_formula_text(v) if f else None for v, f in zip(forms[:end], flags[:end])]
                        kept += sum(1 for t in texts if t)
                    elif truncated is not None and name not in truncated:
                        truncated.append(name)
                rows.append(_Row(number=number, values=values[:end], formulas=flags[:end], texts=texts))
            while rows and rows[-1].is_blank() and not any(rows[-1].formulas):
                rows.pop()
            yield name, rows
    finally:
        values_wb.close()
        formulas_wb.close()


def iter_scans(
    source: Path | bytes, max_rows: int, max_cols: int, only: set[str] | None = None
) -> Iterator[SheetScan]:
    truncated: list[str] = []
    for name, rows in _iter_sheets(source, max_rows, max_cols, only, truncated):
        found = guess_header(rows)
        guess = build_table(rows, *found) if found else None
        yield SheetScan(name=name, rows=rows, guess=guess, formulas_truncated=name in truncated)


def scan_workbook(source: Path | bytes, max_rows: int, max_cols: int) -> list[SheetScan]:
    return list(iter_scans(source, max_rows, max_cols))


def sheet_names(source: Path | bytes) -> list[str]:
    """Noms des feuilles, sans lire leur contenu."""
    import openpyxl

    handle = io.BytesIO(source) if isinstance(source, bytes) else source
    wb = openpyxl.load_workbook(handle, read_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


def analysable(guess: TableGuess | None) -> tuple[bool, str | None]:
    """Une feuille est analysable si elle contient un tableau : au moins 2 colonnes et 1 ligne."""
    if guess is None:
        return False, "feuille vide"
    if len(guess.columns) < 2:
        return False, "aucun tableau détecté (moins de 2 colonnes)"
    if not guess.data:
        return False, "aucune ligne de données"
    return True, None


def recommended_sheet(scans: list[SheetScan]) -> SheetScan | None:
    """Feuille qui ressemble le plus à un tableau de données (la première en cas d'égalité)."""
    best: SheetScan | None = None
    for scan in scans:
        if best is None or scan.score > best.score:
            best = scan
    return best


def _raw_preview(rows: list[_Row]) -> list[dict[str, Any]]:
    out = []
    for row in rows[:PREVIEW_RAW_ROWS]:
        out.append({"row": row.number, "cells": [_cell_json(v) for v in row.values[:PREVIEW_MAX_COLS]]})
    return out


# ---------------------------------------------------------------------------- lecture CSV


def _csv_frame(source: Path | bytes, header_row: int, max_rows: int) -> pd.DataFrame:
    handle = io.BytesIO(source) if isinstance(source, bytes) else source
    return pd.read_csv(handle, skiprows=header_row - 1, nrows=max_rows + 1)


def _csv_raw_preview(source: Path | bytes) -> list[dict[str, Any]]:
    handle = io.BytesIO(source) if isinstance(source, bytes) else source
    raw = pd.read_csv(handle, header=None, nrows=PREVIEW_RAW_ROWS, dtype=str, keep_default_na=False,
                      on_bad_lines="skip", engine="python")
    return [
        {"row": i + 1, "cells": [None if v == "" else v[:80] for v in row[:PREVIEW_MAX_COLS]]}
        for i, row in enumerate(raw.values.tolist())
    ]


# ---------------------------------------------------------------------------- avertissement

UNNAMED_LIMIT = 0.30  # au-delà de 30 % de colonnes sans nom, la lecture est douteuse
SPARSE_EMPTY_SHARE = 0.90  # colonne sans nom vide à plus de 90 % : marge ou note, pas un signe de mauvaise lecture


def assess_structure(structure: dict[str, Any] | None, columns: list[str]) -> dict[str, Any]:
    """« Structure du fichier à vérifier » : colonnes sans nom, en-tête incertain, mauvaise feuille.

    Fonctionne aussi sans `structure` (analyses antérieures) : seuls les noms « Unnamed » comptent.
    """
    reasons: list[str] = []
    structure = structure or {}
    names = [str(c) for c in columns]
    unnamed = {n for n in names if n.startswith("Unnamed:")} | set(structure.get("unnamed_columns") or [])
    # Colonnes sans nom presque vides (marges, notes) : non comptées. Absent (analyses antérieures) : rien d'exclu.
    unnamed -= set(structure.get("sparse_columns") or [])
    unnamed &= set(names)
    if names and len(unnamed) / len(names) > UNNAMED_LIMIT:
        reasons.append(
            f"{len(unnamed)} colonne(s) sur {len(names)} sans nom ({round(100 * len(unnamed) / len(names))} %) : "
            "la ligne d'en-tête n'est probablement pas la bonne."
        )
    if structure.get("header_confidence") == "faible" and structure.get("header_mode") != "choisie":
        reasons.append(f"Ligne d'en-tête incertaine (ligne {structure.get('header_row')}).")
    sheets = structure.get("sheets") or []
    current = structure.get("sheet_name")
    if structure.get("sheet_mode") != "choisie" and current and len(sheets) > 1:
        mine = next((s for s in sheets if s.get("name") == current), None)
        bigger = max(
            (s for s in sheets if s.get("name") != current),
            key=lambda s: (s.get("data_rows") or 0) * (s.get("columns") or 0),
            default=None,
        )
        if (
            mine is not None
            and bigger is not None
            and (mine.get("columns") or 0) < 2
            and (bigger.get("data_rows") or 0) * (bigger.get("columns") or 0)
            > (mine.get("data_rows") or 0) * (mine.get("columns") or 0)
        ):
            reasons.append(
                f"La feuille « {current} » ne contient que {mine.get('columns') or 0} colonne(s), "
                f"alors que la feuille « {bigger.get('name')} » contient un tableau plus grand."
            )
    return {"doubtful": bool(reasons), "reasons": reasons}


def _sheet_check(name: str, guess: TableGuess) -> dict[str, Any]:
    """`assess_structure` pour une feuille donnée (feuille désignée : pas de contrôle « mauvaise feuille »)."""
    structure = {
        "sheet_name": name,
        "sheet_mode": "choisie",
        "header_row": guess.header_row,
        "header_mode": "détectée",
        "header_confidence": guess.confidence,
        "unnamed_columns": guess.unnamed_columns,
        "sparse_columns": guess.sparse_columns,
    }
    return assess_structure(structure, guess.columns)


# ---------------------------------------------------------------------------- contrôle des formules


def audit_fields(scan: SheetScan, guess: TableGuess, context: dict | None = None) -> dict[str, Any]:
    """Champs « excel_audit » et « uncached_formulas » de la description de la lecture."""
    from app.services.excel_audit_service import audit_sheet

    audit = audit_sheet(scan, guess, context)
    return {"uncached_formulas": audit["uncached_count"], "formula_audit_skipped": audit["skipped"], "excel_audit": audit}


# ---------------------------------------------------------------------------- API du service


class StructureService:
    def __init__(self, settings):
        self.settings = settings

    @property
    def _max_cols(self) -> int:
        return self.settings.max_columns + 50

    def inspect(self, source: Path | bytes, extension: str) -> dict[str, Any]:
        """Lecture seule (rien n'est enregistré) : feuilles, en-tête détecté, aperçu brut."""
        if extension == ".csv":
            return {
                "format": "csv",
                "sheets": [
                    {
                        "name": None,
                        "header_row": 1,
                        "header_confidence": "haute",
                        "columns": [],
                        "data_rows": None,
                        "recommended": True,
                        "preview": _csv_raw_preview(source),
                    }
                ],
            }
        if extension != ".xlsx":
            return {"format": extension.lstrip("."), "sheets": []}
        sheets = []
        best_index, best_score = None, -1.0
        for scan in iter_scans(source, self.settings.max_rows, self._max_cols):
            g = scan.guess
            ok, reason = analysable(g)
            if scan.score > best_score:
                best_index, best_score = len(sheets), scan.score
            sheets.append(
                {
                    "name": scan.name,
                    "header_row": g.header_row if g else None,
                    "header_confidence": g.confidence if g else "faible",
                    "columns": g.columns[:30] if g else [],
                    "data_rows": len(g.data) if g else 0,
                    "recommended": False,
                    "analysable": ok,
                    "reason": reason,
                    # Même contrôle que la section C, pour cette feuille lue telle que détectée.
                    "structure_check": _sheet_check(scan.name, g) if ok else None,
                    "preview": _raw_preview(scan.rows),
                }
            )
            # La feuille suivante est lue après : seul l'aperçu de celle-ci reste en mémoire.
        if best_index is not None:
            sheets[best_index]["recommended"] = True
        return {"format": "xlsx", "sheets": sheets}

    def prepare_working_copy(
        self,
        working_path: Path,
        extension: str,
        sheet_name: str | None,
        header_row: int | None,
        original_path: Path | None = None,
    ) -> dict[str, Any] | None:
        """Choisit la feuille et l'en-tête, réécrit la COPIE DE TRAVAIL si besoin et décrit la lecture.

        Renvoie None pour les formats sans structure à choisir (.sav). L'original n'est pas touché :
        Excel est lu depuis `original_path` (lecture seule) quand il est donné.
        """
        if header_row is not None and header_row < 1:
            raise StructureError("bad_header_row", "La ligne d'en-tête doit être un nombre supérieur ou égal à 1.")
        if extension == ".csv":
            return self._prepare_csv(working_path, header_row)
        if extension == ".xlsx":
            return self._prepare_xlsx(working_path, sheet_name, header_row, original_path)
        return None

    def _prepare_csv(self, working_path: Path, header_row: int | None) -> dict[str, Any]:
        info: dict[str, Any] = {
            "format": "csv",
            "sheet_name": None,
            "sheet_mode": None,
            "sheets": [],
            "header_row": header_row or 1,
            "header_mode": "choisie" if header_row else "défaut",
            "header_confidence": "haute",
            "title_rows": 0,
            "blank_rows": 0,
            "formula_rows": 0,
            "total_rows": 0,
            "dropped_columns": 0,
            "rewritten": False,
        }
        if header_row and header_row > 1:
            frame = _csv_frame(working_path, header_row, self.settings.max_rows)
            frame.to_csv(working_path, index=False)
            info["rewritten"] = True
            info["title_rows"] = header_row - 1
        return info

    def _prepare_xlsx(
        self, working_path: Path, sheet_name: str | None, header_row: int | None, original_path: Path | None = None
    ) -> dict[str, Any]:
        summaries: list[dict[str, Any]] = []
        first_name: str | None = None
        scan: SheetScan | None = None
        # Lecture seule de l'original (la copie de travail en est encore la copie exacte à ce stade).
        source = original_path if original_path is not None and original_path.exists() else working_path
        for current in iter_scans(source, self.settings.max_rows, self._max_cols):
            g = current.guess
            summaries.append(
                {"name": current.name, "data_rows": len(g.data) if g else 0, "columns": len(g.columns) if g else 0}
            )
            if first_name is None:
                first_name = current.name
            if sheet_name is not None:
                if current.name == sheet_name:
                    scan = current
            elif scan is None or current.score > scan.score:
                scan = current  # la meilleure feuille jusqu'ici ; les autres sont libérées
        if first_name is None:
            raise StructureError("empty_workbook", "Le classeur ne contient aucune feuille lisible.")
        if scan is None:
            raise StructureError("unknown_sheet", f"Feuille introuvable dans le classeur : « {sheet_name} ».")
        sheet_mode = "choisie" if sheet_name is not None else "unique" if len(summaries) == 1 else "auto"

        if header_row is not None:
            pos = next((i for i, r in enumerate(scan.rows) if r.number == header_row), None)
            if pos is None or scan.rows[pos].is_blank():
                raise StructureError(
                    "bad_header_row", f"La ligne {header_row} de la feuille « {scan.name} » est vide ou hors du tableau."
                )
            guess = build_table(scan.rows, pos, "haute")
            header_mode = "choisie"
        else:
            if scan.guess is None:
                raise StructureError("empty_sheet", f"La feuille « {scan.name} » ne contient aucune donnée.")
            guess = scan.guess
            header_mode = "détectée"

        first_filled = next((r.number for r in scan.rows if not r.is_blank()), 1)
        is_default = (
            scan.name == first_name
            and guess.header_row == first_filled
            and guess.blank_rows == 0
            and guess.formula_rows == 0
            and guess.total_rows == 0
            and guess.dropped_columns == 0
            and not guess.unnamed_columns
        )
        if not is_default:
            frame = pd.DataFrame(guess.data, columns=guess.columns)
            frame.to_excel(working_path, index=False, engine="openpyxl")
        return {
            "format": "xlsx",
            "sheet_name": scan.name,
            "sheet_mode": sheet_mode,
            "sheets": summaries,
            "header_row": guess.header_row,
            "header_mode": header_mode,
            "header_confidence": guess.confidence,
            "title_rows": guess.title_rows,
            "blank_rows": guess.blank_rows,
            "formula_rows": guess.formula_rows,
            "total_rows": guess.total_rows,
            "dropped_columns": guess.dropped_columns,
            "unnamed_columns": guess.unnamed_columns,
            "sparse_columns": guess.sparse_columns,
            "rewritten": not is_default,
            **audit_fields(scan, guess),
        }

    def extract_sheet(
        self, original_path: Path, sheet_name: str, header_row: int | None, out_path: Path, context: dict | None = None
    ) -> dict[str, Any]:
        """Classeur multi-feuilles : lit UNE feuille de l'original (lecture seule) et écrit sa copie
        de travail (tableau simple, en-tête en ligne 1). L'original n'est jamais modifié."""
        scans = iter_scans(original_path, self.settings.max_rows, self._max_cols, only={sheet_name})
        try:
            scan = next(scans, None)
        finally:
            scans.close()  # ferme le classeur tout de suite (verrou de fichier sous Windows)
        if scan is None:
            raise StructureError("unknown_sheet", f"Feuille introuvable dans le classeur : « {sheet_name} ».")
        if header_row is not None:
            pos = next((i for i, r in enumerate(scan.rows) if r.number == header_row), None)
            if pos is None or scan.rows[pos].is_blank():
                raise StructureError(
                    "bad_header_row", f"La ligne {header_row} de la feuille « {sheet_name} » est vide ou hors du tableau."
                )
            guess, header_mode = build_table(scan.rows, pos, "haute"), "choisie"
        else:
            guess, header_mode = scan.guess, "détectée"
        ok, reason = analysable(guess)
        if not ok or guess is None:
            raise StructureError("empty_sheet", f"Feuille « {sheet_name} » non analysée : {reason}.")
        pd.DataFrame(guess.data, columns=guess.columns).to_excel(out_path, index=False, engine="openpyxl")
        return {
            "format": "xlsx",
            "sheet_name": sheet_name,
            "sheet_mode": "classeur",
            "sheets": [],
            "header_row": guess.header_row,
            "header_mode": header_mode,
            "header_confidence": guess.confidence,
            "title_rows": guess.title_rows,
            "blank_rows": guess.blank_rows,
            "formula_rows": guess.formula_rows,
            "total_rows": guess.total_rows,
            "dropped_columns": guess.dropped_columns,
            "unnamed_columns": guess.unnamed_columns,
            "sparse_columns": guess.sparse_columns,
            "rewritten": True,
            **audit_fields(scan, guess, context),
        }
