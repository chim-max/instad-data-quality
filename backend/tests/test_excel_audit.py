"""Contrôles Excel sans profil : formules, ligne TOTAL, récapitulatif, erreurs Excel, formules sans résultat.

Classeurs 100 % fictifs construits dans les tests (fournisseurs et factures inventés).
openpyxl n'enregistre aucun résultat de formule : toutes les formules sont « sans résultat enregistré ».
"""

from __future__ import annotations

import hashlib
import io
from datetime import datetime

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
    # Texte de la carte : numérotation Excel, lettre de colonne en majuscule, méthode et impact en clair.
    assert mismatch["explanation"].startswith("Ligne Excel 8, colonne E (« Ecart »)")
    assert mismatch["extra"]["check"].startswith("Formules de la colonne comparées")
    assert mismatch["extra"]["impact"] and mismatch["extra"]["action"]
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


def test_excel_error_is_certain_and_counts_in_validity(client):
    analysis = _upload(client, book(mismatch_row=None, typed_row=None, total=False, error_row=6))
    items = _anomalies(client, analysis["id"])
    (err,) = [a for a in items if a["category"] == "excel_error"]
    assert err["severity"] == "error" and err["row_index"] == 6 - FIRST and err["current_value"] == "#DIV/0!"
    assert "Erreur certaine" in err["explanation"]
    score = client.get(f"/api/v1/analyses/{analysis['id']}").json()["score"]
    # Une erreur Excel est une cellule invalide : Validité, pas Cohérence.
    assert score["coherence"] == 20.0 and score["validity"] < 20.0
    assert "types et formats Excel" in score["notes"]["validity"]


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


# ---------------------------------------------------------------------------- commit B : valeurs


def two_months() -> bytes:
    """Deux feuilles fictives de 12 factures ; erreurs plantées en « jan », reprises en « fev »."""
    wb = openpyxl.Workbook()
    jan = wb.active
    jan.title = "jan"
    fev = wb.create_sheet("fev")
    for ws, base, month in ((jan, 0, 1), (fev, 100, 2)):
        for col, name in enumerate(["Fournisseur", "Facture", "Montant", "Adresse IP", "Date"], start=1):
            ws.cell(row=1, column=col, value=name)
        for r in range(2, 14):
            ws.cell(row=r, column=1, value="FOURNISSEUR SIGMA" if r % 2 else "FOURNISSEUR OMEGA")
            ws.cell(row=r, column=2, value=f"FAC-{base + r:04d}")
            ws.cell(row=r, column=3, value=100.25 + r)
            ws.cell(row=r, column=4, value=f"10.0.{month}.{r}")
            ws.cell(row=r, column=5, value=datetime(2026, month, r))
    jan["C5"] = "N/A"  # texte à la place d'un nombre (pas une case vide)
    jan["C6"] = "1 245,50"  # nombre saisi en texte
    jan["C7"] = -50.0  # signe inattendu
    jan["D8"] = "10.0.300.1"  # adresse IPv4 impossible
    jan["A9"] = "Fournisseur Sigma"  # variante d'écriture de « FOURNISSEUR SIGMA »
    fev["B3"] = "fac-0003"  # même facture que jan B3, autre casse
    for col in range(1, 6):  # fev ligne 4 = copie de jan ligne 10
        fev.cell(row=4, column=col, value=jan.cell(row=10, column=col).value)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_value_checks_across_sheets():
    data = two_months()
    context = audit.workbook_context(data, [{"name": "jan"}, {"name": "fev"}], 1000, 60)
    jan = _scan(data, "jan")
    result = audit.audit_sheet(jan, jan.guess, context)
    found = {(f["kind"], f["excel_row"]) for f in result["findings"]}
    assert {
        ("texte_type", 5), ("nombre_en_texte", 6), ("signe_inattendu", 7), ("format_minoritaire", 8),
        ("variante_ecriture", 9),
    } <= found
    # « jan » ne contient que les originaux des doublons : aucune carte de doublon ici.
    assert not {k for k, _ in found} & {"valeur_en_double", "ligne_repetee"}
    assert result["na_text"] == {"Montant": [5 - 2]}
    # fev : UNE carte par groupe, sur la ligne répétée, l'original (jan) nommé dans le groupe.
    fev = _scan(data, "fev")
    fev_result = audit.audit_sheet(fev, fev.guess, context)
    fev_found = {(f["kind"], f["excel_row"]) for f in fev_result["findings"]}
    assert {("format_minoritaire", 3), ("valeur_en_double", 3), ("valeur_en_double", 4), ("ligne_repetee", 4)} <= fev_found
    (row_group,) = [f for f in fev_result["findings"] if f["kind"] == "ligne_repetee"]
    assert row_group["group"] == [
        {"sheet": "jan", "excel_row": 10, "original": True},
        {"sheet": "fev", "excel_row": 4, "original": False},
    ]
    assert row_group["repeated_rows"] == [4 - 2]
    # Sans les autres feuilles : pas de doublon entre feuilles.
    alone = {(f["kind"], f["excel_row"]) for f in audit.audit_sheet(fev, fev.guess)["findings"]}
    assert ("valeur_en_double", 3) not in alone and ("ligne_repetee", 4) not in alone


