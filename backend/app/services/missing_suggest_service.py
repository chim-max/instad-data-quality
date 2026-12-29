"""Valeur proposée pour une cellule vide, seulement quand les données elles-mêmes donnent la réponse.

Jamais de moyenne ni de valeur la plus fréquente « au hasard » : ce serait inventer une donnée.
Trois cas, dans cet ordre (seuils fixés avant toute mesure) :

1. Calcul appris sur les autres lignes : « TTC = HT + TVA », « Reste = Montant − Payé », « Total = Qté × Prix »,
   « Délai = Date fin − Date début » (en jours). La relation doit être vraie sur au moins 95 % d'au moins
   10 lignes complètes ; si deux relations donnent des valeurs différentes, rien n'est proposé.
2. Suite de numéros : la cellule vide est entre FAC-011 et FAC-013 → FAC-012 (s'il n'existe pas déjà).
3. Colonne constante : au moins 10 valeurs, toutes identiques.

La valeur proposée est pré-remplie dans la cellule ; elle reste « à vérifier » (l'agent humain l'accepte,
la remplace ou rejette). Le score n'est pas modifié.
"""

from __future__ import annotations

import re
from itertools import combinations
from typing import Callable

import numpy as np
import pandas as pd

from app.services.anomaly_service import DetectedAnomaly
from app.services.excel_values_service import ID_NAME

MIN_SUPPORT = 10  # lignes complètes au moins pour apprendre un calcul
RELATION_SHARE = 0.95  # part des lignes où le calcul est vrai
NONTRIVIAL_SHARE = 0.5  # « + 0 » ou « × 1 » sur plus de la moitié des lignes : relation sans intérêt
MAX_NUMERIC = 30  # colonnes numériques considérées (temps borné)
MIN_SEQUENCE = 10
MIN_CONSTANT = 10
_SEQ = re.compile(r"^(\D*?)(\d+)$")


def _numeric(df: pd.DataFrame) -> pd.DataFrame:
    out = {}
    for col in df.columns:
        s = df[col]
        if pd.api.types.is_bool_dtype(s) or pd.api.types.is_datetime64_any_dtype(s):
            continue
        num = pd.to_numeric(s, errors="coerce")
        filled = s.notna().sum()
        if filled and num.notna().sum() >= max(MIN_SUPPORT, 0.9 * filled):
            out[str(col)] = num.astype(float)
    cols = list(out)[:MAX_NUMERIC]
    return pd.DataFrame({c: out[c] for c in cols}, index=df.index)


def _dates(df: pd.DataFrame) -> pd.DataFrame:
    from app.services.format_service import FormatService

    out = {}
    for col in FormatService.date_columns(df):
        s = df[col]
        if pd.api.types.is_datetime64_any_dtype(s):
            parsed = s
        else:
            parsed = pd.to_datetime(s.astype("string"), errors="coerce", dayfirst=True, format="mixed")
        if isinstance(parsed.dtype, pd.DatetimeTZDtype):
            parsed = parsed.dt.tz_localize(None)
        if parsed.notna().sum() >= MIN_SUPPORT:
            out[str(col)] = parsed.dt.normalize()
    return pd.DataFrame(out, index=df.index)


def _decimals(series: pd.Series) -> int:
    best = 0
    for v in series.dropna().head(500):
        text = f"{float(v):.6f}".rstrip("0")
        best = max(best, len(text.split(".")[1]) if "." in text else 0)
    return min(best, 4)


def _show_number(value: float, decimals: int) -> str:
    if decimals == 0:
        return str(int(round(value)))
    return f"{value:.{decimals}f}"


class _Relation:
    def __init__(self, target: str, label: str, inputs: tuple[str, ...], compute: Callable[[pd.DataFrame], pd.Series],
                 support: int, total: int):
        self.target, self.label, self.inputs, self.compute = target, label, inputs, compute
        self.support, self.total = support, total


def _learn(target: str, num: pd.DataFrame, dates: pd.DataFrame) -> list[_Relation]:
    c = num[target]
    found: list[_Relation] = []

    def check(label, inputs, pred: pd.Series, nontrivial: pd.Series, compute):
        mask = c.notna() & pred.notna()
        n = int(mask.sum())
        if n < MIN_SUPPORT or nontrivial[mask].mean() < NONTRIVIAL_SHARE:
            return
        tol = np.maximum(0.011, 1e-4 * c[mask].abs())
        ok = int(((pred[mask] - c[mask]).abs() <= tol).sum())
        if ok >= RELATION_SHARE * n:
            found.append(_Relation(target, label, inputs, compute, ok, n))

    others = [x for x in num.columns if x != target]
    for a, b in combinations(others, 2):
        A, B = num[a], num[b]
        check(f"« {a} » + « {b} »", (a, b), A + B, (A != 0) & (B != 0), lambda d, a=a, b=b: d[a] + d[b])
        check(f"« {a} » × « {b} »", (a, b), A * B, (A != 1) & (B != 1) & (A != 0) & (B != 0),
              lambda d, a=a, b=b: d[a] * d[b])
        check(f"« {a} » − « {b} »", (a, b), A - B, B != 0, lambda d, a=a, b=b: d[a] - d[b])
        check(f"« {b} » − « {a} »", (b, a), B - A, A != 0, lambda d, a=a, b=b: d[b] - d[a])
    for d1, d2 in combinations(dates.columns, 2):
        for start, end in ((d1, d2), (d2, d1)):
            days = (dates[end] - dates[start]).dt.days.astype(float)
            check(f"« {end} » − « {start} » (en jours)", (start, end), days, days != 0,
                  lambda d, s=start, e=end: (d[e] - d[s]).dt.days.astype(float))
    return found


