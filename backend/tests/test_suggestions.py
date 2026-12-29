"""« Suggestion à vérifier » : une seule réponse certaine pour la même cellule, jamais appliquée seule.

Données synthétiques construites ici. Les valeurs enregistrées des formules (que openpyxl n'écrit pas) sont
ajoutées au fichier par `_with_cached`, comme Excel le fait à l'enregistrement.
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from datetime import datetime

import openpyxl
import pandas as pd
import pytest

from app.services.excel_values_service import _number_text_value
from app.services.format_service import FormatService
from app.services.suggestion_service import make_suggestion

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FIRST, LAST = 2, 15  # lignes Excel des données (14 lignes)


def _with_cached(data: bytes, cached: dict[str, float]) -> bytes:
    """Ajoute la valeur enregistrée de chaque formule (« E2 » → 100.0) dans la feuille, sans rien d'autre."""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            body = src.read(item.filename)
            if item.filename.startswith("xl/worksheets/sheet"):
                text = body.decode("utf-8")
                for ref, value in cached.items():
                    text = re.sub(rf'(<c r="{ref}"[^>]*>\s*<f>[^<]*</f>)\s*(<v\s*/>|<v></v>)?',
                                  rf"\1<v>{value}</v>", text)
                body = text.encode("utf-8")
            dst.writestr(item, body)
    return out.getvalue()


