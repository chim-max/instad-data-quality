"""Profils métier à concepts : incidents, vulnérabilités, factures fournisseurs / créances.

Données 100 % fictives construites dans les tests (aucun classeur réel, aucun fichier de vérité).
Échelle CVSS : FIRST, CVSS v3.1, section 5 (None 0.0, Low 0.1-3.9, Medium 4.0-6.9, High 7.0-8.9,
Critical 9.0-10.0).
"""

from __future__ import annotations

import io
from datetime import datetime

import openpyxl
import pandas as pd
import pytest

from app.rules.profiles import get_profile, list_profiles, name_tokens, resolve_profile
from app.services.profile_rules_service import ProfileRulesService

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SERVICE = ProfileRulesService()

INCIDENT_COLS = ["ID incident", "Date de detection", "Date de cloture", "Adresse IP source", "Gravite",
                 "Score CVSS", "Statut"]
VULN_COLS = ["Nom de la machine", "Adresse IP", "Date dernier scan", "Vulnerabilite (CVE)", "Score CVSS",
             "Criticite", "Correctif applique", "Date du correctif"]
SUPPLIER_COLS = ["Nom du fournisseur", "Date de facture", "DATE D'ECHEANCE", "Montant facturer",
                 "Montant payer", "Ecart Impayer", "DATE DE PAIEMENT"]


def _results(df: pd.DataFrame, profile_id: str) -> dict[str, object]:
    return {str(r.rule["id"]): r for r in SERVICE.evaluate(df, get_profile(profile_id))}


def _incident(i: int, **over) -> dict:
    row = {"ID incident": f"INC-{i:03d}", "Date de detection": datetime(2026, 1, 1 + i % 20),
           "Date de cloture": datetime(2026, 1, 3 + i % 20), "Adresse IP source": f"10.0.0.{i}",
           "Gravite": "Moyenne", "Score CVSS": 5.0, "Statut": "Clôturé"}
    row.update(over)
    return row


# ---------------------------------------------------------------------------- activation


def test_each_profile_activates_on_its_own_columns_and_never_cyber():
    assert resolve_profile(INCIDENT_COLS).profile.id == "incidents"
    assert resolve_profile(VULN_COLS).profile.id == "vulnerabilites"
    assert resolve_profile(SUPPLIER_COLS).profile.id == "fournisseurs"
    # Créances clients : vocabulaire du métier.
    creances = ["Client", "Date facture", "Date d'échéance", "Montant TTC", "Montant encaissé",
                "Reste à payer", "Date d'encaissement"]
    assert resolve_profile(creances).profile.id == "fournisseurs"
    assert {p.id for p in list_profiles()} >= {"cyber", "incidents", "vulnerabilites", "fournisseurs"}


def test_name_variants_match_the_same_concept():
    assert name_tokens("DATES_DE_CLÔTURES") == name_tokens("Date de cloture") == ("date", "cloture")
    assert name_tokens("Montant facturer") == name_tokens("Montant facturé")
    cmap = get_profile("incidents").concept_map(["date détection", "DATE_DE_CLOTURE", "STATUT", "gravité",
                                                 "cvss", "IP"])
    assert cmap["date_cloture"] == "DATE_DE_CLOTURE" and cmap["ip"] == "IP" and len(cmap) == 6
    # Une colonne ne sert qu'à un concept ; la plus proche gagne.
    vmap = get_profile("vulnerabilites").concept_map(VULN_COLS)
    assert vmap["date_correctif"] == "Date du correctif" and vmap["correctif"] == "Correctif applique"


@pytest.mark.parametrize(
    "columns",
    [["MOIS", "NB INCIDENTS", "NB CRITIQUES"],
     ["SITE", "NB MACHINES", "CRITIQUES NON CORRIGEES"],
     ["FOURNISSEUR", "NB FACTURES", "TOTAL FACTURE", "TOTAL PAYE", "RESTE"]],
)
def test_recap_columns_activate_no_profile(columns):
    assert resolve_profile(columns) is None


