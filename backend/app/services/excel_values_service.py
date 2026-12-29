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
- ligne répétée : au moins 3 cellules remplies, colonnes sans nom ignorées ;
- ordre de deux colonnes de dates : au moins 20 lignes avec les deux dates (classeur entier, par nom de
  colonne), et au moins 95 % des lignes où la 1re n'est pas après la 2de ;
- ordre de deux colonnes de montants (« payé » pas au-dessus du « facturé ») : mêmes seuils, au moins 20 lignes
  avec les deux nombres saisis (formules exclues) et au moins 95 % où le 1er n'est pas au-dessus du 2d ;
- date éloignée : au moins 10 dates dans la colonne sur la feuille, 90 % à moins de 92 jours (3 mois)
  de la date médiane de la feuille ; les autres sont signalées ;
- vide conditionnel : une colonne vide dans au moins 90 % des lignes où une condition est vraie
  (autre colonne vide, ou égale à un groupe de valeurs : celles où la colonne est vide plus d'une fois sur
  deux ; au moins 5 lignes) et remplie dans au moins 90 % des autres lignes (au moins 5) : ses vides sous la
  condition sont « vides attendus ». Une formule avec un résultat enregistré compte comme remplie ; une formule
  sans résultat est ignorée.
  (Groupe de valeurs et cellules de formule : réglés après une 1re comparaison aux classeurs de test.)
- ligne isolée : une seule cellule remplie, dans un tableau d'au moins 3 colonnes nommées.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, time
from typing import Any

from app.services.date_suggest_service import suggest_date
from app.services.suggestion_service import make_suggestion
from app.services.format_service import DATE_KEYWORDS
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
MIN_ORDER = 20
ORDER_SHARE = 0.95
MIN_FAR = 10
FAR_DAYS = 92
FAR_SHARE = 0.90
MIN_COND = 5
COND_SHARE = 0.90
COND_MAX_VALUES = 12
COND_MAX_WORK = 20_000_000  # lignes × colonnes² : au-delà, vides conditionnels non appris (temps borné)
MIN_ISOLATED_COLUMNS = 3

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


def compact(text: Any) -> str:
    """norm() sans espaces ni ponctuation : « N.Omar » = « N. Omar » = « N-Omar »."""
    return re.sub(r"[^a-z0-9]", "", norm(text))


# 9. Colonnes de montants (nom) : deux montants égaux ne sont pas un doublon. Un mot d'identifiant l'emporte.
AMOUNT_NAME = re.compile(r"montant|solde|prix|total|r[ée]gl[ée]|pay[ée]|encaiss|\bttc\b|\bht\b|\btva\b|co[uû]t|"
                         r"somme|reste|amount|balance|price|cost", re.IGNORECASE)
ID_NAME = re.compile(r"n°|\bno\b|num[ée]ro|\bnum\b|\br[ée]f|r[ée]f[ée]rence|ticket|\bid\b|identifiant|code|matricule",
                     re.IGNORECASE)

# 16. Faute de frappe probable (seuils fixés avant toute mesure).
TYPO_MIN_FILLED = 10  # cellules de texte remplies (toutes feuilles)
TYPO_MAX_DISTINCT = 20  # valeurs distinctes au plus…
TYPO_DISTINCT_SHARE = 0.30  # … et au plus 30 % des cellules remplies (colonne de catégories)
TYPO_RARE_MAX = 2  # valeur rare : 2 fois au plus
TYPO_MIN_LETTERS = 6
TYPO_FREQUENT_MIN = 3  # valeur fréquente : 3 fois au moins…
TYPO_RATIO = 3  # … et 3 fois plus que la valeur rare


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
        formulas: list[int] = []
        raw: dict[int, str] = {}  # textes avec espaces en début ou fin (le résumé les retire)
        for pos, r in enumerate(guess.source_rows):
            value = r.values[i] if i < len(r.values) else None
            formula = i < len(r.formulas) and r.formulas[i]
            if formula:
                formulas.append(pos)
            kind = _kind(value)
            if kind != "empty":
                cells.append((pos, r.number, kind, _plain(value), bool(formula)))
                if isinstance(value, str) and value != value.strip():
                    raw[pos] = value
        # formulas : positions des formules ; raw : texte saisi tel quel quand il a des espaces en trop
        columns[norm(name)] = {"name": name, "index": i, "cells": cells, "formulas": formulas, "raw": raw}
    # (position, ligne Excel, cellules remplies ou formules, colonne de la 1re cellule remplie)
    positions = []
    for pos, r in enumerate(guess.source_rows):
        filled = [k for k, i in enumerate(guess.column_indices)
                  if i < len(r.values) and (not _is_empty(r.values[i]) or (i < len(r.formulas) and r.formulas[i]))]
        positions.append((pos, r.number, len(filled), filled[0] if filled else None))
    rows = []
    for pos, r in enumerate(guess.source_rows):
        items = []
        for k, i in enumerate(guess.column_indices):
            if guess.columns[k] in unnamed or i >= len(r.values) or _is_empty(r.values[i]):
                continue
            items.append(f"{norm(guess.columns[k])}={_plain(r.values[i])!r}")
        if len(items) >= MIN_ROW_CELLS:
            rows.append((pos, r.number, hashlib.sha1("|".join(sorted(items)).encode("utf-8")).hexdigest()))
    return {
        "sheet": scan.name, "columns": columns, "rows": rows, "positions": positions,
        "all_columns": [(guess.columns[k], i) for k, i in enumerate(guess.column_indices)],
        "named": len(guess.columns) - len(unnamed),
    }


