"""Suggestion de date pour une date mal écrite, seulement quand une seule lecture est possible (données synthétiques)."""

from __future__ import annotations

import io
from datetime import date, datetime

import openpyxl
import pandas as pd
import pytest

from app.services.date_suggest_service import suggest_date
from app.services.format_service import FormatService

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.mark.parametrize(
    ("raw", "iso", "why"),
    [
        ("12 mars 2025", "2025-03-12", "mois écrit en lettres"),
        ("1er février 2024", "2024-02-01", "mois écrit en lettres"),
        ("Mar 5, 2024", "2024-03-05", "mois écrit en lettres"),
        ("25//03/2025", "2025-03-25", "séparateurs"),
        ("25 / 03 / 2025", "2025-03-25", "séparateurs"),
        ("2025.03.12", "2025-03-12", "séparateurs"),
        ("25/03/2O25", "2025-03-25", "lettre O"),
        ("45728", "2025-03-12", "numéro de jour Excel"),
        ("20250312", "2025-03-12", "AAAAMMJJ"),
        ("25032025", "2025-03-25", "JJMMAAAA"),
        ("25/03/2025 10h30", "2025-03-25", "heure retirée"),
        ("03/25/2025", "2025-03-25", "mois d'abord"),
    ],
)
def test_readable_dates_get_a_suggestion(raw, iso, why):
    got = suggest_date(raw)
    assert got is not None and got.iso == iso
    assert why in got.note


@pytest.mark.parametrize(
    "raw",
    ["31/02/2025", "2025-13-05", "12/03/1850", "bientôt", "45", "12 mars", "1/2/3/4", "",
     # deux lectures possibles : jour et mois inversables, année sur 2 chiffres, chiffres collés ambigus
     "03//04/2025", "12/03/2O25", "12-03-25", "25 mars 25", "12032025"],
)
def test_no_suggestion_when_it_would_be_a_guess(raw):
    assert suggest_date(raw) is None


def test_future_date_only_suggested_in_a_due_column():
    nxt = date.today().year + 1
    assert suggest_date(f"12 mars {nxt}") is None
    assert suggest_date(f"12 mars {nxt}", allow_future=True).iso == f"{nxt}-03-12"


def test_csv_date_card_carries_the_suggestion():
    df = pd.DataFrame({"date_collecte": ["2025-03-01", "2025-03-02", "12 mars 2025", "31/02/2025", "2025-03-04"]})
    cards = [a for a in FormatService().detect_all(df) if a.category == "invalid_date" and a.row_index is not None]
    by_row = {a.row_index: a for a in cards}
    assert set(by_row) == {2, 3}
    named = by_row[2]
    suggestion = named.extra["suggestion"]
    assert suggestion == {"value": "2025-03-12", "basis": "mois écrit en lettres", "confidence": "certaine",
                          "applicable": True, "kind": "lecture_date"}
    assert "Suggestion à vérifier : 12/03/2025" in named.explanation
    assert named.current_value == "12 mars 2025"  # la valeur lue n'est pas changée
    assert "suggestion" not in by_row[3].extra  # 31/02 : pas de date inventée


def _book() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "factures"
    ws.append(["N° facture", "Émission", "Montant"])
    for n in range(1, 9):
        ws.append([f"FAC-{n:03d}", datetime(2025, 3, n), 100 * n])
    ws.append(["FAC-009", "9 mars 2025", 900])
    ws.append(["FAC-010", "pas encore", 1000])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_excel_text_in_a_date_column_gets_a_suggestion(client):
    res = client.post("/api/v1/analyses", files={"file": ("factures.xlsx", io.BytesIO(_book()), XLSX)})
    assert res.status_code == 201, res.text
    aid = res.json()["analysis"]["id"]
    items = client.get(f"/api/v1/analyses/{aid}/anomalies").json()
    typed = {a["current_value"]: a for a in items if a["category"] == "type_mismatch" and a["column_name"] == "Émission"}
    assert set(typed) == {"9 mars 2025", "pas encore"}
    proposed = typed["9 mars 2025"]
    assert proposed["extra"]["suggestion"]["value"] == "2025-03-09" and proposed["severity"] == "to_verify"
    assert "Suggestion à vérifier : « 2025-03-09 »" in proposed["explanation"]
    assert "suggestion" not in typed["pas encore"]["extra"]