def test_shared_concept_statut_does_not_pull_the_incidents_profile():
    columns = ["Fournisseur", "Date de facture", "Date d'échéance", "Montant facturé", "Montant payé",
               "Date de paiement", "Statut paiement"]
    active = resolve_profile(columns)
    assert active.profile.id == "fournisseurs"
    assert len(get_profile("incidents").matched_columns(columns)) < get_profile("incidents").min_columns


def test_recap_sheets_say_no_rule_applied(client):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "recap incidents"
    ws.append(["MOIS", "NB INCIDENTS", "NB CRITIQUES"])
    for i, month in enumerate(["jan", "fev", "mars", "avril", "mai", "juin"]):
        ws.append([month, 10 + i, i])
    sup = wb.create_sheet("recap fournisseurs")
    sup.append(["FOURNISSEUR", "NB FACTURES", "TOTAL FACTURE", "TOTAL PAYE", "RESTE"])
    for i in range(6):
        sup.append([f"FOURNISSEUR {i}", 3 + i, 1000.0 + i, 900.0 + i, 100.0])
    out = io.BytesIO()
    wb.save(out)
    for sheet in ("recap incidents", "recap fournisseurs"):
        res = client.post("/api/v1/analyses", files={"file": ("recap.xlsx", io.BytesIO(out.getvalue()), XLSX)},
                          data={"sheet_name": sheet})
        assert res.status_code == 201, res.text
        analysis = res.json()["analysis"]
        assert analysis["rules_profile"] is None
        assert analysis["score"]["notes"]["profile_status"].endswith("aucune règle appliquée")


# ---------------------------------------------------------------------------- incidents


def test_incident_rules_true_and_false():
    rows = [_incident(i) for i in range(6)]
    rows[1]["Date de cloture"] = datetime(2025, 12, 1)  # clôture avant détection
    rows[2]["Date de cloture"] = None  # clos sans date
    rows[3]["Statut"] = "En cours"  # ouvert avec une date
    rows[4].update({"Statut": "ouvert", "Date de cloture": None})  # ouvert, vide : correct
    res = _results(pd.DataFrame(rows), "incidents")
    assert res["cloture_avant_detection"].rows == [1]
    assert res["clos_sans_date"].rows == [2]
    assert res["ouvert_avec_date"].rows == [3]
    assert res["delai_traitement"].skipped == "règle désactivée : aucun délai fixé"


def test_missing_column_skips_the_rule():
    df = pd.DataFrame([_incident(i) for i in range(5)]).drop(columns=["Statut"])
    res = _results(df, "incidents")
    assert res["clos_sans_date"].skipped == "colonne(s) absente(s) : statut"
    no_close = _results(pd.DataFrame([_incident(i) for i in range(5)]).drop(columns=["Date de cloture"]), "incidents")
    assert no_close["cloture_avant_detection"].skipped == "colonne(s) absente(s) : date de clôture"
    assert not res["cloture_avant_detection"].skipped


@pytest.mark.parametrize(
    ("score", "band"),
    [(0.0, "None"), (0.1, "Low"), (3.9, "Low"), (4.0, "Medium"), (6.9, "Medium"), (7.0, "High"),
     (8.9, "High"), (9.0, "Critical"), (10.0, "Critical")],
)
def test_cvss_band_edges(score, band):
    assert ProfileRulesService.band(score) == band


