"""Contrôles Excel sans profil : formules, ligne TOTAL, récapitulatif, erreurs Excel, formules sans résultat.

Classeurs 100 % fictifs construits dans les tests (fournisseurs et factures inventés).
openpyxl n'enregistre aucun résultat de formule : toutes les formules sont « sans résultat enregistré ».
"""

from __future__ import annotations

import hashlib
import io

import openpyxl
import pytest

from app.services import excel_audit_service as audit
from app.services.structure_service import iter_scans

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
HEADERS = ["Fournisseur", "Facture", "Montant", "Payé", "Ecart"]
FIRST, LAST = 4, 13  # lignes Excel des données


def supplier_sheet(ws, mismatch_row: int | None = 8, typed_row: int | None = 10, total=True, error_row=None):
    ws["A1"] = "SUIVI FOURNISSEURS (FICTIF)"
    for col, name in enumerate(HEADERS, start=1):
        ws.cell(row=3, column=col, value=name)
    for r in range(FIRST, LAST + 1):
        ws.cell(row=r, column=1, value=f"FOURNISSEUR {r:02d}")
        ws.cell(row=r, column=2, value=f"FAC-{r:04d}")
        ws.cell(row=r, column=3, value=100.0 + r)
        ws.cell(row=r, column=4, value=float(r))
        ws.cell(row=r, column=5, value=f"=+C{r}-D{r}")
    if mismatch_row:
        ws.cell(row=mismatch_row, column=5, value=f"=+D{mismatch_row}-C{mismatch_row}")
    if typed_row:
        ws.cell(row=typed_row, column=5, value=5.0)
    if error_row:
        ws.cell(row=error_row, column=4, value="#DIV/0!")
    if total:
        ws.cell(row=LAST + 2, column=1, value="TOTAL")
        ws.cell(row=LAST + 2, column=3, value=f"=SUM(C{FIRST}:C{LAST - 2})")  # oublie les 2 dernières lignes
        ws.cell(row=LAST + 2, column=4, value=123.0)  # total saisi à la main


def book(**kwargs) -> bytes:
    wb = openpyxl.Workbook()
    supplier_sheet(wb.active, **kwargs)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _upload(client, data: bytes, name: str = "suivi.xlsx"):
    res = client.post("/api/v1/analyses", files={"file": (name, io.BytesIO(data), XLSX)})
    assert res.status_code == 201, res.text
    return res.json()["analysis"]


def _anomalies(client, aid: str) -> list[dict]:
    return client.get(f"/api/v1/analyses/{aid}/anomalies").json()


# ---------------------------------------------------------------------------- forme relative


def test_relative_form_compares_formulas_like_excel_copy():
    g7 = audit.relative_form("=E7-F7", 7, 6)
    assert audit.relative_form("=+E8-F8", 8, 6) == g7
    assert audit.relative_form("= e9 - f9", 9, 6) == g7
    assert audit.relative_form("=F8-E8", 8, 6) != g7
    # Référence absolue : la même cellule partout.
    assert audit.relative_form("=E7*$B$2", 7, 6) == audit.relative_form("=E8*$B$2", 8, 6)
    assert audit.relative_form("=E7*$B$2", 7, 6) != audit.relative_form("=E8*$B$3", 8, 6)
    # Chaînes laissées telles quelles ; nom de feuille qui ressemble à une cellule non réécrit.
    assert audit.relative_form('=IF(A7="A7","x",A7)', 7, 2) == audit.relative_form('=IF(A8="A7","x",A8)', 8, 2)
    assert audit.relative_form("=Q1!B5", 5, 2) == audit.relative_form("=Q1!B6", 6, 2)
    assert audit.formula_at(g7, 12, 6) == "=E12-F12"


def test_sheets_referenced_reads_text_only():
    assert audit.sheets_referenced("='Agence Nord'!B5+MARS!C2", own="recap") == {"Agence Nord", "MARS"}
    assert audit.sheets_referenced('="jan!B5"') == set()  # dans une chaîne : pas une référence