def _by_calculation(row: int, target: str, relations: list[_Relation], num: pd.DataFrame,
                    dates: pd.DataFrame) -> tuple[str, str] | None:
    both = pd.concat([num, dates], axis=1)
    values: list[tuple[float, _Relation]] = []
    for rel in relations:
        if any(pd.isna(both.at[row, x]) for x in rel.inputs):
            continue
        value = rel.compute(both.loc[[row]]).iloc[0]
        if pd.notna(value):
            values.append((float(value), rel))
    if not values:
        return None
    if max(v for v, _ in values) - min(v for v, _ in values) > 0.011:
        return None  # deux calculs ne donnent pas la même valeur : on ne choisit pas
    value, rel = max(values, key=lambda t: t[1].support)
    shown = _show_number(value, _decimals(num[target]))
    return shown, f"calculé : « {target} » = {rel.label}, vrai sur {rel.support} ligne(s) sur {rel.total}"


def _by_sequence(row: int, series: pd.Series) -> tuple[str, str] | None:
    filled = series.dropna()
    if len(filled) < MIN_SEQUENCE:
        return None
    texts = filled.map(lambda v: str(int(v)) if isinstance(v, float) and float(v).is_integer() else str(v).strip())
    parts = texts.map(lambda t: _SEQ.match(t))
    if parts.isna().any() or texts.duplicated().any():
        return None
    prefixes = {m.group(1) for m in parts}
    if len(prefixes) != 1 or texts.str.contains(r"\s").any():
        return None  # texte libre (« note 1 », « note 2 ») : pas une suite de numéros
    if prefixes == {""} and not ID_NAME.search(str(series.name)):
        return None  # nombres seuls : suite de numéros seulement dans une colonne d'identifiants
    pos = series.index.get_loc(row)
    if not isinstance(pos, int) or pos == 0 or pos == len(series) - 1:
        return None
    before, after = series.index[pos - 1], series.index[pos + 1]
    if before not in texts.index or after not in texts.index:
        return None
    m1, m2 = parts[before], parts[after]
    n1, n2 = int(m1.group(2)), int(m2.group(2))
    if n2 - n1 != 2:
        return None
    width = len(m1.group(2)) if m1.group(2).startswith("0") else 0
    value = f"{m1.group(1)}{str(n1 + 1).zfill(width)}"
    if value in set(texts):
        return None
    return value, f"numéro manquant dans la suite : entre {texts[before]} et {texts[after]}"


def _by_constant(series: pd.Series) -> tuple[str, str] | None:
    filled = series.dropna()
    if len(filled) < MIN_CONSTANT:
        return None
    texts = filled.astype(str).str.strip()
    if texts.nunique() != 1:
        return None
    value = texts.iloc[0]
    if isinstance(filled.iloc[0], float) and float(filled.iloc[0]).is_integer():
        value = str(int(filled.iloc[0]))
    return value, f"toutes les autres lignes remplies ({len(filled)}) valent « {value} »"


def add_missing_suggestions(df: pd.DataFrame, anomalies: list[DetectedAnomaly]) -> int:
    """Ajoute une valeur proposée aux cartes « valeur manquante » d'une cellule. Renvoie le nombre de propositions."""
    cards = [a for a in anomalies
             if a.category == "missing" and a.row_index is not None and a.column_name in {str(c) for c in df.columns}]
    if not cards:
        return 0
    data = df.copy()
    data.columns = [str(c) for c in data.columns]
    num = _numeric(data)
    dates = _dates(data)
    learned: dict[str, list[_Relation]] = {}
    count = 0
    for card in cards:
        row, col = int(card.row_index), str(card.column_name)
        if row not in data.index:
            continue
        hit: tuple[str, str] | None = None
        if col in num.columns:
            if col not in learned:
                learned[col] = _learn(col, num, dates)
            hit = _by_calculation(row, col, learned[col], num, dates)
        hit = hit or _by_sequence(row, data[col]) or _by_constant(data[col])
        if not hit:
            continue
        value, note = hit
        card.extra = {**(card.extra or {}), "suggested": value, "suggestion_note": note, "suggestion_to_verify": True}
        card.explanation = f"{card.explanation} Valeur proposée : « {value} » ({note}) — à vérifier."
        count += 1
    return count