def test_cvss_scale_and_gravity_band():
    words = {"None": "Aucune", "Low": "Faible", "Medium": "Moyenne", "High": "Haute", "Critical": "Critique"}
    scores = [0.0, 0.1, 3.9, 4.0, 6.9, 7.0, 8.9, 9.0, 10.0]
    rows = [_incident(i, **{"Score CVSS": s, "Gravite": words[ProfileRulesService.band(s)]})
            for i, s in enumerate(scores)]
    rows.append(_incident(9, **{"Score CVSS": 10.1, "Gravite": "Critique"}))  # hors échelle : erreur certaine
    rows.append(_incident(10, **{"Score CVSS": 6.8, "Gravite": "Haute"}))  # une classe d'écart : à vérifier
    rows.append(_incident(11, **{"Score CVSS": 6.8, "Gravite": "P1"}))  # mot inconnu : ligne ignorée
    df = pd.DataFrame(rows)
    res = _results(df, "incidents")
    assert res["cvss_hors_echelle"].rows == [9]
    assert res["gravite_cvss"].rows == [10]
    assert res["gravite_cvss"].messages[10] == "CVSS 6,8 = Medium, gravite saisie = Haute (High)"
    cards = [c for c in SERVICE.detect_all(df, resolve_profile(df.columns)) if c.row_index is not None]
    scale = next(c for c in cards if c.extra["rule_id"] == "cvss_hors_echelle")
    band = next(c for c in cards if c.extra["rule_id"] == "gravite_cvss")
    assert scale.severity == "error" and scale.explanation.endswith("Erreur certaine.")
    assert band.severity == "to_verify" and "impact métier" in band.explanation
    assert band.explanation.endswith("À vérifier.")


def test_ip_rule():
    rows = [_incident(i) for i in range(5)]
    rows[2]["Adresse IP source"] = "10.0.0.300"
    rows[3]["Adresse IP source"] = "fe80::1"
    assert _results(pd.DataFrame(rows), "incidents")["ip_invalide"].rows == [2]


# ---------------------------------------------------------------------------- vulnérabilités


def _vuln(i: int, **over) -> dict:
    row = {"Nom de la machine": f"SRV-{i:02d}", "Adresse IP": f"192.168.1.{i}",
           "Date dernier scan": datetime(2026, 2, 1), "Vulnerabilite (CVE)": f"CVE-2025-{1000 + i}",
           "Score CVSS": 7.5, "Criticite": "Haute", "Correctif applique": "Oui",
           "Date du correctif": datetime(2026, 2, 10)}
    row.update(over)
    return row


def test_cve_format_is_certain_and_case_is_to_verify():
    rows = [_vuln(i) for i in range(6)]
    rows[1]["Vulnerabilite (CVE)"] = "CVE-25-1234"  # forme impossible
    rows[2]["Vulnerabilite (CVE)"] = "cve-2025-1234"  # bonne forme, minuscules
    rows[3]["Vulnerabilite (CVE)"] = "CVE-2025-123456"  # 6 chiffres : valide
    df = pd.DataFrame(rows)
    res = _results(df, "vulnerabilites")
    assert res["cve_format"].rows == [1] and res["cve_casse"].rows == [2]
    cards = {c.extra["rule_id"]: c for c in SERVICE.detect_all(df, resolve_profile(df.columns))
             if c.row_index is not None}
    assert cards["cve_format"].severity == "error" and cards["cve_casse"].severity == "to_verify"


def test_patch_rules_true_and_false():
    rows = [_vuln(i) for i in range(6)]
    rows[1]["Date du correctif"] = None  # oui sans date
    rows[2].update({"Correctif applique": "Non"})  # non avec date
    rows[3].update({"Correctif applique": "non", "Date du correctif": None})  # correct
    rows[4]["Date du correctif"] = datetime(2026, 1, 15)  # avant le scan
    res = _results(pd.DataFrame(rows), "vulnerabilites")
    assert res["corrige_sans_date"].rows == [1]
    assert res["non_corrige_avec_date"].rows == [2]
    assert res["correctif_avant_scan"].rows == [4]
    assert res["delai_correction"].skipped


# ---------------------------------------------------------------------------- fournisseurs


def _invoice(i: int, **over) -> dict:
    row = {"Nom du fournisseur": f"FOURNISSEUR {i}", "Date de facture": datetime(2026, 3, 1),
           "DATE D'ECHEANCE": datetime(2026, 3, 31), "Montant facturer": 1000.0, "Montant payer": 1000.0,
           "Ecart Impayer": 0.0, "DATE DE PAIEMENT": datetime(2026, 3, 20)}
    row.update(over)
    return row


