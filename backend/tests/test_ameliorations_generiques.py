"""Améliorations générales : vocabulaire des profils, statut / règlement (profil fournisseurs).

Données 100 % fictives construites dans les tests (aucun classeur réel, aucun fichier de vérité).
"""

from __future__ import annotations

import pandas as pd
import pytest

from app.rules.profiles import get_profile, resolve_profile
from app.services.profile_rules_service import ProfileRulesService

SERVICE = ProfileRulesService()


def _results(df: pd.DataFrame, profile_id: str) -> dict[str, object]:
    return {str(r.rule["id"]): r for r in SERVICE.evaluate(df, get_profile(profile_id))}


# ---------------------------------------------------------------------------- 1. vocabulaire


def test_finance_vocabulary_activates_the_suppliers_profile():
    columns = ["Fournisseur", "N° pièce", "Date pièce", "Date d'échéance", "Montant TTC (DJF)", "Réglé (DJF)",
               "Solde (DJF)", "Date de règlement", "Mode de règlement", "Statut"]
    active = resolve_profile(columns)
    assert active is not None and active.profile.id == "fournisseurs"
    cmap = active.profile.concept_map(columns)
    assert cmap["date_facture"] == "Date pièce" and cmap["montant_paye"] == "Réglé (DJF)"
    assert cmap["ecart"] == "Solde (DJF)" and cmap["statut"] == "Statut"
    assert cmap["date_paiement"] == "Date de règlement"


def test_security_vocabulary_activates_the_incidents_profile():
    columns = ["N° ticket", "Date d'ouverture", "Date de résolution", "État", "Priorité", "Score CVSS", "IP source"]
    active = resolve_profile(columns)
    assert active is not None and active.profile.id == "incidents"
    cmap = active.profile.concept_map(columns)
    assert cmap["identifiant"] == "N° ticket" and cmap["gravite"] == "Priorité"


@pytest.mark.parametrize(
    "columns",
    [["MOIS", "SOLDE A PAYER (DJF)"], ["SITE", "NB ALERTES"], ["SITE", "NB TICKETS", "NB CRITIQUES"],
     ["MOIS", "NB INCIDENTS", "NB CRITIQUES"], ["FOURNISSEUR", "NB FACTURES", "TOTAL FACTURE", "TOTAL PAYE", "RESTE"]],
)
def test_recap_columns_still_activate_no_profile(columns):
    assert resolve_profile(columns) is None


def test_loose_le_synonyms_are_gone():
    # « payé le » / « réglé le » ne gardaient qu'un mot (« le » est un mot vide).
    assert get_profile("fournisseurs").concept_map(["SOLDE A PAYER (DJF)"]) in ({}, {"ecart": "SOLDE A PAYER (DJF)"})
    assert "date_paiement" not in get_profile("fournisseurs").concept_map(["Réglé (DJF)", "Montant payé"])
    assert "date_detection" not in get_profile("incidents").concept_map(["Détecté par"])
    for profile_id in ("fournisseurs", "incidents"):
        for synonyms in get_profile(profile_id).concepts.values():
            assert not any(s.endswith(" le") for s in synonyms)


def test_generic_words_are_not_synonyms():
    incidents = get_profile("incidents").concept_map(["Niveau", "Date de fin"])
    assert incidents == {}


def test_repo_samples_activate_no_profile(sample_csv):
    df = pd.read_csv(sample_csv, nrows=5)
    assert resolve_profile(df.columns) is None


# ---------------------------------------------------------------------------- 5. statut / règlement


def _piece(i: int, statut: str, paid, invoiced=1000.0) -> dict:
    return {"Fournisseur": f"FOURNISSEUR {i}", "Date pièce": "2026-03-01", "Date d'échéance": "2026-03-31",
            "Montant TTC": invoiced, "Réglé": paid, "Solde": None, "Statut": statut}


def test_status_vs_payment_true_and_false():
    rows = [
        _piece(0, "Soldée", 1000.0),  # correct
        _piece(1, "Soldée", 900.0),  # soldée, payé < facturé
        _piece(2, "soldee", 999.995),  # tolérance 0,01 : correct
        _piece(3, "Ouverte", None),  # correct
        _piece(4, "Ouverte", 0),  # correct
        _piece(5, "Ouverte", 250.0),  # ouverte mais un paiement
        _piece(6, "Partielle", 400.0),  # correct
        _piece(7, "Partielle", 1000.0),  # partielle mais tout payé
        _piece(8, "Partielle", 0),  # partielle mais rien payé
        _piece(9, "Litige", 300.0),  # mot inconnu : aucune règle
        _piece(10, "Soldée", None),  # montant manquant : ligne ignorée
        _piece(11, "Partielle", "à voir"),  # texte : ligne ignorée
    ]
    res = _results(pd.DataFrame(rows), "fournisseurs")
    assert res["soldee_non_payee"].rows == [1]
    assert res["ouverte_avec_paiement"].rows == [5]
    assert res["partielle_incoherente"].rows == [7, 8]


def test_status_rule_skipped_without_a_status_column():
    df = pd.DataFrame([_piece(i, "Soldée", 900.0) for i in range(4)]).drop(columns=["Statut"])
    res = _results(df, "fournisseurs")
    assert res["soldee_non_payee"].skipped == "colonne(s) absente(s) : statut"


def test_status_cards_are_to_verify_with_the_credit_note_hint():
    rows = [_piece(i, "Soldée", 1000.0) for i in range(5)] + [_piece(5, "Soldée", 900.0)]
    df = pd.DataFrame(rows)
    cards = [c for c in SERVICE.detect_all(df, resolve_profile(df.columns))
             if c.row_index is not None and c.extra["rule_id"] == "soldee_non_payee"]
    assert len(cards) == 1 and cards[0].severity == "to_verify"
    assert "avoir ou un escompte" in cards[0].explanation and cards[0].explanation.endswith("À vérifier.")