# ---------------------------------------------------------------------------- contrôles


def audit_values(own: dict[str, Any], others: list[dict[str, Any]], add, order: list[str] | None = None) -> dict[str, Any]:
    """6 à 15. Renvoie les textes « vides pour pandas » (N/A…) et les vides attendus, {colonne: positions},
    à ne pas compter comme manquants, et ce qui a pu être appris (nombre de règles)."""
    na_text: dict[str, list[int]] = {}
    expected: dict[str, list[int]] = defaultdict(list)
    # Ligne isolée (une seule cellule remplie) : une seule carte, pas de contrôle de format ou de type en plus.
    isolated = {pos for pos, _r, filled, _ in own.get("positions") or [] if filled == 1}
    if own.get("named", 0) >= MIN_ISOLATED_COLUMNS and isolated:
        report = add

        def add(kind, column, i, row, pos, **info):  # noqa: F811
            if pos not in isolated or kind == "ligne_isolee":
                report(kind, column, i, row, pos, **info)

    order = order or [own["sheet"]]  # ordre des feuilles du classeur : l'original est la 1re occurrence
    date_keys: list[str] = []
    number_keys: list[str] = []
    far_columns = 0
    validity_checked = 0  # cellules d'une colonne où un type ou un format dominant a été appris
    for key, col in own["columns"].items():
        name, i, cells = col["name"], col["index"], col["cells"]
        pooled = list(cells) + [c for o in others for c in (o["columns"].get(key) or {}).get("cells", [])]
        for pos, _row, kind, value, formula in cells:
            if kind == "text" and not formula and value in NA_TEXTS:
                na_text.setdefault(name, []).append(pos)
        dominant = _dominant(pooled)
        _types(name, i, cells, pooled, dominant, add)
        ruled = dominant is not None
        if dominant is None:  # colonne de nombres ou de dates : le contrôle de type suffit
            ruled = _formats(name, i, cells, pooled, add)
        if ruled:
            validity_checked += sum(1 for c in cells if not c[4])
        _signs(name, i, cells, pooled, add)
        _unique(name, i, key, cells, pooled, own, others, order, add)
        _variants(name, i, key, own, others, add)
        _typos(name, i, key, own, others, add)
        if dominant == "date":
            date_keys.append(key)
            far_columns += _far_dates(name, i, cells, add)
        elif dominant == "number":
            number_keys.append(key)
    _rows(own, others, order, add)
    pairs = _order(own, others, date_keys, add) + _amount_order(own, others, number_keys, add)
    rules = _conditional(own, others, add, expected)
    _isolated(own, add, expected)
    for d in (own, *others):
        d.pop("_by_pos", None)  # cache de calcul, pas une donnée du résumé
    return {
        "na_text": na_text,
        "expected_empty": {k: sorted(set(v)) for k, v in expected.items()},
        "learned": {"order_pairs": pairs, "conditional_rules": rules, "far_date_columns": far_columns,
                    "validity_checked": validity_checked},
    }


# ---------------------------------------------------------------------------- 12 à 15