def test_duplicate_group_within_a_sheet_is_one_case():
    wb = openpyxl.Workbook()
    ws = wb.active
    supplier_sheet(ws, mismatch_row=None, typed_row=None, total=False)
    ws["B12"] = "fac-0005 "  # même facture que la ligne 5 (casse et espace différents) ; 9 valeurs distinctes sur 10
    out = io.BytesIO()
    wb.save(out)
    scan = _scan(out.getvalue(), "Sheet")
    groups = [f for f in audit.audit_sheet(scan, scan.guess)["findings"] if f["kind"] == "valeur_en_double"]
    assert len(groups) == 1  # une seule carte pour le groupe, pas une par ligne
    assert [(m["excel_row"], m["original"]) for m in groups[0]["group"]] == [(5, True), (12, False)]
    assert groups[0]["excel_row"] == 12 and groups[0]["repeated_rows"] == [12 - FIRST]


def test_value_checks_in_a_workbook_analysis(client, monkeypatch):
    import json

    from app.services import workbook_service

    monkeypatch.setattr(workbook_service, "_spawn", lambda target, args, name: target(*args))
    res = client.post(
        "/api/v1/workbooks",
        files={"file": ("factures.xlsx", io.BytesIO(two_months()), XLSX)},
        data={"sheets": json.dumps([{"name": "jan"}, {"name": "fev"}])},
    )
    assert res.status_code == 202, res.text
    view = client.get(f"/api/v1/workbooks/{res.json()['workbook_id']}").json()
    jan_id = next(s["analysis_id"] for s in view["sheets"] if s["name"] == "jan")
    items = _anomalies(client, jan_id)
    # « N/A » saisi : signalé comme texte, jamais compté comme valeur manquante.
    assert not [a for a in items if a["category"] == "missing" and a["column_name"] == "Montant"]
    (text,) = [a for a in items if a["category"] == "type_mismatch" and a["row_index"] == 3]
    assert text["severity"] == "to_verify" and text["current_value"] == "N/A"
    assert not [a for a in items if a["category"] in {"duplicate_value", "row_repeated"}]  # originaux seulement
    fev_id = next(s["analysis_id"] for s in view["sheets"] if s["name"] == "fev")
    dup = [a for a in _anomalies(client, fev_id) if a["category"] == "duplicate_value" and a["row_index"] == 1]
    assert len(dup) == 1 and "original : « jan » ligne 3" in dup[0]["explanation"]
    assert all(a["severity"] == "to_verify" for a in items if a["category"] in audit.AUDIT_CATEGORIES - {"excel_error"})


# ---------------------------------------------------------------------------- commit C : règles apprises