# ---------------------------------------------------------------------------- 2 à 4 : contrôles Excel

import io  # noqa: E402

import openpyxl  # noqa: E402

from app.services import excel_audit_service as audit  # noqa: E402
from app.services.excel_values_service import _one_edit, compact  # noqa: E402
from app.services.structure_service import iter_scans  # noqa: E402


def _findings(columns: list[str], rows: list[list], sheet: str = "feuille") -> list[dict]:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    ws.append(columns)
    for r in rows:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    data = out.getvalue()
    scan = next(iter_scans(data, 1000, 60, only={sheet}))
    return audit.audit_sheet(scan, scan.guess)["findings"]


def _kinds(findings, kind):
    return [(f["excel_row"], f.get("value")) for f in findings if f["kind"] == kind]


def test_variant_ignores_spaces_and_punctuation_inside_a_name():
    names = ["N.Omar"] * 5 + ["A.Hassan"] * 5 + ["N. Omar"]
    rows = [[f"T-{k:03d}", n] for k, n in enumerate(names)]
    found = _findings(["Ticket", "Analyste"], rows)
    assert _kinds(found, "variante_ecriture") == [(12, "N. Omar")]
    reason = next(f["reason"] for f in found if f["kind"] == "variante_ecriture")
    assert "ponctuation à l'intérieur" in reason


def test_unique_codes_differing_by_punctuation_are_not_variants():
    rows = [[f"FAC-{k:03d}" if k % 2 else f"FAC{k:03d}", 100 + k] for k in range(12)]
    rows.append(["FAC001", 50])  # « FAC-001 » existe une fois : égalité, pas de forme plus fréquente
    assert _kinds(_findings(["Référence", "Quantité"], rows), "variante_ecriture") == []


def test_repeated_whole_amounts_are_not_duplicates_but_identifiers_are():
    rows = [[f"P-{k:03d}", 1000 + 25 * k, 1000 + 25 * k] for k in range(12)]
    rows.append(["P-001", 1025, 1025])  # même n° de pièce, mêmes montants
    found = _findings(["N° pièce", "Montant TTC (DJF)", "Réglé (DJF)"], rows)
    dup_columns = {f["column"] for f in found if f["kind"] == "valeur_en_double"}
    assert "N° pièce" in dup_columns
    assert not dup_columns & {"Montant TTC (DJF)", "Réglé (DJF)"}


def test_identifier_word_wins_over_amount_word():
    rows = [[1000 + k, f"Article {k}"] for k in range(12)] + [[1003, "Article 99"]]
    found = _findings(["N° montant", "Libellé"], rows)
    assert {f["column"] for f in found if f["kind"] == "valeur_en_double"} == {"N° montant"}


def test_one_edit_distance():
    assert _one_edit(compact("FOURNISSEUR KAPA"), compact("FOURNISSEUR KAPPA"))  # lettre retirée
    assert _one_edit("dupont", "dupond") and _one_edit("abcdef", "abdcef")  # remplacée ; voisines échangées
    assert not _one_edit("martin", "marlon") and not _one_edit("abc", "abc")


def _typo_rows(values: list[str]) -> list[list]:
    return [[f"P-{k:03d}", v, 100 + k] for k, v in enumerate(values)]


def test_typo_found_in_a_category_column():
    values = ["FOURNISSEUR KAPPA"] * 6 + ["FOURNISSEUR DELTA"] * 6 + ["FOURNISSEUR KAPA"]
    found = _findings(["N° pièce", "Fournisseur", "Montant"], _typo_rows(values))
    assert _kinds(found, "faute_probable") == [(14, "FOURNISSEUR KAPA")]
    card = next(f for f in found if f["kind"] == "faute_probable")
    assert "« FOURNISSEUR KAPPA » (6 fois) à une lettre près" in card["reason"]
    assert audit.KIND_CATEGORY["faute_probable"] == audit.SPELLING_VARIANT
    assert "faute_probable" not in audit.CERTAIN_KINDS


@pytest.mark.parametrize(
    ("values", "why"),
    [
        (["SERVEUR-01"] * 6 + ["SERVEUR-02"] * 6 + ["SERVEUR-03"], "chiffres"),
        (["ALPHA"] * 6 + ["DELTA"] * 6 + ["ALPHB"], "moins de 6 lettres"),
        (["FOURNISSEUR KAPPA"] * 9 + ["FOURNISSEUR DELTA"] * 6 + ["FOURNISSEUR KAPA"] * 3, "pas rare (3 fois)"),
        (["FOURNISSEUR KAPPA"] * 3 + ["FOURNISSEUR DELTA"] * 9 + ["FOURNISSEUR KAPA"] * 2, "moins de 3 fois plus"),
        ([f"FOURNISSEUR {chr(65 + k)}X" for k in range(21)] + ["FOURNISSEUR KAPPA"] * 3 + ["FOURNISSEUR KAPA"],
         "trop de valeurs distinctes"),
        (["MARTINE"] * 6 + ["MARTINS"] * 6 + ["MARTIN"], "proche de deux valeurs : ambigu"),
        (["Fournisseur Kappa"] * 6 + ["FOURNISSEUR DELTA"] * 6 + ["FOURNISSEUR KAPPA"], "casse : variante, pas faute"),
    ],
)
def test_typo_not_flagged(values, why):
    found = _findings(["N° pièce", "Fournisseur", "Montant"], _typo_rows(values))
    assert _kinds(found, "faute_probable") == [], why
