"""Date proposée pour une date mal écrite (« 12 mars 2025 », « 12//03/2025 », « 45728 »…).

Une proposition n'est faite que si la date se lit sans deviner ; elle reste toujours « à vérifier » :
l'agent humain l'accepte ou la remplace. Rien n'est proposé pour une date impossible (31/02), avant 1900,
ou dans le futur (sauf colonne d'échéance) : toute valeur serait inventée.

Valeur proposée au format AAAA-MM-JJ (celui qu'attend la correction d'une date).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Iterable

MIN_YEAR = 1900
# Numéro de jour Excel (jours depuis le 30/12/1899) : 20000 = 1954, 80000 = 2119.
SERIAL_MIN, SERIAL_MAX = 20_000, 80_000
EXCEL_EPOCH = date(1899, 12, 30)

MONTHS = {
    "janvier": 1, "janv": 1, "jan": 1, "january": 1,
    "fevrier": 2, "fevr": 2, "fev": 2, "february": 2, "feb": 2,
    "mars": 3, "mar": 3, "march": 3,
    "avril": 4, "avr": 4, "april": 4, "apr": 4,
    "mai": 5, "may": 5,
    "juin": 6, "june": 6, "jun": 6,
    "juillet": 7, "juil": 7, "july": 7, "jul": 7,
    "aout": 8, "august": 8, "aug": 8,
    "septembre": 9, "sept": 9, "sep": 9, "september": 9,
    "octobre": 10, "oct": 10, "october": 10,
    "novembre": 11, "nov": 11, "november": 11,
    "decembre": 12, "dec": 12, "december": 12,
}
_TIME = re.compile(r"[\sT]+\d{1,2}[:h]\d{2}(:\d{2})?(\.\d+)?\s*$", re.IGNORECASE)
_SLASHED = re.compile(r"^\s*(\d{1,2})\s*[/.\-]+\s*(\d{1,2})\s*[/.\-]+\s*\d{2,4}")


@dataclass
class DateSuggestion:
    iso: str
    reasons: list[str] = field(default_factory=list)

    @property
    def display(self) -> str:
        return f"{self.iso[8:10]}/{self.iso[5:7]}/{self.iso[:4]}"

    @property
    def note(self) -> str:
        return " ; ".join(self.reasons)


def _plain(text: str) -> str:
    raw = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return raw.strip().lower()


def column_order(values: Iterable[Any]) -> str:
    """Convention d'une colonne pour « 03/04/2025 » : « jour » d'abord sauf si les dates sans doute
    (premier nombre > 12 ou second > 12) sont en majorité mois d'abord."""
    day_first = month_first = 0
    for v in values:
        m = _SLASHED.match(str(v))
        if not m:
            continue
        a, b = int(m.group(1)), int(m.group(2))
        if a > 12 >= b:
            day_first += 1
        elif b > 12 >= a:
            month_first += 1
    return "mois" if month_first > day_first else "jour"


def _year(text: str, reasons: list[str]) -> int | None:
    if len(text) == 4:
        return int(text)
    if len(text) == 2:
        y = 2000 + int(text)
        if y > date.today().year:
            y -= 100
        reasons.append(f"année sur 2 chiffres lue {y}")
        return y
    return None


def _make(y: int | None, m: int, d: int) -> date | None:
    if y is None:
        return None
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _read(text: str, order: str, reasons: list[str]) -> date | None:
    # Numéro de jour Excel (date copiée comme nombre).
    if re.fullmatch(r"\d{5}(\.0+)?", text):
        n = int(float(text))
        if SERIAL_MIN <= n <= SERIAL_MAX:
            reasons.append(f"numéro de jour Excel {n} converti")
            return EXCEL_EPOCH + timedelta(days=n)
        return None
    # 8 chiffres collés : AAAAMMJJ, sinon JJMMAAAA.
    if re.fullmatch(r"\d{8}", text):
        got = _make(int(text[:4]), int(text[4:6]), int(text[6:]))
        if got and got.year >= MIN_YEAR:
            reasons.append("chiffres collés lus AAAAMMJJ")
            return got
        got = _make(int(text[4:]), int(text[2:4]), int(text[:2]))
        if got:
            reasons.append("chiffres collés lus JJMMAAAA")
        return got

    tokens = [t for t in re.split(r"[\s/.\-,]+", text) if t]
    if len(tokens) != 3:
        return None
    named = [i for i, t in enumerate(tokens) if t in MONTHS]
    if len(named) == 1:
        i = named[0]
        nums = [t for j, t in enumerate(tokens) if j != i]
        if not all(t.isdigit() for t in nums):
            return None
        reasons.append("mois écrit en lettres")
        m = MONTHS[tokens[i]]
        if len(nums[0]) == 4:  # 2025 mars 12
            return _make(int(nums[0]), m, int(nums[1]))
        if i == 0:  # mars 12 2025
            return _make(_year(nums[1], reasons), m, int(nums[0]))
        return _make(_year(nums[1], reasons), m, int(nums[0]))  # 12 mars 2025
    if named or not all(t.isdigit() for t in tokens):
        return None
    a, b, c = tokens
    if len(a) == 4:  # AAAA MM JJ
        return _make(int(a), int(b), int(c))
    if len(a) > 2 or len(b) > 2:
        return None
    x, y = int(a), int(b)
    year = _year(c, reasons)
    if x <= 12 and y <= 12 and x != y:
        if order == "mois":
            reasons.append("jour et mois inversables : lu mois d'abord, comme le reste de la colonne")
            return _make(year, x, y)
        reasons.append("jour et mois inversables : lu jour d'abord, comme le reste de la colonne")
        return _make(year, y, x)
    if x > 12 >= y:
        return _make(year, y, x)
    if y > 12 >= x:
        reasons.append("lu mois d'abord (le second nombre ne peut pas être un mois)")
        return _make(year, x, y)
    return _make(year, y, x)


def suggest_date(value: Any, order: str = "jour", allow_future: bool = False) -> DateSuggestion | None:
    """Date proposée pour une valeur illisible, ou None si on ne peut pas la lire sans deviner."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(int(value)) if float(value).is_integer() else str(value)
    original = str(value).strip()
    if not original:
        return None
    reasons: list[str] = []
    text = _plain(original)
    stripped = _TIME.sub("", text)
    if stripped != text:
        reasons.append("heure retirée")
        text = stripped
    text = re.sub(r"\b1er\b", "1", text)
    # Lettre O (ou o) au milieu de chiffres : faute de frappe pour 0.
    fixed = re.sub(r"(?<=\d)o|o(?=\d)", "0", text)
    if fixed != text:
        reasons.append("lettre O lue comme le chiffre 0")
        text = fixed
    got = _read(text, order, reasons)
    if got is None or got.year < MIN_YEAR or (not allow_future and got > date.today()):
        return None
    iso = got.isoformat()
    if not reasons:
        reasons.append("séparateurs ou écriture inhabituels")
    return DateSuggestion(iso=iso, reasons=reasons)