def test_supplier_rules_true_and_false():
    rows = [_invoice(i) for i in range(9)]
    rows[1]["DATE D'ECHEANCE"] = datetime(2026, 2, 1)  # échéance avant facture
    rows[2]["DATE DE PAIEMENT"] = datetime(2026, 2, 15)  # paiement avant facture
    rows[3].update({"Montant payer": 1200.0, "Ecart Impayer": -200.0})  # trop payé
    rows[4]["DATE DE PAIEMENT"] = None  # soldée sans date
    rows[5].update({"Montant payer": 0.0, "Ecart Impayer": 1000.0})  # rien payé mais une date
    rows[6].update({"Montant payer": None, "Ecart Impayer": 1000.0, "DATE DE PAIEMENT": None})  # correct
    rows[7]["Ecart Impayer"] = 50.0  # écart faux
    rows[8].update({"Montant payer": 999.995, "Ecart Impayer": 0.005})  # arrondi toléré
    res = _results(pd.DataFrame(rows), "fournisseurs")
    assert res["echeance_avant_facture"].rows == [1]
    assert res["paiement_avant_facture"].rows == [2]
    assert res["paye_au_dessus"].rows == [3]
    assert res["solde_sans_date"].rows == [4]
    assert res["impaye_avec_date"].rows == [5]
    assert res["ecart_faux"].rows == [7]


def test_expected_empty_is_not_a_missing_value():
    rows = [_invoice(i) for i in range(6)]
    rows[2].update({"Montant payer": 0.0, "Ecart Impayer": 1000.0, "DATE DE PAIEMENT": None})
    df = pd.DataFrame(rows)
    exempt = ProfileRulesService.missing_exempt(df, resolve_profile(df.columns))
    assert bool(exempt["DATE DE PAIEMENT"][2]) and not bool(exempt["DATE DE PAIEMENT"][0])


# ---------------------------------------------------------------------------- dans une analyse


def _supplier_book(n: int = 24) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "mars"
    ws.append(SUPPLIER_COLS)
    for i in range(n):
        r = _invoice(i, **{"Date de facture": datetime(2026, 3, 1 + i % 25),
                           "DATE D'ECHEANCE": datetime(2026, 4, 1 + i % 25),
                           "DATE DE PAIEMENT": datetime(2026, 4, 1 + i % 25)})
        ws.append([r[c] for c in SUPPLIER_COLS])
    ws.cell(row=5, column=7, value=datetime(2026, 1, 2))  # ligne 4 (données) : paiement avant facture
    ws.cell(row=8, column=5, value=1300.0)  # trop payé (et écart faux : même ligne)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_profile_in_an_analysis_one_card_per_cell_and_row_share_score(client):
    res = client.post("/api/v1/analyses", files={"file": ("f.xlsx", io.BytesIO(_supplier_book()), XLSX)})
    assert res.status_code == 201, res.text
    analysis = res.json()["analysis"]
    assert analysis["rules_profile"]["id"] == "fournisseurs" and analysis["rules_profile"]["mode"] == "auto"
    anomalies = client.get(f"/api/v1/analyses/{analysis['id']}/anomalies").json()
    rows = [a for a in anomalies if a["row_index"] is not None]
    cells = [(a["row_index"], a["column_name"]) for a in rows]
    # Une seule carte par cellule : la règle du profil remplace le contrôle Excel générique.
    assert len(cells) == len(set(cells)), [(a["row_index"], a["column_name"], a["category"], a["method"], a["explanation"][:90]) for a in rows]
    kinds = {(a["row_index"], (a.get("extra") or {}).get("rule_id")) for a in rows}
    assert (3, "paiement_avant_facture") in kinds and (6, "paye_au_dessus") in kinds
    notes = analysis["score"]["notes"]
    assert notes["level_coherence"] == "measured"
    # Part des lignes : 2 lignes en défaut sur 24 → moins de 20 points, loin de 0.
    assert 15.0 < analysis["score"]["coherence"] < 20.0
    assert "ligne(s) sur 24" in notes["coherence"]


