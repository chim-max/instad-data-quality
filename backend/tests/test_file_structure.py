"""Lecture de la structure d'un classeur : feuille, ligne d'en-tête, lignes écartées.

Données 100 % fictives (fournisseurs et numéros de facture inventés).
"""

from __future__ import annotations

import hashlib
import io

import openpyxl
import pandas as pd
import pytest

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
HEADERS = [
    "Nom du fournisseur",
    "Date de facture",
    "Date d'échéance",
    "Numéro de facture",
    "Montant facturé",
    "Montant payé",
    "Écart impayé",
    "Date de paiement",
]
DATA = [
    ("FOURNISSEUR ALPHA", "2026-01-05", "2026-02-05", "FAC-0001", 1200.5, 1200.5, "2026-02-01"),
    ("FOURNISSEUR BETA", "2026-01-07", "2026-02-07", "FAC-0002", 830.0, 500.0, None),
    ("FOURNISSEUR GAMMA", "2026-01-09", "2026-02-09", "FAC-0003", 410.25, 410.25, "2026-02-03"),
    ("FOURNISSEUR ALPHA", "2026-01-12", "2026-02-12", "FAC-0004", 96.0, 96.0, "2026-02-10"),
    ("FOURNISSEUR DELTA", "2026-01-15", "2026-02-15", "FAC-0005", 2210.0, 0.0, None),
    # Vraie ligne de données dont les montants valent 0 : ne doit JAMAIS être écartée.
    ("FOURNISSEUR EPSILON", "2026-01-20", "2026-02-20", "FAC-0006", 0, 0, None),
]
HEADER_ROW = 6  # comme le classeur réel : titre en ligne 2, en-têtes en ligne 6


def supplier_workbook() -> bytes:
    """Récapitulatif en première feuille, puis une feuille par mois (titre, en-têtes en ligne 6,
    lignes de formules vides, ligne TOTAL)."""
    wb = openpyxl.Workbook()
    recap = wb.active
    recap.title = "recap"
    recap["A3"] = "RÉCAPITULATIF DES FACTURES IMPAYÉES"
    recap["A4"], recap["B4"] = "MOIS", "MONTANT"
    for i, month in enumerate(["JANVIER", "FÉVRIER"], start=5):
        recap[f"A{i}"] = month
        recap[f"B{i}"] = f"=SUM(jan!G7:G12)*{i}"

    for name, rows in (("jan", DATA), ("fev", DATA[:3])):
        ws = wb.create_sheet(name)
        ws["A2"] = f"SUIVI FOURNISSEURS {name.upper()} 2026"
        for col, header in enumerate(HEADERS, start=1):
            ws.cell(row=HEADER_ROW, column=col, value=header)
        r = HEADER_ROW
        for r, (supplier, inv_date, due, number, billed, paid, pay_date) in enumerate(rows, start=HEADER_ROW + 1):
            for col, value in enumerate((supplier, inv_date, due, number, billed, paid), start=1):
                ws.cell(row=r, column=col, value=value)
            ws.cell(row=r, column=7, value=f"=+E{r}-F{r}")
            ws.cell(row=r, column=8, value=pay_date)
        # Lignes « formules seules » : toutes les cellules sans formule sont vides.
        for extra in range(r + 1, r + 4):
            ws.cell(row=extra, column=7, value=f"=+E{extra}-F{extra}")
        total = r + 5  # une ligne vide avant le total
        ws.cell(row=total, column=1, value="TOTAL")
        ws.cell(row=total, column=5, value=f"=SUM(E{HEADER_ROW + 1}:E{total - 1})")
        ws.cell(row=total + 2, column=1, value="Visa du responsable")  # après le TOTAL : écarté
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _post(client, name: str, data: bytes, mime: str, **form):
    return client.post(
        "/api/v1/analyses",
        files={"file": (name, io.BytesIO(data), mime)},
        data={k: str(v) for k, v in form.items()} or None,
    )


