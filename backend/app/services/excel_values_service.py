"""Contrôles Excel sur les valeurs, sans profil de règles : types, formats, signes, doublons, variantes.

Lus sur les cellules brutes de l'original (lecture seule) : « N/A » saisi est un texte, pas une case vide.
Les décisions « colonne » (type dominant, format dominant, signe, quasi-unicité, fréquences) sont prises
sur la même colonne de toutes les feuilles analysées du classeur (`context`), sinon sur la feuille seule.
Tous les constats sont « à vérifier », avec une raison courte.

Seuils (nos propres choix, fixés avant la comparaison aux fichiers de test) :
- type dominant : au moins 5 valeurs, 80 % de nombres ou de dates ;
- format dominant : au moins 10 valeurs, plus de 90 % de la même forme, forme contenant un chiffre ;
- signe : au moins 5 nombres, plus de 95 % strictement positifs ;
- quasi-unique : au moins 5 valeurs, au moins 90 % de valeurs distinctes (texte ou entiers seulement) ;
- ligne répétée : au moins 3 cellules remplies, colonnes sans nom ignorées.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, time
from typing import Any

from app.services.structure_service import SheetScan, TableGuess, _is_empty

MIN_TYPED = 5
TYPE_SHARE = 0.80
MIN_FORMAT = 10
FORMAT_SHARE = 0.90
MIN_SIGN = 5
SIGN_SHARE = 0.95
MIN_UNIQUE = 5
UNIQUE_SHARE = 0.90
MIN_ROW_CELLS = 3

# Textes que pandas lit comme « vide » : ici ce sont des textes saisis, pas des cases vides.
NA_TEXTS = {"#N/A", "#N/A N/A", "#NA", "-1.#IND", "-1.#QNAN", "-NaN", "-nan", "1.#IND", "1.#QNAN", "<NA>", "N/A",
            "NA", "NULL", "NaN", "None", "n/a", "nan", "null"}
EXCEL_ERRORS = {"#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A", "#GETTING_DATA", "#SPILL!", "#CALC!"}

_NUMBER_TEXT = re.compile(r"^[+-]?(\d{1,3}([ \u00a0\u202f.]\d{3})+|\d+)([.,]\d+)?\s*(€|eur|fdj|\$)?$", re.IGNORECASE)
_DATE_TEXT = re.compile(r"^(\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{1,2}-\d{1,2})(\s+\d{1,2}:\d{2}(:\d{2})?)?$")
_IPV4 = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$")
_CVE = re.compile(r"^CVE-\d{4}-\d{4,}$")


def norm(text: Any) -> str:
    """Sans accents, minuscules, espaces simples : « Élise  Martin » et « elise martin » sont égaux."""
    raw = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", raw).strip().lower()


def _kind(value: Any) -> str:
    if _is_empty(value):
        return "empty"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, (datetime, date, time)):
        return "date"
    return "text"


def _plain(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, str):
        return value.strip()
    return value


def shape(text: str) -> str:
    """Forme d'un code : majuscule → A, minuscule → a, chiffre → 9, suites regroupées (FAC-0012 → A-9)."""
    out = []
    for ch in text:
        c = "A" if ch.isupper() else "a" if ch.islower() else "9" if ch.isdigit() else ch
        if not out or out[-1] != c or c not in "Aa9":
            out.append(c)
    return "".join(out)


def _show(value: Any) -> str:
    if isinstance(value, float):
        return format(value, ".15g").replace(".", ",")
    return str(value)[:80]


# ---------------------------------------------------------------------------- résumé d'une feuille


def digest(scan: SheetScan, guess: TableGuess) -> dict[str, Any]:
    """Cellules utiles d'une feuille, par colonne nommée (clé = nom normalisé). Données de type simple."""
    unnamed = set(guess.unnamed_columns)
    columns: dict[str, dict[str, Any]] = {}
    for k, i in enumerate(guess.column_indices):
        name = guess.columns[k]
        if name in unnamed:
            continue
        cells = []
        for pos, r in enumerate(guess.source_rows):
            value = r.values[i] if i < len(r.values) else None
            formula = i < len(r.formulas) and r.formulas[i]
            kind = _kind(value)
            if kind != "empty":
                cells.append((pos, r.number, kind, _plain(value), bool(formula)))
        columns[norm(name)] = {"name": name, "index": i, "cells": cells}
    rows = []
    for pos, r in enumerate(guess.source_rows):
        items = []
        for k, i in enumerate(guess.column_indices):
            if guess.columns[k] in unnamed or i >= len(r.values) or _is_empty(r.values[i]):
                continue
            items.append(f"{norm(guess.columns[k])}={_plain(r.values[i])!r}")
        if len(items) >= MIN_ROW_CELLS:
            rows.append((pos, r.number, hashlib.sha1("|".join(sorted(items)).encode("utf-8")).hexdigest()))
    return {"sheet": scan.name, "columns": columns, "rows": rows}


