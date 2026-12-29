"""Valeur proposée pour une cellule vide (données synthétiques, construites ici)."""

from __future__ import annotations

import io

import numpy as np
import pandas as pd

from app.services.anomaly_service import AnomalyService
from app.services.missing_suggest_service import add_missing_suggestions


def _cards(df: pd.DataFrame) -> dict[tuple[int, str], object]:
    found = AnomalyService().detect_missing(df)
    add_missing_suggestions(df, found)
    return {(a.row_index, a.column_name): a for a in found if a.row_index is not None}


def _invoices(n: int = 14) -> pd.DataFrame:
    ht = [100.0 + 10 * i for i in range(n)]
    tva = [round(h * 0.1, 2) for h in ht]
    return pd.DataFrame({
        "N° facture": [f"FAC-{i:03d}" for i in range(1, n + 1)],
        "Montant HT": ht,
        "TVA": tva,
        "Montant TTC": [h + t for h, t in zip(ht, tva)],
        "Devise": ["FDJ"] * n,
        "Commentaire": [f"note {i}" for i in range(n)],
    })


def test_sum_learned_from_the_other_rows():
    df = _invoices()
    df.loc[5, "Montant TTC"] = np.nan
    card = _cards(df)[(5, "Montant TTC")]
    assert card.extra["suggested"] == "165"
    assert "« Montant HT » + « TVA »" in card.extra["suggestion_note"] and card.extra["suggestion_to_verify"]
    assert "Valeur proposée : « 165 »" in card.explanation and "à vérifier" in card.explanation


def test_operand_solved_by_difference():
    df = _invoices()
    df.loc[3, "Montant HT"] = np.nan
    card = _cards(df)[(3, "Montant HT")]
    assert card.extra["suggested"] == "130"
    assert "« Montant TTC » − « TVA »" in card.extra["suggestion_note"]


def test_no_calculation_when_an_input_is_also_empty():
    df = _invoices()
    df.loc[4, ["Montant HT", "Montant TTC"]] = np.nan
    cards = _cards(df)
    assert "suggested" not in (cards[(4, "Montant TTC")].extra or {})


def test_relation_false_too_often_is_not_learned():
    df = _invoices()
    df.loc[[0, 1, 2], "Montant TTC"] = [999.0, 888.0, 777.0]  # 3 sur 13 : moins de 95 %
    df.loc[6, "Montant TTC"] = np.nan
    assert "suggested" not in (_cards(df)[(6, "Montant TTC")].extra or {})


def test_numbering_gap_and_constant_column():
    df = _invoices()
    df.loc[7, "N° facture"] = None
    df.loc[2, "Devise"] = None
    cards = _cards(df)
    gap = cards[(7, "N° facture")]
    assert gap.extra["suggested"] == "FAC-008" and "entre FAC-007 et FAC-009" in gap.extra["suggestion_note"]
    assert cards[(2, "Devise")].extra["suggested"] == "FDJ"


def test_decimals_follow_the_column():
    df = _invoices()
    df["TVA"] = df["TVA"] + 0.25
    df["Montant TTC"] = df["Montant HT"] + df["TVA"]
    df.loc[5, "Montant TTC"] = np.nan
    assert _cards(df)[(5, "Montant TTC")].extra["suggested"] == "165.25"


def test_free_text_gets_no_suggestion():
    df = _invoices()
    df.loc[1, "Commentaire"] = None
    assert "suggested" not in (_cards(df)[(1, "Commentaire")].extra or {})


def test_delay_from_two_dates():
    start = pd.date_range("2025-01-01", periods=12, freq="D")
    days = [i % 5 + 1 for i in range(12)]
    df = pd.DataFrame({
        "Date ouverture": start,
        "Date clôture": start + pd.to_timedelta(days, unit="D"),
        "Délai (jours)": [float(d) for d in days],
    })
    df.loc[9, "Délai (jours)"] = np.nan
    card = _cards(df)[(9, "Délai (jours)")]
    assert card.extra["suggested"] == str(days[9])
    assert "en jours" in card.extra["suggestion_note"]


def test_suggestion_reaches_the_api(client):
    df = _invoices()
    df.loc[5, "Montant TTC"] = np.nan
    data = df.to_csv(index=False).encode("utf-8")
    res = client.post("/api/v1/analyses", files={"file": ("factures.csv", io.BytesIO(data), "text/csv")})
    assert res.status_code == 201, res.text
    aid = res.json()["analysis"]["id"]
    items = client.get(f"/api/v1/analyses/{aid}/anomalies").json()
    (card,) = [a for a in items if a["category"] == "missing" and a["row_index"] == 5]
    assert card["extra"]["suggested"] == "165"