def test_inspect_lists_sheets_and_stores_nothing(client, tmp_data_dirs):
    data = supplier_workbook()
    res = client.post("/api/v1/analyses/inspect", files={"file": ("suivi.xlsx", io.BytesIO(data), XLSX)})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["format"] == "xlsx"
    sheets = {s["name"]: s for s in body["sheets"]}
    assert list(sheets) == ["recap", "jan", "fev"]
    assert sheets["jan"]["header_row"] == HEADER_ROW
    assert sheets["jan"]["columns"] == HEADERS
    assert sheets["jan"]["data_rows"] == len(DATA)
    assert sheets["jan"]["recommended"] is True  # le plus grand tableau, pas le récapitulatif
    assert sheets["recap"]["recommended"] is False
    assert sheets["jan"]["preview"][1]["row"] == 2  # numéros de ligne du fichier
    # Lecture seule : aucun fichier enregistré.
    assert list(tmp_data_dirs.originals_dir.iterdir()) == []
    assert list(tmp_data_dirs.working_dir.iterdir()) == []


def test_chosen_sheet_header_and_ignored_rows(client, tmp_data_dirs):
    data = supplier_workbook()
    res = _post(client, "suivi.xlsx", data, XLSX, sheet_name="jan")
    assert res.status_code == 201, res.text
    analysis = res.json()["analysis"]
    assert analysis["columns"] == HEADERS
    assert not any(c.startswith("Unnamed") for c in analysis["columns"])
    assert analysis["row_count"] == len(DATA)  # ligne aux montants à 0 conservée
    s = analysis["structure"]
    assert s["sheet_name"] == "jan" and s["sheet_mode"] == "choisie"
    assert s["header_row"] == HEADER_ROW and s["header_mode"] == "détectée"
    assert s["title_rows"] == 1
    assert s["formula_rows"] == 3
    assert s["blank_rows"] == 1
    assert s["total_rows"] == 2  # ligne TOTAL + « Visa du responsable »
    assert s["rewritten"] is True
    # Le titre n'est pas devenu une donnée « manquante ».
    assert all("SUIVI" not in str(v) for row in analysis["preview"] for v in row.values())

    # Original intact : mêmes octets que l'envoi, empreinte vérifiée.
    originals = list(tmp_data_dirs.originals_dir.iterdir())
    assert len(originals) == 1 and originals[0].read_bytes() == data
    assert analysis["sha256"] == hashlib.sha256(data).hexdigest()
    integrity = client.get(f"/api/v1/analyses/{analysis['id']}/integrity").json()
    assert integrity["original_preserved"] is True


def test_multi_sheet_without_choice_uses_recommended_sheet(client):
    res = _post(client, "suivi.xlsx", supplier_workbook(), XLSX)
    assert res.status_code == 201, res.text
    s = res.json()["analysis"]["structure"]
    assert s["sheet_name"] == "jan" and s["sheet_mode"] == "auto"
    assert [x["name"] for x in s["sheets"]] == ["recap", "jan", "fev"]


def test_header_row_override_and_errors(client):
    data = supplier_workbook()
    ok = _post(client, "suivi.xlsx", data, XLSX, sheet_name="fev", header_row=HEADER_ROW)
    assert ok.status_code == 201, ok.text
    s = ok.json()["analysis"]["structure"]
    assert s["header_mode"] == "choisie" and s["header_row"] == HEADER_ROW
    assert ok.json()["analysis"]["row_count"] == 3

    blank = _post(client, "suivi.xlsx", data, XLSX, sheet_name="jan", header_row=4)
    assert blank.status_code == 422
    assert blank.json()["detail"]["code"] == "bad_header_row"
    unknown = _post(client, "suivi.xlsx", data, XLSX, sheet_name="mars")
    assert unknown.status_code == 422
    assert unknown.json()["detail"]["code"] == "unknown_sheet"