# ---------------------------------------------------------------------------- contrôles


def audit_values(own: dict[str, Any], others: list[dict[str, Any]], add, order: list[str] | None = None) -> dict[str, list[int]]:
    """6 à 11. Renvoie {colonne: positions} des textes « vides pour pandas » (N/A…), à ne pas compter manquants."""
    na_text: dict[str, list[int]] = {}
    order = order or [own["sheet"]]  # ordre des feuilles du classeur : l'original est la 1re occurrence
    for key, col in own["columns"].items():
        name, i, cells = col["name"], col["index"], col["cells"]
        pooled = list(cells) + [c for o in others for c in (o["columns"].get(key) or {}).get("cells", [])]
        for pos, _row, kind, value, formula in cells:
            if kind == "text" and not formula and value in NA_TEXTS:
                na_text.setdefault(name, []).append(pos)
        dominant = _dominant(pooled)
        _types(name, i, cells, pooled, dominant, add)
        if dominant is None:  # colonne de nombres ou de dates : le contrôle de type suffit
            _formats(name, i, cells, pooled, add)
        _signs(name, i, cells, pooled, add)
        _unique(name, i, key, cells, pooled, own, others, order, add)
        _variants(name, i, cells, pooled, add)
    _rows(own, others, order, add)
    return na_text


def _kinds(pooled) -> Counter:
    """Types des valeurs ; un nombre ou une date saisis en texte comptent comme nombre ou date."""
    kinds: Counter = Counter()
    for _, _, kind, value, _ in pooled:
        if kind == "text":
            if value in EXCEL_ERRORS:
                continue
            kind = "date" if _DATE_TEXT.match(value) else "number" if _NUMBER_TEXT.match(value) else "text"
        kinds[kind] += 1
    return kinds


def _dominant(pooled) -> str | None:
    kinds = _kinds(pooled)
    total = sum(kinds.values())
    if total < MIN_TYPED:
        return None
    if kinds["number"] >= TYPE_SHARE * total:
        return "number"
    if kinds["date"] >= TYPE_SHARE * total:
        return "date"
    return None


def _types(name, i, cells, pooled, dominant, add) -> None:
    """6. Texte dans une colonne de nombres ou de dates."""
    if dominant is None:
        return
    kinds = _kinds(pooled)
    total = sum(kinds.values())
    for pos, row, kind, value, formula in cells:
        if kind != "text" or formula or value in EXCEL_ERRORS:
            continue
        if dominant == "date" and _DATE_TEXT.match(value):
            continue  # date saisie en texte (jj/mm/aa) : acceptée comme date
        if dominant == "number" and _NUMBER_TEXT.match(value):
            add("nombre_en_texte", name, i, row, pos, value=value, reason="nombre saisi en texte, il ne se calcule pas")
        else:
            what = "d'un nombre" if dominant == "number" else "d'une date"
            add("texte_type", name, i, row, pos, value=value,
                reason=f"texte à la place {what} (la colonne contient {round(100 * kinds[dominant] / total)} % "
                + ("de nombres)" if dominant == "number" else "de dates)"))


def _formats(name, i, cells, pooled, add) -> None:
    """7. Format dominant (adresse IPv4, CVE, code) : les valeurs d'une autre forme sont signalées."""
    texts = [str(value) for _, _, kind, value, _ in pooled if kind == "text" and value not in EXCEL_ERRORS]
    if len(texts) < MIN_FORMAT:
        return
    ipv4 = sum(1 for t in texts if _IPV4.match(t))
    if ipv4 > FORMAT_SHARE * len(texts):
        for pos, row, kind, value, _ in cells:
            if kind != "text":
                continue
            if not _IPV4.match(str(value)):
                add("format_minoritaire", name, i, row, pos, value=value, reason="pas une adresse IPv4, comme le reste de la colonne")
            elif any(int(p) > 255 for p in str(value).split(".")):
                add("format_minoritaire", name, i, row, pos, value=value, reason="adresse IPv4 impossible (nombre supérieur à 255)")
        return
    cve = sum(1 for t in texts if _CVE.match(t))
    if cve > FORMAT_SHARE * len(texts):
        for pos, row, kind, value, _ in cells:
            if kind == "text" and not _CVE.match(str(value)):
                add("format_minoritaire", name, i, row, pos, value=value, reason="pas au format CVE-AAAA-NNNN du reste de la colonne")
        return
    shapes = Counter(shape(t) for t in texts)
    dominant, count = shapes.most_common(1)[0]
    if count > FORMAT_SHARE * len(texts) and "9" in dominant:
        for pos, row, kind, value, _ in cells:
            if kind == "text" and shape(str(value)) != dominant:
                add("format_minoritaire", name, i, row, pos, value=value,
                    reason=f"forme différente du reste de la colonne ({round(100 * count / len(texts))} % ont la même forme)")