_TEXT_DAY = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})(\s|$)")


def _day(value: Any, kind: str = "date") -> str | None:
    """« AAAA-MM-JJ » d'une date (heure ignorée) ; une date saisie en texte (« 26/05/26 », jour d'abord) est lue
    comme une date, comme pour le contrôle de type. None pour une heure seule ou une date impossible."""
    if kind == "text":
        m = _TEXT_DAY.match(str(value).strip())
        if not m:
            return _day(value) if re.match(r"^\d{4}-\d{1,2}-\d{1,2}", str(value).strip()) else None
        d, mth, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y = y + 2000 if y < 100 else y
        try:
            return date(y, mth, d).isoformat()
        except ValueError:
            return None  # 31/02 : date impossible, signalée par le contrôle des dates
    if kind != "date":
        return None
    text = str(value)[:10]
    if not re.match(r"^\d{4}-\d{1,2}-\d{1,2}$", text):
        return None
    try:
        return datetime.fromisoformat(text).date().isoformat()
    except ValueError:
        return None


def _fr(day: str) -> str:
    return f"{day[8:10]}/{day[5:7]}/{day[:4]}"


def _real(d: dict[str, Any]) -> list[tuple[int, int]]:
    """(position, ligne Excel) des lignes d'au moins 2 cellules remplies : une ligne isolée n'apprend rien."""
    return [(pos, row) for pos, row, filled, _ in d.get("positions") or [] if filled >= 2]


def _by_pos(d: dict[str, Any], key: str) -> dict[int, tuple[str, Any]]:
    cache = d.setdefault("_by_pos", {})
    if key not in cache:
        cache[key] = {pos: (kind, value) for pos, _r, kind, value, _f in (d["columns"].get(key) or {}).get("cells", [])}
    return cache[key]


def _order(own, others, date_keys: list[str], add) -> int:
    """12. Ordre appris de deux colonnes de dates (« facture » avant « échéance ») : lignes qui le rompent."""
    learned = 0
    sheets = [own, *others]
    for a in date_keys:
        for b in date_keys:
            if a == b:
                continue
            n = before = strict = 0
            for d in sheets:
                da, db = _by_pos(d, a), _by_pos(d, b)
                for pos in da.keys() & db.keys():
                    x, y = _day(da[pos][1], da[pos][0]), _day(db[pos][1], db[pos][0])
                    if not x or not y:
                        continue
                    n += 1
                    before += x <= y
                    strict += x < y
            if n < MIN_ORDER or before < ORDER_SHARE * n or strict == 0:
                continue
            learned += 1
            ca, cb = own["columns"][a], own["columns"][b]
            da, db = _by_pos(own, a), _by_pos(own, b)
            rows = {pos: row for pos, row, *_ in own.get("positions") or []}
            for pos in sorted(da.keys() & db.keys()):
                x, y = _day(da[pos][1], da[pos][0]), _day(db[pos][1], db[pos][0])
                if x and y and x > y:
                    add("ordre_inhabituel", cb["name"], cb["index"], rows.get(pos, pos), pos, value=_fr(y),
                        pair=[ca["name"], cb["name"]],
                        reason=f"« {ca['name']} » ({_fr(x)}) est après « {cb['name']} » ({_fr(y)}) : l'ordre habituel "
                        f"n'est pas respecté ({round(100 * before / n)} % des {n} lignes ont « {ca['name']} » "
                        "avant ou le même jour)")
    return learned


def _show_amount(value: float) -> str:
    return f"{value:,.2f}".replace(",", "\u202f").replace(".", ",")