def tickets() -> bytes:
    """Deux feuilles fictives de 24 tickets (« Ouvert » : pas de date de clôture) et une ligne « S » égarée."""
    wb = openpyxl.Workbook()
    s1 = wb.active
    s1.title = "S1"
    s2 = wb.create_sheet("S2")
    for ws, base in ((s1, 0), (s2, 100)):
        for col, name in enumerate(["Ticket", "Statut", "Date ouverture", "Date clôture", "Date échéance", "Montant"], 1):
            ws.cell(row=1, column=col, value=name)
        for r in range(2, 26):
            ws.cell(row=r, column=1, value=f"T-{base + r:04d}")
            ws.cell(row=r, column=2, value="Ouvert" if r % 3 == 0 else "Clos")
            ws.cell(row=r, column=3, value=datetime(2026, 3, r))
            if r % 3:
                ws.cell(row=r, column=4, value=datetime(2026, 4, r))
            ws.cell(row=r, column=5, value=datetime(2027, 12, r))  # échéance future : normale
            ws.cell(row=r, column=6, value=50.0 + r)
    s1["D4"] = "01/02/2026"  # clôture avant l'ouverture (date saisie en texte)
    s1["C5"] = datetime(2025, 3, 5)  # année mal saisie : loin des autres dates de la feuille
    s1["D7"] = None  # ticket « Clos » sans date de clôture
    s1["D9"] = datetime(2026, 4, 9)  # ticket « Ouvert » avec une date de clôture
    s1["C12"] = datetime(2027, 6, 1)  # ouverture dans le futur
    s1["A26"] = "S"  # ligne isolée
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_learned_rules_across_sheets():
    data = tickets()
    context = audit.workbook_context(data, [{"name": "S1"}, {"name": "S2"}], 1000, 60)
    s1 = _scan(data, "S1")
    result = audit.audit_sheet(s1, s1.guess, context)
    found = {(f["kind"], f["excel_row"], f["column"]) for f in result["findings"]}
    assert {
        ("ordre_inhabituel", 4, "Date clôture"),
        ("date_eloignee", 5, "Date ouverture"),
        ("vide_inattendu", 7, "Date clôture"),
        ("rempli_inattendu", 9, "Date clôture"),
        ("ligne_isolee", 26, "Ticket"),
    } <= found
    assert [f["kind"] for f in result["findings"] if f["excel_row"] == 26] == ["ligne_isolee"]
    # Ni l'échéance future, ni l'ouverture future (contrôle des dates), ni les originaux ne sont signalés ici.
    assert not [f for f in result["findings"] if f["column"] == "Date échéance" or f["excel_row"] == 12]
    (order,) = [f for f in result["findings"] if f["kind"] == "ordre_inhabituel"]
    assert "l'ordre habituel n'est pas respecté" in order["reason"] and order["pair"] == ["Date ouverture", "Date clôture"]
    # Vides attendus : les tickets « Ouvert » (sauf la ligne 9, remplie) et les cases vides de la ligne « S ».
    ouvert = [r - 2 for r in range(2, 26) if r % 3 == 0 and r != 9]
    assert result["expected_empty"]["Date clôture"] == sorted(ouvert + [26 - 2])
    assert result["expected_empty"]["Montant"] == [26 - 2]
    assert result["learned"]["order_pairs"] >= 1 and result["learned"]["conditional_rules"] == 1
    # Une seule feuille : trop peu de lignes pour apprendre l'ordre ou le vide conditionnel.
    alone = {f["kind"] for f in audit.audit_sheet(s1, s1.guess)["findings"]}
    assert not alone & {"ordre_inhabituel", "vide_inattendu", "rempli_inattendu"}
    assert {"date_eloignee", "ligne_isolee"} <= alone


def test_learned_rules_in_a_workbook_analysis(client, monkeypatch):
    import json

    from app.services import workbook_service

    monkeypatch.setattr(workbook_service, "_spawn", lambda target, args, name: target(*args))
    res = client.post(
        "/api/v1/workbooks",
        files={"file": ("tickets.xlsx", io.BytesIO(tickets()), XLSX)},
        data={"sheets": json.dumps([{"name": "S1"}, {"name": "S2"}])},
    )
    assert res.status_code == 202, res.text
    view = client.get(f"/api/v1/workbooks/{res.json()['workbook_id']}").json()
    s1_id = next(s["analysis_id"] for s in view["sheets"] if s["name"] == "S1")
    items = _anomalies(client, s1_id)
    missing = {(a["column_name"], a["row_index"]) for a in items if a["category"] == "missing" and a["row_index"] is not None}
    # Seule la clôture manquante d'un ticket « Clos » reste une valeur manquante ; rien sur la ligne « S ».
    assert ("Date clôture", 7 - 2) in missing
    assert not {m for m in missing if m[1] in {r - 2 for r in range(3, 26, 3)} | {26 - 2}}
    cats = {a["category"] for a in items}
    assert {"date_order", "date_far", "conditional_empty", "isolated_row"} <= cats
    assert all(a["severity"] == "to_verify" for a in items if a["category"] in audit.AUDIT_CATEGORIES - {"excel_error"})
    # Date future : « à vérifier » dans une colonne ordinaire, rien dans la colonne d'échéance.
    dates = [a for a in items if a["category"] == "invalid_date" and a["row_index"] is not None]
    assert [(a["column_name"], a["row_index"], a["severity"]) for a in dates] == [("Date ouverture", 12 - 2, "to_verify")]
    score = client.get(f"/api/v1/analyses/{s1_id}").json()["score"]
    notes = score["notes"]
    assert score["outliers"] < 10.0 and "loin des autres" in notes["outliers_detail"]  # plausibilité
    assert score["coherence"] < 20.0 and "ordre habituel" in notes["coherence_detail"]
    assert notes["level_coherence"] == "partial" and "verdict" not in notes
    assert notes["timeliness_latest"] == "2026-04-25" and notes["timeliness_column"] == "Date clôture"
    assert notes["level_timeliness"] == "partial"