# ---------------------------------------------------------------------------- analyse d'un fichier


def test_formula_total_and_uncached_findings(client, tmp_data_dirs):
    data = book()
    analysis = _upload(client, data)
    aid = analysis["id"]
    items = _anomalies(client, aid)
    by_cat: dict[str, list[dict]] = {}
    for a in items:
        by_cat.setdefault(a["category"], []).append(a)

    # 1. Formule inversée (ligne Excel 8 = 5e ligne du tableau) et nombre saisi (ligne Excel 10).
    (mismatch,) = by_cat["formula_mismatch"]
    assert mismatch["row_index"] == 8 - FIRST and mismatch["column_name"] == "Ecart"
    assert mismatch["severity"] == "to_verify"
    assert mismatch["extra"]["expected"] == "=C8-D8"
    (typed,) = by_cat["formula_typed"]
    assert typed["row_index"] == 10 - FIRST and typed["extra"]["excel_row"] == 10

    # 2. Ligne TOTAL (hors du tableau) : somme incomplète en C, total saisi en D.
    totals = {a["extra"]["kind"]: a for a in by_cat["total_check"]}
    assert set(totals) == {"somme_incomplete", "total_saisi"}
    assert all(a["row_index"] is None and a["extra"]["outside_table"] for a in totals.values())
    assert totals["somme_incomplete"]["extra"]["excel_row"] == LAST + 2
    assert totals["somme_incomplete"]["extra"]["excel_column"] == "C"
    assert totals["somme_incomplete"]["extra"]["missing_rows"] == [LAST - 1, LAST]
    assert "123" in totals["total_saisi"]["explanation"]

    # 5. Formules sans résultat enregistré : avertissement, jamais des valeurs manquantes.
    detail = client.get(f"/api/v1/analyses/{aid}").json()
    assert detail["structure"]["uncached_formulas"] == (LAST - FIRST + 1) - 1  # toutes sauf la saisie
    assert not [a for a in items if a["category"] == "missing" and a["column_name"] == "Ecart"]
    assert detail["score"]["completeness"] == 30.0

    # Score : les constats « à vérifier » baissent la Cohérence, dans ses 20 points.
    score = detail["score"]
    rows = LAST - FIRST + 1
    expected = 20 - 20 * (2 + 2) / rows  # 2 lignes du tableau + 2 constats sur la ligne TOTAL
    assert score["coherence"] == pytest.approx(expected, abs=0.01)
    assert "ligne TOTAL" in score["notes"]["coherence_detail"]

    # L'original n'est jamais modifié.
    originals = list(tmp_data_dirs.originals_dir.iterdir())
    assert len(originals) == 1 and hashlib.sha256(originals[0].read_bytes()).hexdigest() == detail["sha256"]
    assert originals[0].read_bytes() == data


def test_confirming_a_formula_case_gives_points_back(client):
    analysis = _upload(client, book(typed_row=None, total=False))
    aid = analysis["id"]
    (mismatch,) = [a for a in _anomalies(client, aid) if a["category"] == "formula_mismatch"]
    before = client.get(f"/api/v1/analyses/{aid}").json()["score"]["coherence"]
    assert before < 20
    ok = client.post(
        f"/api/v1/analyses/{aid}/decisions",
        json={"anomaly_id": mismatch["id"], "decision": "approve", "comment": "Formule vérifiée (fictif)."},
    )
    assert ok.status_code == 201, ok.text
    current = client.get(f"/api/v1/analyses/{aid}/score").json()["current"]
    assert current["coherence"] == 20.0
    assert current["completeness"] == 30.0  # les formules sans résultat restent exclues


def test_clean_formula_sheet_keeps_full_coherence(client):
    analysis = _upload(client, book(mismatch_row=None, typed_row=None, total=False))
    detail = client.get(f"/api/v1/analyses/{analysis['id']}").json()
    cats = {a["category"] for a in _anomalies(client, analysis["id"])}
    assert not cats & audit.AUDIT_CATEGORIES
    assert detail["score"]["coherence"] == 20.0
    assert "coherence_detail" not in detail["score"]["notes"]
    assert detail["structure"]["uncached_formulas"] == LAST - FIRST + 1