def _signs(name, i, cells, pooled, add) -> None:
    """8. Zéro ou négatif dans une colonne presque toujours positive."""
    numbers = [value for _, _, kind, value, _ in pooled if kind == "number"]
    if len(numbers) < MIN_SIGN:
        return
    positive = sum(1 for v in numbers if v > 0)
    if positive <= SIGN_SHARE * len(numbers) or positive == len(numbers):
        return
    for pos, row, kind, value, _ in cells:
        if kind == "number" and value <= 0:
            add("signe_inattendu", name, i, row, pos, value=_show(value),
                reason=f"{'zéro' if value == 0 else 'valeur négative'} dans une colonne positive à {round(100 * positive / len(numbers))} %")


def _unique_value(kind: str, value: Any) -> str | None:
    if kind == "text":
        return norm(value) or None
    if kind == "number" and float(value).is_integer():
        return str(int(value))
    return None


def _group_text(members: list[tuple[str, int]], own_sheet: str) -> str:
    """« original : « jan » ligne 7 ; répétée : ligne Excel 13, « fev » ligne 4 »."""

    def label(sheet: str, row: int) -> str:
        return f"ligne Excel {row}" if sheet == own_sheet else f"« {sheet} » ligne {row}"

    first, rest = members[0], members[1:]
    shown = ", ".join(label(s, r) for s, r in rest[:5]) + (" …" if len(rest) > 5 else "")
    return f"original : {label(*first)} ; répétée : {shown}"


def _report_groups(kind: str, name, i, groups: dict[str, list[tuple[int, str, int, int | None]]], own, add, what: str):
    """UNE carte par groupe : sur la 1re ligne répétée de cette feuille ; l'original n'est pas une erreur.

    `groups` : clé → [(ordre de la feuille, feuille, ligne Excel, position si feuille courante)]."""
    for members in groups.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda m: (m[0], m[2]))
        repeated = [m for m in members[1:] if m[1] == own["sheet"]]
        if not repeated:
            continue  # cette feuille n'a que l'original : la carte est sur la feuille de la répétition
        first = repeated[0]
        add(kind, name, i, first[2], first[3],
            reason=f"{what} sur {len(members)} lignes — " + _group_text([(m[1], m[2]) for m in members], own["sheet"]),
            group=[{"sheet": m[1], "excel_row": m[2], "original": k == 0} for k, m in enumerate(members)],
            repeated_rows=[m[3] for m in repeated],
            other_sheet=any(m[1] != own["sheet"] for m in members))


def _unique(name, i, key, cells, pooled, own, others, order, add) -> None:
    """9. Doublon dans une colonne presque unique (texte ou entiers), sans casse, espaces ni accents."""
    # Résultats de formules : calculés, pas des identifiants.
    pooled = [c for c in pooled if not c[4]]
    if any(kind == "number" and not float(value).is_integer() for _, _, kind, value, _ in pooled):
        return  # montants : deux montants égaux ne sont pas un doublon
    if any(kind == "date" for _, _, kind, _, _ in pooled):
        return
    values = [_unique_value(kind, value) for _, _, kind, value, _ in pooled]
    values = [v for v in values if v]
    if len(values) < MIN_UNIQUE or len(set(values)) < UNIQUE_SHARE * len(values):
        return
    groups: dict[str, list] = defaultdict(list)
    for o in [own, *others]:
        rank = order.index(o["sheet"]) if o["sheet"] in order else len(order)
        for pos, row, kind, value, formula in (o["columns"].get(key) or {}).get("cells", []):
            v = None if formula else _unique_value(kind, value)
            if v:
                groups[v].append((rank, o["sheet"], row, pos if o is own else None))
    _report_groups("valeur_en_double", name, i, groups, own, add, "valeur qui devrait être unique, présente")


def _variants(name, i, cells, pooled, add) -> None:
    """11. Variante d'écriture d'une valeur plus fréquente (espaces, casse, accents)."""
    raw = Counter(str(value) for _, _, kind, value, _ in pooled if kind == "text")
    groups: dict[str, Counter] = defaultdict(Counter)
    for text, n in raw.items():
        groups[norm(text)][text] += n
    for pos, row, kind, value, _ in cells:
        if kind != "text":
            continue
        group = groups.get(norm(value))
        if not group or len(group) < 2:
            continue
        best, best_n = group.most_common(1)[0]
        if best == value or group[str(value)] >= best_n:
            continue
        add("variante_ecriture", name, i, row, pos, value=value,
            reason=f"variante d'écriture de « {best} » ({best_n} fois)")


def _rows(own, others, order, add) -> None:
    """10. Ligne identique à une autre (colonnes sans nom et cases vides ignorées), même feuille ou autre feuille."""
    groups: dict[str, list] = defaultdict(list)
    for o in [own, *others]:
        rank = order.index(o["sheet"]) if o["sheet"] in order else len(order)
        for pos, row, sig in o["rows"]:
            groups[sig].append((rank, o["sheet"], row, pos if o is own else None))
    _report_groups("ligne_repetee", None, 0, groups, own, add, "ligne identique")