def test_summary_sheet_with_a_profile_whose_columns_are_absent(client):
    """Récapitulatif + profil « journaux de sécurité » choisi : aucune de ses colonnes, aucune règle appliquée."""
    wb = openpyxl.Workbook()
    recap = wb.active
    recap.title = "recap"
    recap["A1"], recap["B1"] = "Mois", "Impayés"
    for i, month in enumerate(["jan", "fev", "MARS"], start=2):
        supplier_sheet(wb.create_sheet(month), mismatch_row=None, typed_row=None, total=False)
        recap.cell(row=i, column=1, value=month)
        recap.cell(row=i, column=2, value=f"={month}!C{LAST}")
    recap["A5"], recap["B5"] = "AVRIL", 42  # saisi à la main : un contrôle Excel retire des points
    out = io.BytesIO()
    wb.save(out)
    res = client.post("/api/v1/analyses", files={"file": ("recap.xlsx", io.BytesIO(out.getvalue()), XLSX)},
                      data={"sheet_name": "recap", "rules_profile": "cyber"})
    assert res.status_code == 201, res.text
    analysis = res.json()["analysis"]
    notes, profile = analysis["score"]["notes"], analysis["rules_profile"]
    assert profile["mode"] == "choisi" and profile["matched_columns"] == [] and profile["rules_applied"] == 0
    assert profile["min_columns"] == 6 and profile["profile_columns"] > 6
    assert notes["profile_status"].startswith("Profil choisi, mais aucune de ses colonnes n'est dans cette feuille")
    # Contrôles Excel faits (récapitulatif) : Cohérence « en partie », pas « non évalués », jamais « mesurée ».
    assert analysis["score"]["coherence"] < 20.0
    assert notes["level_coherence"] == "partial" and "verdict" not in notes
    assert notes["level_validity"] != "measured"


def test_no_coherence_check_at_all_says_not_evaluated(client):
    wb = openpyxl.Workbook()
    ws = wb.active
    for col, name in enumerate(["Nom", "Ville", "Note"], start=1):
        ws.cell(row=1, column=col, value=name)
    for r in range(2, 8):
        ws.cell(row=r, column=1, value=f"Personne {r}")
        ws.cell(row=r, column=2, value="Ville A" if r % 2 else "Ville B")
        ws.cell(row=r, column=3, value=f"note {r}")
    out = io.BytesIO()
    wb.save(out)
    notes = _upload(client, out.getvalue())["score"]["notes"]
    assert notes["level_coherence"] == "not_measured" and notes["verdict"] == "coherence_not_evaluated"
    assert notes["profile_status"] == "Aucun profil métier reconnu dans cette feuille : aucune règle appliquée"


def test_csv_dimension_levels_without_excel_checks(client, sample_csv):
    with sample_csv.open("rb") as handle:
        res = client.post("/api/v1/analyses", files={"file": ("mini.csv", handle, "text/csv")})
    notes = res.json()["analysis"]["score"]["notes"]
    assert {notes[f"level_{d}"] for d in ("completeness", "uniqueness")} == {"measured"}
    assert all(notes[f"level_{d}"] in {"measured", "partial", "not_measured"}
               for d in ("validity", "coherence", "plausibility", "timeliness"))
    assert "contrôles Excel" not in notes["level_uniqueness_why"]


def test_conditional_rule_on_a_group_of_values_and_formula_cells():
    from app.services import excel_values_service as ev

    def sheet(rows):
        """rows : (statut, clôture remplie ?, formule ?) ; résumé minimal d'une feuille fictive."""
        cells_s = [(p, p + 2, "text", st, False) for p, (st, _, _) in enumerate(rows)]
        cells_d = [(p, p + 2, "date", "2026-04-01", f) for p, (_, filled, f) in enumerate(rows) if filled]
        return {
            "sheet": "S", "positions": [(p, p + 2, 3, 0) for p in range(len(rows))],
            "columns": {"statut": {"name": "Statut", "index": 1, "cells": cells_s, "formulas": []},
                        "cloture": {"name": "Clôture", "index": 2, "cells": cells_d,
                                    "formulas": [p for p, r in enumerate(rows) if r[2]]}},
        }

    # « Ouvert » : 7 vides sur 8 (87,5 %) ; « En cours » : 6 sur 6 ; groupe : 13 sur 14 (93 %) → règle apprise.
    rows = [("Ouvert", p == 0, False) for p in range(8)] + [("En cours", False, False)] * 6
    rows += [("Clos", True, False)] * 20 + [("Clos", False, True)] * 3  # 3 formules sans résultat : ignorées
    label, hold, hold_empty, rest, rest_filled = ev._conditions([sheet(rows)], "cloture", "statut")
    assert label == frozenset({"ouvert", "en cours"}) and (hold, hold_empty) == (14, 13) and (rest, rest_filled) == (20, 20)