def _amount_order(own, others, number_keys: list[str], add) -> int:
    """12 bis. Ordre appris de deux colonnes de montants (« payé » pas au-dessus du « facturé »), mêmes seuils que
    les dates ; nombres saisis seulement (une formule suit sa colonne, contrôlée à part)."""
    learned = 0
    sheets = [own, *others]

    def typed(d, key):
        return {pos: v for pos, _r, kind, v, f in (d["columns"].get(key) or {}).get("cells", []) if kind == "number" and not f}

    for a in number_keys:
        for b in number_keys:
            if a == b:
                continue
            n = below = strict = 0
            for d in sheets:
                xa, xb = typed(d, a), typed(d, b)
                for pos in xa.keys() & xb.keys():
                    n += 1
                    below += xa[pos] <= xb[pos]
                    strict += xa[pos] < xb[pos]
            if n < MIN_ORDER or below < ORDER_SHARE * n or strict == 0:
                continue
            learned += 1
            ca, cb = own["columns"][a], own["columns"][b]
            xa, xb = typed(own, a), typed(own, b)
            rows = {pos: row for pos, row, *_ in own.get("positions") or []}
            for pos in sorted(xa.keys() & xb.keys()):
                if xa[pos] > xb[pos]:
                    add("montant_superieur", ca["name"], ca["index"], rows.get(pos, pos), pos, value=_show(xa[pos]),
                        pair=[ca["name"], cb["name"]],
                        reason=f"« {ca['name']} » ({_show_amount(xa[pos])}) est au-dessus de « {cb['name']} » "
                        f"({_show_amount(xb[pos])}) : l'ordre habituel n'est pas respecté ({round(100 * below / n)} % "
                        f"des {n} lignes ont « {ca['name']} » inférieur ou égal)")
    return learned