def test_choosing_no_profile_keeps_the_excel_checks(client):
    res = client.post("/api/v1/analyses", files={"file": ("f.xlsx", io.BytesIO(_supplier_book()), XLSX)},
                      data={"rules_profile": "aucun"})
    assert res.status_code == 201, res.text
    analysis = res.json()["analysis"]
    assert analysis["rules_profile"] is None
    anomalies = client.get(f"/api/v1/analyses/{analysis['id']}/anomalies").json()
    assert not any((a.get("method") or "").startswith("profil_") for a in anomalies)


def test_approving_a_profile_case_gives_its_row_back(client):
    res = client.post("/api/v1/analyses", files={"file": ("f.xlsx", io.BytesIO(_supplier_book()), XLSX)})
    aid = res.json()["analysis"]["id"]
    before = res.json()["analysis"]["score"]["coherence"]
    anomalies = client.get(f"/api/v1/analyses/{aid}/anomalies").json()
    (card,) = [a for a in anomalies if a["row_index"] == 3 and (a.get("extra") or {}).get("rule_id")
               == "paiement_avant_facture"]
    ok = client.post(f"/api/v1/analyses/{aid}/decisions",
                     json={"anomaly_id": card["id"], "decision": "approve", "comment": "Acompte (fictif)."})
    assert ok.status_code == 201, ok.text
    current = client.get(f"/api/v1/analyses/{aid}/score").json()["current"]
    # Une ligne en défaut sur deux est close : la Cohérence remonte, sans revenir à 20 (ligne 7 reste).
    assert before < current["coherence"] < 20.0


def test_na_text_counts_as_empty_for_required_and_empty_rules():
    rows = [_vuln(i) for i in range(4)]
    rows[1].update({"Correctif applique": "Non", "Date du correctif": "N/A"})  # vide attendu : correct
    rows[2].update({"Correctif applique": "Oui", "Date du correctif": "N/A"})  # date requise absente
    res = _results(pd.DataFrame(rows), "vulnerabilites")
    assert res["non_corrige_avec_date"].rows == []
    assert res["corrige_sans_date"].rows == [2]


def test_profile_card_uses_the_excel_row_number_like_the_excel_cards(client):
    """En-tête en ligne 5 : la carte du profil et la carte du contrôle Excel d'une même ligne disent la même ligne."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "incidents"
    ws["A1"] = "SUIVI DES INCIDENTS (FICTIF)"
    ws["A3"] = "Service sécurité"
    for col, name in enumerate(INCIDENT_COLS, start=1):
        ws.cell(row=5, column=col, value=name)
    for k in range(12):
        r = _incident(k)
        for col, name in enumerate(INCIDENT_COLS, start=1):
            ws.cell(row=6 + k, column=col, value=r[name])
    ws.cell(row=9, column=3).value = None  # ligne Excel 9 : incident clôturé sans date de clôture
    ws.cell(row=9, column=1, value="#DIV/0!")  # même ligne : erreur Excel (carte du contrôle Excel)
    out = io.BytesIO()
    wb.save(out)
    analysis = client.post("/api/v1/analyses", files={"file": ("inc.xlsx", io.BytesIO(out.getvalue()), XLSX)}).json()
    assert analysis["analysis"]["rules_profile"]["id"] == "incidents"
    anomalies = client.get(f"/api/v1/analyses/{analysis['analysis']['id']}/anomalies").json()
    profile = next(a for a in anomalies if a["row_index"] is not None
                   and (a.get("extra") or {}).get("rule_id") == "clos_sans_date")
    excel = next(a for a in anomalies if a["category"] == "excel_error" and a["row_index"] is not None)
    assert profile["row_index"] == excel["row_index"] == 3
    assert profile["extra"]["excel_row"] == excel["extra"]["excel_row"] == 9
    assert profile["extra"]["excel_column"] == "C"
    assert profile["explanation"].startswith("Ligne Excel 9 — ")