def test_excel_error_is_certain_and_leaves_score_alone(client):
    analysis = _upload(client, book(mismatch_row=None, typed_row=None, total=False, error_row=6))
    items = _anomalies(client, analysis["id"])
    (err,) = [a for a in items if a["category"] == "excel_error"]
    assert err["severity"] == "error" and err["row_index"] == 6 - FIRST and err["current_value"] == "#DIV/0!"
    assert "Erreur certaine" in err["explanation"]
    assert client.get(f"/api/v1/analyses/{analysis['id']}").json()["score"]["coherence"] == 20.0


def test_csv_has_no_excel_checks(client, sample_csv):
    with sample_csv.open("rb") as handle:
        res = client.post("/api/v1/analyses", files={"file": ("mini.csv", handle, "text/csv")})
    assert res.status_code == 201, res.text
    analysis = res.json()["analysis"]
    cats = {a["category"] for a in _anomalies(client, analysis["id"])}
    assert not cats & (audit.AUDIT_CATEGORIES | {audit.SUMMARY_CATEGORY})
    assert analysis["structure"]["uncached_formulas"] == 0


# ---------------------------------------------------------------------------- récapitulatif et limites


def _scan(data: bytes, name: str):
    return next(iter_scans(data, 1000, 60, only={name}))


def test_summary_sheet_typed_number_and_same_sheet_twice():
    wb = openpyxl.Workbook()
    recap = wb.active
    recap.title = "recap"
    recap["A1"], recap["B1"] = "Mois", "Impayés"
    for i, month in enumerate(["jan", "fev", "MARS"], start=2):
        supplier_sheet(wb.create_sheet(month), mismatch_row=None, typed_row=None, total=False)
        recap.cell(row=i, column=1, value=month)
        recap.cell(row=i, column=2, value=f"={month}!C{LAST}")
    recap["A5"], recap["B5"] = "AVRIL", "=fev!C13"  # même feuille que la ligne 3
    recap["A6"], recap["B6"] = "MAI", 42  # saisi à la main
    out = io.BytesIO()
    wb.save(out)
    scan = _scan(out.getvalue(), "recap")
    result = audit.audit_sheet(scan, scan.guess)
    assert result["summary_sheet"] is True
    kinds = {(f["kind"], f["excel_row"]) for f in result["findings"]}
    # Les deux lignes qui renvoient à « fev » sont signalées : on ne sait pas laquelle est fausse.
    assert kinds == {("recap_meme_feuille", 3), ("recap_meme_feuille", 5), ("recap_saisi", 6)}


def test_total_must_cover_formula_rows_without_saved_result():
    wb = openpyxl.Workbook()
    ws = wb.active
    supplier_sheet(ws, mismatch_row=None, typed_row=None, total=False)
    ws.cell(row=LAST + 2, column=1, value="TOTAL")
    ws.cell(row=LAST + 2, column=5, value=f"=SUM(E{FIRST}:E{LAST - 1})")  # Ecart : formules sans résultat
    out = io.BytesIO()
    wb.save(out)
    scan = _scan(out.getvalue(), "Sheet")
    (finding,) = audit.audit_sheet(scan, scan.guess)["findings"]
    assert finding["kind"] == "somme_incomplete" and finding["missing_rows"] == [LAST]


def test_large_sheet_skips_formula_check(monkeypatch):
    from app.services import structure_service

    monkeypatch.setattr(structure_service, "MAX_FORMULA_TEXTS", 3)
    scan = _scan(book(), "Sheet")
    assert scan.formulas_truncated
    result = audit.audit_sheet(scan, scan.guess)
    assert result["skipped"] and not result["findings"]
    assert result["uncached_count"] == (LAST - FIRST + 1) - 1  # toujours compté