def _far_dates(name, i, cells, add) -> int:
    """13. Date à plus de 3 mois de la date médiane de la feuille, quand presque toutes en sont proches."""
    dated = [(pos, row, datetime.fromisoformat(day)) for pos, row, kind, value, _ in cells
             if (day := _day(value, kind))]
    if len(dated) < MIN_FAR:
        return 0
    ordered = sorted(d for _, _, d in dated)
    median = ordered[len(ordered) // 2]
    far = [(pos, row, d) for pos, row, d in dated if abs((d - median).days) > FAR_DAYS]
    if len(dated) - len(far) < FAR_SHARE * len(dated):
        return 0  # dates étalées : pas de période habituelle sur cette feuille
    today = datetime.now()
    for pos, row, d in far:
        if d > today or d.year < 1900:
            continue  # date future ou trop ancienne : déjà signalée par le contrôle des dates
        add("date_eloignee", name, i, row, pos, value=d.strftime("%d/%m/%Y"),
            reason=f"loin des autres dates de la colonne sur cette feuille "
            f"({round(100 * (len(dated) - len(far)) / len(dated))} % sont à moins de 3 mois du {median.strftime('%d/%m/%Y')})")
    return 1


def _conditions(sheets, target: str, cond: str) -> tuple | None:
    """Meilleure condition sur `cond` pour que `target` soit vide : (« vide » | ensemble de valeurs, chiffres)."""
    stats: dict[Any, list[int]] = defaultdict(lambda: [0, 0])  # valeur → [lignes, lignes où target est vide]
    for d in sheets:
        if target not in d["columns"] or cond not in d["columns"]:
            continue
        t, c = _by_pos(d, target), _by_pos(d, cond)
        # Formule sans résultat enregistré : ignorée ; avec un résultat, la case compte comme remplie.
        skip = set(d["columns"][target]["formulas"]) - set(t)
        for pos, _row in _real(d):
            if pos in skip:
                continue
            kind_value = c.get(pos)
            value = None if kind_value is None else norm(kind_value[1]) if kind_value[0] == "text" else "\x00autre"
            s = stats[value]
            s[0] += 1
            s[1] += pos not in t
    if not stats:
        return None
    texts = [v for v in stats if v is not None and v != "\x00autre"]
    options: list[tuple[Any, set]] = [("vide", {None})]
    if 2 <= len(texts) <= COND_MAX_VALUES and not stats.get("\x00autre"):
        # Valeurs où la colonne est vide le plus souvent ; la règle (90 %) s'applique ensuite au groupe entier.
        values = {v for v in texts if stats[v][1] > 0.5 * stats[v][0]}
        if values:
            options.append((frozenset(values), set(values)))
    best = None
    for label, members in options:
        hold = sum(stats[v][0] for v in members if v in stats)
        hold_empty = sum(stats[v][1] for v in members if v in stats)
        rest = sum(s[0] for v, s in stats.items() if v not in members)
        rest_filled = sum(s[0] - s[1] for v, s in stats.items() if v not in members)
        if hold < MIN_COND or hold_empty < COND_SHARE * hold or rest < MIN_COND or rest_filled < COND_SHARE * rest:
            continue
        if best is None or hold_empty > best[2]:
            best = (label, hold, hold_empty, rest, rest_filled)
    return best


def _conditional(own, others, add, expected: dict[str, list[int]]) -> int:
    """14. Vides conditionnels appris sur le classeur : « vide attendu » ou « à vérifier »."""
    sheets = [own, *others]
    rows = sum(len(_real(d)) for d in sheets)
    if rows * len(own["columns"]) ** 2 > COND_MAX_WORK:
        return 0  # très grand tableau : apprentissage non fait (temps de calcul borné)
    rules: dict[str, tuple[str, tuple]] = {}
    for target, col in own["columns"].items():
        best = None
        for cond in own["columns"]:
            if cond == target:
                continue
            found = _conditions(sheets, target, cond)
            if found and (best is None or found[2] > best[1][2]):
                best = (cond, found)
        if best:
            rules[target] = best
    for target, (cond, (label, hold, hold_empty, rest, rest_filled)) in rules.items():
        tc, cc = own["columns"][target], own["columns"][cond]
        t, c = _by_pos(own, target), _by_pos(own, cond)
        mirror = label == "vide" and rules.get(cond, ("", ("",)))[0] == target and rules[cond][1][0] == "vide"
        if label == "vide":
            when = f"« {cc['name']} » est vide"
            other = f"« {cc['name']} » est remplie"
        else:
            shown = ", ".join(f"« {v} »" for v in sorted(label)[:4])
            when = f"« {cc['name']} » vaut {shown}"
            other = f"« {cc['name']} » a une autre valeur"
        skip = set(tc["formulas"]) - set(t)  # formule sans résultat enregistré : ni « vide attendu » ni « à vérifier »
        for pos, row in _real(own):
            if pos in skip:
                continue
            kv = c.get(pos)
            value = None if kv is None else norm(kv[1]) if kv[0] == "text" else "\x00autre"
            holds = value is None if label == "vide" else value in label
            empty = pos not in t
            if holds and empty:
                expected[tc["name"]].append(pos)
            elif holds and not empty and not mirror:
                add("rempli_inattendu", tc["name"], tc["index"], row, pos, value=_show(t[pos][1]),
                    reason=f"remplie alors qu'elle est d'habitude vide quand {when} "
                    f"({round(100 * hold_empty / hold)} % de {hold} lignes)")
            elif not holds and empty:
                add("vide_inattendu", tc["name"], tc["index"], row, pos,
                    reason=f"vide alors qu'elle est d'habitude remplie quand {other} "
                    f"({round(100 * rest_filled / rest)} % de {rest} lignes)")
    return len(rules)


def _isolated(own, add, expected: dict[str, list[int]]) -> None:
    """15. Ligne avec une seule cellule remplie (comme un « S » égaré) : ses autres cases ne sont pas manquantes."""
    if own.get("named", 0) < MIN_ISOLATED_COLUMNS:
        return
    columns = own.get("all_columns") or []
    for pos, row, filled, first in own.get("positions") or []:
        if filled != 1 or first is None:
            continue
        name, i = columns[first]
        add("ligne_isolee", name, i, row, pos,
            reason="une seule cellule remplie sur la ligne : saisie égarée ou ligne incomplète")
        for other, _ in columns:
            if other != name:
                expected[other].append(pos)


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
            # Date saisie en texte (jj/mm/aa) : acceptée comme date si elle existe. Une date impossible
            # (31/04) est une erreur certaine, sauf si le contrôle des dates lit déjà la colonne (nom « date »).
            if _day(value, "text") is None and not any(k in name.lower() for k in DATE_KEYWORDS):
                add("date_impossible", name, i, row, pos, value=value, reason="cette date n'existe pas (jour ou mois impossible)")
            continue
        if dominant == "number" and _NUMBER_TEXT.match(value):
            number = _number_text_value(value)
            add("nombre_en_texte", name, i, row, pos, value=value, reason="nombre saisi en texte, il ne se calcule pas",
                **({"suggestion": make_suggestion(number, "même nombre, sans séparateurs de milliers ni unité",
                                                  "nombre_texte")} if number else {}))
        else:
            what = "d'un nombre" if dominant == "number" else "d'une date"
            # Date mal écrite (« 12 mars 2025 », « 45728 ») : date proposée si une seule lecture est possible.
            hint = suggest_date(value) if dominant == "date" else None
            add("texte_type", name, i, row, pos, value=value,
                reason=f"texte à la place {what} (la colonne contient {round(100 * kinds[dominant] / total)} % "
                + ("de nombres)" if dominant == "number" else "de dates)"),
                **({"suggestion": make_suggestion(hint.iso, hint.note, "lecture_date")} if hint else {}))


def _number_text_value(text: str) -> str | None:
    """« 1.250.000 », « 1 250 000 FDJ », « 1 245,50 » → nombre quand une seule lecture est possible : séparateur de
    milliers espace (un groupe suffit) ou point (deux groupes au moins : « 1.250 » peut valoir 1,25 ou 1250, rien).
    Décimales après une virgule."""
    raw = re.sub(r"\s*(€|eur|fdj|\$)\s*$", "", text.strip(), flags=re.IGNORECASE)
    sign = "-" if raw.startswith("-") else ""
    raw = raw.lstrip("+-")
    m = re.fullmatch(r"(\d{1,3})((?:[ \u00a0\u202f.]\d{3})+)(,\d+)?", raw)
    if m:
        sep = {c for c in m.group(2) if not c.isdigit()}
        if len(sep) != 1 or (sep == {"."} and len(m.group(2)) < 8):
            return None  # séparateurs mélangés, ou « 1.250 » (un seul groupe après un point)
        return sign + m.group(1) + re.sub(r"\D", "", m.group(2)) + (("." + m.group(3)[1:]) if m.group(3) else "")
    if re.fullmatch(r"[1-9]\d*|0", raw):  # « 0042 » : zéros en tête, peut-être un code : rien
        return sign + raw
    m = re.fullmatch(r"([1-9]\d*|0),(\d+)", raw)
    if m and len(m.group(2)) != 3:  # « 12,5 » ; « 12,500 » peut valoir 12500 : rien
        return f"{sign}{m.group(1)}.{m.group(2)}"
    return None


def _formats(name, i, cells, pooled, add) -> bool:
    """7. Format dominant (adresse IPv4, CVE, code) : les valeurs d'une autre forme sont signalées.
    Vrai si un format dominant a été trouvé (la colonne est contrôlée)."""
    texts = [str(value) for _, _, kind, value, _ in pooled if kind == "text" and value not in EXCEL_ERRORS]
    if len(texts) < MIN_FORMAT:
        return False
    ipv4 = sum(1 for t in texts if _IPV4.match(t))
    if ipv4 > FORMAT_SHARE * len(texts):
        for pos, row, kind, value, _ in cells:
            if kind != "text":
                continue
            if not _IPV4.match(str(value)):
                add("format_minoritaire", name, i, row, pos, value=value, reason="pas une adresse IPv4, comme le reste de la colonne")
            elif any(int(p) > 255 for p in str(value).split(".")):
                add("format_minoritaire", name, i, row, pos, value=value, reason="adresse IPv4 impossible (nombre supérieur à 255)")
        return True
    cve = sum(1 for t in texts if _CVE.match(t))
    if cve > FORMAT_SHARE * len(texts):
        for pos, row, kind, value, _ in cells:
            if kind == "text" and not _CVE.match(str(value)):
                add("format_minoritaire", name, i, row, pos, value=value, reason="pas au format CVE-AAAA-NNNN du reste de la colonne")
        return True
    shapes = Counter(shape(t) for t in texts)
    dominant, count = shapes.most_common(1)[0]
    if count > FORMAT_SHARE * len(texts) and "9" in dominant:
        for pos, row, kind, value, _ in cells:
            if kind == "text" and shape(str(value)) != dominant:
                add("format_minoritaire", name, i, row, pos, value=value,
                    reason=f"forme différente du reste de la colonne ({round(100 * count / len(texts))} % ont la même forme)")
        return True
    return False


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
    numbers = sum(1 for c in pooled if c[2] == "number")
    if numbers and numbers * 2 >= len(pooled) and AMOUNT_NAME.search(str(name)) and not ID_NAME.search(str(name)):
        return  # colonne de montants (Montant TTC, Réglé, Solde…) : deux montants égaux ne sont pas un doublon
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


def _texts(d: dict[str, Any], key: str) -> list[tuple[int, int, str]]:
    """(position, ligne Excel, texte tel que saisi, espaces de début et de fin compris)."""
    col = d["columns"].get(key) or {}
    raw = col.get("raw") or {}
    return [(pos, row, raw.get(pos, str(value))) for pos, row, kind, value, _ in col.get("cells", []) if kind == "text"]


def _variants(name, i, key, own, others, add) -> None:
    """11. Variante d'écriture d'une valeur plus fréquente (espaces, casse, accents, ponctuation : « N.Omar » et
    « N. Omar »), sur le texte tel que saisi."""
    raw = Counter(text for d in (own, *others) for _, _, text in _texts(d, key))
    groups: dict[str, Counter] = defaultdict(Counter)
    for text, n in raw.items():
        if compact(text):
            groups[compact(text)][text] += n
    for pos, row, value in _texts(own, key):
        group = groups.get(compact(value))
        if not group or len(group) < 2:
            continue
        best, best_n = group.most_common(1)[0]
        if best == value or group[value] >= best_n:
            continue
        spaces = " ; espaces en trop" if value.strip() != value or "  " in value else ""
        if norm(value) != norm(best):
            spaces += " ; espaces ou ponctuation à l'intérieur"
        add("variante_ecriture", name, i, row, pos, value=value,
            reason=f"variante d'écriture de « {best} » ({best_n} fois{spaces})",
            suggestion=make_suggestion(best, f"même valeur, écrite « {best} » {best_n} fois contre {group[value]} fois "
                                             f"ainsi (espaces, casse, accents ou ponctuation)", "forme_majoritaire"))


def _one_edit(a: str, b: str) -> bool:
    """Vrai si a et b diffèrent d'une seule opération : lettre ajoutée, retirée, remplacée, ou deux lettres
    voisines échangées."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [k for k in range(len(a)) if a[k] != b[k]]
        if len(diff) == 1:
            return True
        return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    k = 0
    while k < len(short) and short[k] == long_[k]:
        k += 1
    return short[k:] == long_[k + 1:]


def _typos(name, i, key, own, others, add) -> None:
    """16. Faute de frappe probable, dans une colonne de catégories (peu de valeurs distinctes) : valeur rare
    (2 fois au plus, 6 lettres ou plus) à une lettre près d'une valeur fréquente (3 fois au moins et 3 fois plus).
    Toujours « à vérifier » : deux noms réels peuvent ne différer que d'une lettre (Dupont / Dupond)."""
    cells = [(d is own, pos, row, text) for d in (own, *others) for pos, row, text in _texts(d, key)]
    keys = [norm(t) for *_, t in cells]
    counts = Counter(k for k in keys if k)
    filled = sum(counts.values())
    if filled < TYPO_MIN_FILLED or len(counts) > TYPO_MAX_DISTINCT or len(counts) > TYPO_DISTINCT_SHARE * filled:
        return
    shown: dict[str, Counter] = defaultdict(Counter)
    for k, (*_, t) in zip(keys, cells):
        shown[k][t.strip()] += 1
    frequent = [k for k, n in counts.items() if n >= TYPO_FREQUENT_MIN and not any(ch.isdigit() for ch in k)]
    for (mine, pos, row, text), k in zip(cells, keys):
        n = counts.get(k, 0)
        if not mine or not k or n > TYPO_RARE_MAX or any(ch.isdigit() for ch in k):
            continue
        if sum(ch.isalpha() for ch in k) < TYPO_MIN_LETTERS:
            continue
        near = [f for f in frequent if counts[f] >= TYPO_RATIO * n and compact(f) != compact(k)
                and _one_edit(compact(k), compact(f))]
        if len(near) != 1:
            continue  # aucune valeur proche, ou deux (ambigu)
        best = near[0]
        add("faute_probable", name, i, row, pos, value=text,
            reason=f"ressemble à « {shown[best].most_common(1)[0][0]} » ({counts[best]} fois) à une lettre près")


def _rows(own, others, order, add) -> None:
    """10. Ligne identique à une autre (colonnes sans nom et cases vides ignorées), même feuille ou autre feuille."""
    groups: dict[str, list] = defaultdict(list)
    for o in [own, *others]:
        rank = order.index(o["sheet"]) if o["sheet"] in order else len(order)
        for pos, row, sig in o["rows"]:
            groups[sig].append((rank, o["sheet"], row, pos if o is own else None))
    _report_groups("ligne_repetee", None, 0, groups, own, add, "ligne identique")