def _sheet(typed_value: float | None = 5.0, mismatch: bool = True, total_gap: bool = False) -> bytes:
    """Factures fictives : Ecart = Montant − Payé en formule ; une formule inversée, un nombre saisi, une ligne TOTAL."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "factures"
    for col, name in enumerate(["Fournisseur", "Facture", "Montant", "Payé", "Ecart"], start=1):
        ws.cell(row=1, column=col, value=name)
    cached: dict[str, float] = {}
    for r in range(FIRST, LAST + 1):
        ws.cell(row=r, column=1, value="FOURNISSEUR DELTA" if r % 2 else "FOURNISSEUR KAPPA")
        ws.cell(row=r, column=2, value=f"FAC-{r:04d}")
        ws.cell(row=r, column=3, value=100.0 + 10 * r)
        ws.cell(row=r, column=4, value=float(r))
        ws.cell(row=r, column=5, value=f"=C{r}-D{r}")
        cached[f"E{r}"] = (100.0 + 10 * r) - r
    if mismatch:
        ws["E6"] = "=D6-C6"
        cached["E6"] = 6 - 160.0
    if typed_value is not None:
        ws["E9"] = typed_value  # saisi à la main : la vraie valeur serait 190 − 9 = 181
        cached.pop("E9")
    total = LAST + 2
    ws.cell(row=total, column=1, value="TOTAL")
    ws.cell(row=total, column=3, value=f"=SUM(C{FIRST}:C{LAST - 2})")  # oublie les 2 dernières lignes
    ws.cell(row=total, column=4, value=123.0)  # total saisi à la main
    if total_gap:
        ws.insert_rows(8)  # ligne vide au milieu : plage incertaine
    out = io.BytesIO()
    wb.save(out)
    return _with_cached(out.getvalue(), {} if total_gap else cached)


def _upload(client, data: bytes, name: str = "factures.xlsx") -> list[dict]:
    res = client.post("/api/v1/analyses", files={"file": (name, io.BytesIO(data), XLSX)})
    assert res.status_code == 201, res.text
    aid = res.json()["analysis"]["id"]
    return client.get(f"/api/v1/analyses/{aid}/anomalies").json()


def _by_kind(items: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for a in items:
        out.setdefault((a.get("extra") or {}).get("kind") or a["category"], []).append(a)
    return out


def _suggestions(items: list[dict]) -> list[dict]:
    return [a["extra"]["suggestion"] for a in items if "suggestion" in (a.get("extra") or {})]


# ---------------------------------------------------------------------------- une suggestion par type


def test_hand_typed_value_gets_the_calculated_value_without_evaluating_any_formula(client):
    kinds = _by_kind(_upload(client, _sheet()))
    (typed,) = kinds["nombre_saisi"]
    s = typed["extra"]["suggestion"]
    assert s["kind"] == "valeur_calculee" and s["value"] == "181" and s["applicable"] is True
    assert "« Montant » − « Payé »" in s["basis"] and "12 autres lignes" in s["basis"]
    assert "=C9-D9" in s["basis"]  # formule à remettre, en texte
    assert "Suggestion à vérifier : « 181 »" in typed["explanation"]


def test_hand_typed_value_already_right_gets_the_formula_to_restore(client):
    (typed,) = _by_kind(_upload(client, _sheet(typed_value=181.0)))["nombre_saisi"]
    s = typed["extra"]["suggestion"]
    assert s == make_suggestion("=C9-D9", s["basis"], "formule_attendue", applicable=False)
    assert "valeur est juste" in s["basis"]


def test_different_formula_gets_the_expected_formula_to_copy_by_hand(client):
    (mismatch,) = _by_kind(_upload(client, _sheet()))["formule_differente"]
    s = mismatch["extra"]["suggestion"]
    assert s["value"] == "=C6-D6" and s["kind"] == "formule_attendue" and s["applicable"] is False


def test_total_row_gets_the_full_range_and_the_formula_for_a_typed_total(client):
    kinds = _by_kind(_upload(client, _sheet()))
    (partial,) = kinds["somme_incomplete"]
    assert partial["extra"]["suggestion"]["value"] == f"=SUM(C{FIRST}:C{LAST})"
    assert partial["extra"]["suggestion"]["applicable"] is False  # ligne TOTAL hors du tableau
    (typed_total,) = kinds["total_saisi"]
    s = typed_total["extra"]["suggestion"]
    assert s["value"] == f"=SUM(D{FIRST}:D{LAST})" and s["applicable"] is False
    assert f"somme des {LAST - FIRST + 1} lignes de données : {sum(range(FIRST, LAST + 1))}" in s["basis"]


def test_total_range_with_a_gap_gets_no_suggestion(client):
    kinds = _by_kind(_upload(client, _sheet(total_gap=True)))
    assert kinds.get("somme_incomplete") and "suggestion" not in kinds["somme_incomplete"][0]["extra"]


def _values_book() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "jan"
    for col, name in enumerate(["Fournisseur", "Facture", "Montant", "Date"], start=1):
        ws.cell(row=1, column=col, value=name)
    for r in range(2, 16):
        ws.cell(row=r, column=1, value="FOURNISSEUR SIGMA" if r % 2 else "FOURNISSEUR OMEGA")
        ws.cell(row=r, column=2, value=f"FAC-{r:04d}")
        ws.cell(row=r, column=3, value=1000.0 + r)
        ws.cell(row=r, column=4, value=datetime(2026, 1, r))
    ws["A5"] = "Fournisseur  Sigma "  # variante : casse et espaces en trop
    ws["C6"] = "1.250.000"  # nombre saisi en texte, une seule lecture
    ws["C7"] = "1.250"  # deux lectures (1,25 ou 1250) : rien
    ws["D8"] = "9 janvier 2026"  # date en texte, une seule lecture
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_variant_number_text_and_date_text(client):
    items = _upload(client, _values_book(), "jan.xlsx")
    kinds = _by_kind(items)
    (variant,) = kinds["variante_ecriture"]
    assert variant["extra"]["suggestion"]["value"] == "FOURNISSEUR SIGMA"
    assert variant["extra"]["suggestion"]["kind"] == "forme_majoritaire"
    numbers = {a["current_value"]: a for a in kinds["nombre_en_texte"] + kinds.get("texte_type", [])
               if a["column_name"] == "Montant"}
    assert numbers["1.250.000"]["extra"]["suggestion"]["value"] == "1250000"
    assert "suggestion" not in numbers["1.250"]["extra"]
    (date_text,) = [a for a in kinds["texte_type"] if a["column_name"] == "Date"]
    assert date_text["extra"]["suggestion"]["value"] == "2026-01-09"
    assert date_text["extra"]["suggestion"]["kind"] == "lecture_date"


def test_html_tags_get_the_cleaned_text():
    df = pd.DataFrame({"commentaire": ["ok", "<b>Urgent</b> &amp; suivi", "rien"]})
    (card,) = [a for a in FormatService().detect_all(df) if a.category == "html_tags" and a.row_index is not None]
    assert card.extra["suggestion"]["value"] == "Urgent & suivi" and card.extra["suggestion"]["kind"] == "texte_nettoye"


@pytest.mark.parametrize(
    ("text", "value"),
    [("1.250.000", "1250000"), ("1 245,50", "1245.50"), ("1 250 000 FDJ", "1250000"), ("12,5", "12.5"),
     ("1.250", None), ("12,500", None), ("0042", None), ("1.250 000", None)],
)
def test_number_typed_as_text_only_when_one_reading(text, value):
    assert _number_text_value(text) == value


# ---------------------------------------------------------------------------- aucune suggestion quand ce serait deviner


def _no_guess_book() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "incidents"
    headers = ["N° incident", "Ouvert le", "Clôturé le", "Adresse IP", "CVE", "Score CVSS", "Statut", "Montant"]
    for col, name in enumerate(headers, start=1):
        ws.cell(row=1, column=col, value=name)
    for r in range(2, 26):
        ws.cell(row=r, column=1, value=f"INC-{r:04d}")
        ws.cell(row=r, column=2, value=datetime(2026, 3, r % 20 + 1))
        ws.cell(row=r, column=3, value=datetime(2026, 3, r % 20 + 5))
        ws.cell(row=r, column=4, value=f"10.0.0.{r}")
        ws.cell(row=r, column=5, value=f"CVE-2026-{1000 + r}")
        ws.cell(row=r, column=6, value=5.0 + (r % 4))
        ws.cell(row=r, column=7, value="Résolu" if r % 3 else "Nouveau")
        ws.cell(row=r, column=8, value=100.0 + r)
    ws["H3"] = None  # case vide
    ws["D4"] = "10.0.300.1"  # adresse IP impossible
    ws["F5"] = -2.0  # CVSS négatif
    ws["B6"] = "31/02/2026"  # date impossible
    ws["C7"] = datetime(2026, 2, 1)  # clôture avant ouverture
    ws["E8"] = "CVE-26-12"  # format CVE
    ws["A10"] = "INC-0009"  # identifiant répété
    for col in range(1, 9):  # ligne 12 = copie de la ligne 11
        ws.cell(row=12, column=col, value=ws.cell(row=11, column=col).value)
    for r in range(13, 25):
        ws.cell(row=r, column=7, value="Résolu")
    ws["G25"] = "Résolue"  # faute probable à une lettre près
    ws["B14"] = datetime(2024, 1, 2)  # date loin des autres
    ws["B15"] = "03//04/2026"  # jour et mois inversables
    ws["C16"] = "25-03-26"  # année sur 2 chiffres (après l'ouverture : pas une seconde rupture d'ordre)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_no_suggestion_where_it_would_be_a_guess(client):
    items = _upload(client, _no_guess_book(), "incidents.xlsx")
    kinds = set(_by_kind(items))
    # Le test n'est pas vide : les constats plantés sont bien là.
    assert {
        "missing", "invalid_domain", "signe_inattendu", "date_impossible", "invalid_date", "ordre_inhabituel",
        "format_minoritaire", "valeur_en_double", "duplicate", "faute_probable", "date_eloignee", "texte_type",
    } <= kinds, kinds
    assert _suggestions(items) == [], [(a["category"], a["current_value"]) for a in items
                                       if "suggestion" in (a.get("extra") or {})]


# ---------------------------------------------------------------------------- règles


def test_every_suggestion_is_certain_and_nothing_is_applied(client, tmp_data_dirs):
    data = _sheet()
    res = client.post("/api/v1/analyses", files={"file": ("factures.xlsx", io.BytesIO(data), XLSX)})
    aid = res.json()["analysis"]["id"]
    items = client.get(f"/api/v1/analyses/{aid}/anomalies").json()
    found = _suggestions(items) + _suggestions(_upload(client, _values_book(), "jan.xlsx"))
    assert len(found) >= 6
    assert all(s["confidence"] == "certaine" for s in found)
    # Rien n'est appliqué : aucune décision ni correction après l'import.
    assert client.get(f"/api/v1/analyses/{aid}/decisions").json() == []
    assert client.get(f"/api/v1/analyses/{aid}/corrections/log").json() == []
    # L'original est intact.
    sha = client.get(f"/api/v1/analyses/{aid}").json()["sha256"]
    originals = [p for p in tmp_data_dirs.originals_dir.iterdir() if p.read_bytes() == data]
    assert len(originals) == 1 and hashlib.sha256(originals[0].read_bytes()).hexdigest() == sha


def test_make_suggestion_refuses_an_unknown_kind_or_an_empty_value():
    with pytest.raises(ValueError):
        make_suggestion("x", "", "devinette")
    with pytest.raises(ValueError):
        make_suggestion("  ", "", "forme_majoritaire")
