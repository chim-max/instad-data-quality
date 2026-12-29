"""Calcul appris sur les lignes d'une feuille : « Reste = Montant − Payé », « TTC = HT + TVA », « Total = Qté × Prix »,
« Délai = Date fin − Date début » (en jours).

Sert à la suggestion d'une valeur saisie à la main dans une colonne de formules : la relation doit être vraie sur
TOUTES les autres lignes complètes (au moins 10), avec les valeurs enregistrées par Excel. Aucune formule n'est
évaluée ni exécutée : on compare seulement des nombres déjà présents.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Callable

import numpy as np
import pandas as pd

MIN_SUPPORT = 10  # lignes complètes au moins
NONTRIVIAL_MIN = 3  # lignes où la relation est vraie avec une valeur non nulle (pas « A = B + 0 »)
MAX_NUMERIC = 30  # colonnes numériques considérées (temps borné)


def _tol(values: pd.Series):
    return np.maximum(0.011, 1e-4 * values.abs())


def numeric_frame(df: pd.DataFrame) -> pd.DataFrame:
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


def date_frame(df: pd.DataFrame) -> pd.DataFrame:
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


@dataclass
class Relation:
    target: str
    label: str
    inputs: tuple[str, ...]
    compute: Callable[[pd.DataFrame], pd.Series]
    support: int


def learn(target: str, num: pd.DataFrame, dates: pd.DataFrame, exclude: set[int]) -> list[Relation]:
    """Relations vraies sur 100 % des lignes complètes (hors lignes `exclude`), au moins MIN_SUPPORT lignes."""
    keep = ~num.index.isin(list(exclude))
    c = num[target]
    found: list[Relation] = []

    def check(label, inputs, pred: pd.Series, nonzero: pd.Series, compute):
        mask = keep & c.notna() & pred.notna()
        n = int(mask.sum())
        if n < MIN_SUPPORT:
            return
        ok = (pred[mask] - c[mask]).abs() <= _tol(c[mask])
        if not ok.all() or int((ok & nonzero[mask]).sum()) < NONTRIVIAL_MIN:
            return
        found.append(Relation(target, label, inputs, compute, n))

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


def decimals(series: pd.Series) -> int:
    best = 0
    for v in series.dropna().head(500):
        text = f"{float(v):.6f}".rstrip("0")
        best = max(best, len(text.split(".")[1]) if "." in text else 0)
    return min(best, 4)


def show_number(value: float, places: int) -> str:
    return str(int(round(value))) if places == 0 else f"{value:.{places}f}"


def value_at(row: int, target: str, relations: list[Relation], num: pd.DataFrame,
             dates: pd.DataFrame) -> tuple[str, Relation] | None:
    """Valeur donnée par les relations à la ligne `row` ; None si aucune ne s'applique ou si deux diffèrent."""
    both = pd.concat([num, dates], axis=1)
    values: list[tuple[float, Relation]] = []
    for rel in relations:
        if any(pd.isna(both.at[row, x]) for x in rel.inputs):
            continue
        value = rel.compute(both.loc[[row]]).iloc[0]
        if pd.notna(value):
            values.append((float(value), rel))
    if not values or max(v for v, _ in values) - min(v for v, _ in values) > 0.011:
        return None
    value, rel = max(values, key=lambda t: t[1].support)
    return show_number(value, decimals(num[target].drop(index=row, errors="ignore"))), rel