def test_formula_only_rule():
    """Une ligne n'est « formules seules » que si TOUTES ses cellules sans formule sont vides."""
    from app.services.structure_service import _Row

    assert _Row(1, [None, None, 0], [False, False, True]).is_formula_only()
    assert _Row(1, ["", None, 12.5], [False, False, True]).is_formula_only()
    assert not _Row(1, [0, None, 0], [False, False, True]).is_formula_only()  # 0 saisi = donnée
    assert not _Row(1, ["X", None, None], [False, False, True]).is_formula_only()
    assert not _Row(1, [None, None, None], [False, False, False]).is_formula_only()  # vide, pas formule


def test_simple_single_sheet_workbook_is_not_rewritten(client, tmp_data_dirs):
    frame = pd.DataFrame({"identifiant": ["A1", "A2", "A3"], "valeur": [1, 2, 3]})
    out = io.BytesIO()
    frame.to_excel(out, index=False)
    data = out.getvalue()
    res = _post(client, "simple.xlsx", data, XLSX)
    assert res.status_code == 201, res.text
    s = res.json()["analysis"]["structure"]
    assert s["sheet_mode"] == "unique" and s["header_row"] == 1 and s["rewritten"] is False
    working = list(tmp_data_dirs.working_dir.iterdir())
    assert len(working) == 1 and working[0].read_bytes() == data  # copie de travail intacte


def test_csv_header_row_only_when_asked(client):
    text = "Export du 01/01/2026\n\nidentifiant,region,valeur\nA1,Nord,10\nA2,Sud,20\n"
    default = _post(client, "export.csv", text.encode(), "text/csv")
    assert default.status_code == 201, default.text
    s = default.json()["analysis"]["structure"]
    assert s["header_mode"] == "défaut" and s["header_row"] == 1 and s["rewritten"] is False

    chosen = _post(client, "export.csv", text.encode(), "text/csv", header_row=3)
    assert chosen.status_code == 201, chosen.text
    analysis = chosen.json()["analysis"]
    assert analysis["columns"] == ["identifiant", "region", "valeur"]
    assert analysis["row_count"] == 2
    assert analysis["structure"]["header_mode"] == "choisie"


@pytest.mark.parametrize("bad", ["0", "-2"])
def test_header_row_must_be_positive(client, bad):
    res = _post(client, "export.csv", b"a,b\n1,2\n", "text/csv", header_row=bad)
    assert res.status_code == 422


def test_inspect_flags_doubtful_sheet_structure(client):
    """Même contrôle que la section C, par feuille : beaucoup de colonnes sans nom → à vérifier."""
    wb = openpyxl.Workbook()
    clean = wb.active
    clean.title = "propre"
    clean.append(HEADERS[:6])
    for supplier, inv_date, due, number, billed, paid, _ in DATA:
        clean.append([supplier, inv_date, due, number, billed, paid])
    holes = wb.create_sheet("trous")
    holes.append(["Nom du fournisseur", "Montant facturé", None, None, None, None])
    for supplier, inv_date, due, number, billed, paid, _ in DATA:
        holes.append([supplier, billed, inv_date, due, number, paid])
    out = io.BytesIO()
    wb.save(out)

    res = client.post("/api/v1/analyses/inspect", files={"file": ("suivi.xlsx", io.BytesIO(out.getvalue()), XLSX)})
    assert res.status_code == 200, res.text
    sheets = {s["name"]: s for s in res.json()["sheets"]}
    assert sheets["propre"]["structure_check"] == {"doubtful": False, "reasons": []}
    assert sheets["trous"]["structure_check"]["doubtful"] is True
    assert any("sans nom" in r for r in sheets["trous"]["structure_check"]["reasons"])

    # CSV : réponse inchangée (pas de contrôle par feuille).
    csv = client.post(
        "/api/v1/analyses/inspect", files={"file": ("a.csv", io.BytesIO(b"id,v\n1,2\n"), "text/csv")}
    ).json()
    assert csv["sheets"][0].get("structure_check") is None