# ---------------------------------------------------------------------------- commit D


def invoices() -> bytes:
    """Deux feuilles fictives de 14 factures : payé ≤ facturé, échéance saisie en texte, mode de paiement."""
    wb = openpyxl.Workbook()
    a = wb.active
    a.title = "A"
    b = wb.create_sheet("B")
    for ws, base in ((a, 0), (b, 100)):
        for col, name in enumerate(["Facture", "Facturé", "Payé", "Echéance", "Mode", "Reste"], 1):
            ws.cell(row=1, column=col, value=name)
        for r in range(2, 16):
            ws.cell(row=r, column=1, value=f"F-{base + r:04d}")
            ws.cell(row=r, column=2, value=1000.0 + 10 * r)
            ws.cell(row=r, column=3, value=500.0 + r)
            ws.cell(row=r, column=4, value=f"{r:02d}/05/2026")
            ws.cell(row=r, column=5, value="Virement" if r % 2 else "Cheque")
            ws.cell(row=r, column=6, value=f"=B{r}-C{r}")
    a["C5"] = 2000.0  # payé au-dessus du facturé
    a["D6"] = "31/04/2026"  # 31 avril : n'existe pas (colonne sans « date » dans son nom)
    a["E7"] = "Cheque "  # espace en trop à la fin
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_amount_order_impossible_text_date_and_trailing_space():
    data = invoices()
    context = audit.workbook_context(data, [{"name": "A"}, {"name": "B"}], 1000, 60)
    sheet = _scan(data, "A")
    result = audit.audit_sheet(sheet, sheet.guess, context)
    found = {(f["kind"], f["excel_row"], f["column"]): f for f in result["findings"]}
    over = found[("montant_superieur", 5, "Payé")]
    assert over["pair"] == ["Payé", "Facturé"] and "l'ordre habituel n'est pas respecté" in over["reason"]
    assert ("date_impossible", 6, "Echéance") in found
    variant = found[("variante_ecriture", 7, "Mode")]
    assert variant["value"] == "Cheque " and "espaces en trop" in variant["reason"]
    assert result["learned"]["order_pairs"] >= 1
    # Formules (Reste) : jamais dans un ordre de montants ; une seule feuille : trop peu de lignes (14 < 20).
    assert not [f for f in result["findings"] if f["kind"] == "montant_superieur" and "Reste" in f["pair"]]
    alone = {f["kind"] for f in audit.audit_sheet(sheet, sheet.guess)["findings"]}
    assert "montant_superieur" not in alone and "date_impossible" in alone


def test_impossible_text_date_is_certain_and_formula_column_has_no_outliers(client):
    from app.services import excel_audit_service as xl

    item = {"kind": "date_impossible", "row": 4, "column": "Echéance", "excel_column": "D", "excel_row": 6,
            "value": "31/04/2026", "reason": "cette date n'existe pas"}
    import pandas as pd

    (card, _summary) = xl.detect({"excel_audit": {"findings": [item], "learned": {}}}, pd.DataFrame({"Echéance": ["x"] * 6}))
    assert card.category == "impossible_date" and card.severity == "error" and "Erreur certaine" in card.explanation
    assert xl.outlier_excluded({"excel_audit": {"formula_columns": ["Reste"], "uncached": {}}}) == ["Reste"]


def test_formula_with_saved_result_counts_as_filled():
    from app.services import excel_values_service as ev

    # DJF : formule (avec résultat) quand TAUX est rempli, case vide sinon.
    n = 30
    cells_t = [(p, p + 2, "number", 1.5, False) for p in range(n) if p % 3]
    cells_d = [(p, p + 2, "number", 10.0, True) for p in range(n) if p % 3]
    d = {"sheet": "S", "positions": [(p, p + 2, 3, 0) for p in range(n)],
         "columns": {"taux": {"name": "TAUX", "index": 1, "cells": cells_t, "formulas": []},
                     "djf": {"name": "DJF", "index": 2, "cells": cells_d, "formulas": [c[0] for c in cells_d]}}}
    label, hold, hold_empty, rest, rest_filled = ev._conditions([d], "djf", "taux")
    assert label == "vide" and hold == hold_empty == 10 and rest == rest_filled == 20
