"""Profil de règles « Cybersécurité » : activation, règles métier, formats, rapport, recomptage."""

from __future__ import annotations

import pandas as pd
import pytest

from app.rules.profiles import ActiveProfile, get_profile, resolve_profile
from app.services.profile_rules_service import ProfileRulesService

CLEAN = {
    "event_id": "EVT{:04d}",
    "event_time": "2026-03-01T10:00:00Z",
    "ingest_time": "2026-03-01T10:00:05Z",
    "resolved_time": "2026-03-01T12:00:00Z",
    "status": "CLOSED",
    "severity": "MEDIUM",
    "cvss_score": 5.0,
    "cve_id": "CVE-2024-12345",
    "file_sha256": "a" * 64,
    "auth_result": "FAILURE",
    "failed_attempts": 3,
    "action": "ALLOW",
    "bytes_out": 2048,
    "src_ip": "10.0.0.5",
    "dest_ip": "192.168.1.10",
    "protocol": "TCP",
    "dest_port": 443,
    "duration_s": 12.5,
    "country_src": "DJ",
    "notes": "",
}

# Ligne plantée → (règle / contrôle attendu, modifications).
PLANTED: dict[int, tuple[str, dict]] = {
    1: ("ingestion_avant_evenement", {"ingest_time": "2026-03-01T09:59:00Z"}),
    2: ("resolution_avant_evenement", {"resolved_time": "2026-03-01T09:00:00Z"}),
    3: ("clos_sans_resolution", {"resolved_time": ""}),
    4: ("severite_haute_cvss_faible", {"severity": "CRITICAL", "cvss_score": 2.1}),
    5: ("severite_basse_cvss_eleve", {"severity": "LOW", "cvss_score": 9.3}),
    6: ("succes_apres_echecs", {"auth_result": "SUCCESS", "failed_attempts": 57}),
    7: ("refus_avec_trafic_sortant", {"action": "DENY", "bytes_out": 52_000_000}),
    8: ("destination_hors_reseau_prive", {"dest_ip": "8.8.8.8"}),
    9: ("icmp_avec_port", {"protocol": "ICMP", "dest_port": 80}),
    10: ("adresse_ip", {"src_ip": "300.1.2.3"}),
    11: ("port", {"dest_port": 70000}),
    12: ("cve", {"cve_id": "CVE-24-1"}),
    13: ("sha256", {"file_sha256": "abc123"}),
    14: ("cvss", {"cvss_score": 11.5}),
    15: ("severite", {"severity": "URGENT"}),
    16: ("non_negatif", {"duration_s": -3.5}),
    17: ("pays_iso", {"country_src": "XX"}),
    18: ("formule", {"notes": '=HYPERLINK("http://x")'}),
    19: ("severite", {"severity": "LOW "}),  # espace final : signalé, pas retiré
    23: ("pays_iso", {"country_src": "Djibouti"}),
    24: ("formule", {"notes": "@SUM(1+1)"}),
    26: ("tentatives_echouees_elevees", {"failed_attempts": 250}),  # auth_result FAILURE
}


def cyber_frame(n: int = 30) -> pd.DataFrame:
    rows = []
    for i in range(n):
        row = {k: (v.format(i) if k == "event_id" else v) for k, v in CLEAN.items()}
        if i in PLANTED:
            row.update(PLANTED[i][1])
        rows.append(row)
    # ICMP sans port (ligne propre) : ne doit pas être signalé.
    rows[20].update({"protocol": "ICMP", "dest_port": ""})
    # IPv6 valide en source : accepté.
    rows[21].update({"src_ip": "2001:db8::1"})
    # Incident ouvert sans date de résolution, note « - » et nombre négatif en texte : légitimes.
    rows[22].update({"status": "OPEN", "resolved_time": "", "notes": "-"})
    rows[25].update({"notes": "-12"})
    return pd.DataFrame(rows)


def _upload(client, tmp_path, df: pd.DataFrame, name: str = "journaux.csv", **form):
    path = tmp_path / name
    df.to_csv(path, index=False)
    with path.open("rb") as handle:
        return client.post(
            "/api/v1/analyses", files={"file": (name, handle, "text/csv")}, data=form or None
        )


def test_each_planted_case_is_found_and_clean_rows_are_not():
    df = cyber_frame()
    profile = get_profile("cyber")
    results = ProfileRulesService().evaluate(df, profile)
    by_rule: dict[str, set[int]] = {}
    for r in results:  # un contrôle de format peut porter sur plusieurs colonnes
        by_rule.setdefault(r.rule["id"], set()).update(r.rows)
    flagged: set[int] = set()
    for row, (rule_id, _) in PLANTED.items():
        assert row in by_rule[rule_id], f"{rule_id} : ligne {row} non détectée"
    for r in results:
        assert r.skipped is None
        flagged.update(r.rows)
    assert flagged == set(PLANTED), f"faux positifs : {sorted(flagged - set(PLANTED))}"


def test_activation_by_columns_and_choice():
    assert resolve_profile(cyber_frame().columns).profile.id == "cyber"
    assert resolve_profile(["identifiant", "age", "revenu", "status"]) is None
    assert resolve_profile(cyber_frame().columns, "aucun") is None
    forced = resolve_profile(["a", "b"], "cyber")
    assert forced.mode == "choisi" and forced.matched == []
    with pytest.raises(ValueError):
        resolve_profile(["a"], "inconnu")


def test_missing_columns_skip_rules_instead_of_failing():
    df = cyber_frame().drop(columns=["auth_result", "failed_attempts"])
    found = ProfileRulesService().detect_all(df, ActiveProfile(get_profile("cyber"), "choisi"))
    summary = next(a for a in found if a.category == "profile_summary")
    skipped = {r["id"]: r["skipped"] for r in summary.extra["rules"]}
    assert "auth_result" in skipped["succes_apres_echecs"]


def test_upload_auto_activates_profile_and_reports_it(client, tmp_path):
    response = _upload(client, tmp_path, cyber_frame())
    assert response.status_code == 201, response.text
    analysis = response.json()["analysis"]
    assert analysis["rules_profile"]["id"] == "cyber"
    assert analysis["rules_profile"]["mode"] == "auto"
    assert analysis["rules_profile"]["rules_broken"] == 10

    cards = [a for a in analysis["anomalies"] if a["row_index"] is None]
    rules = {a["extra"]["rule_id"] for a in cards if a["category"] == "rule_violation"}
    assert len(rules) == 10
    formats = {a["column_name"] for a in cards if a["category"] == "invalid_domain"}
    assert formats == {
        "src_ip", "dest_port", "cve_id", "file_sha256", "cvss_score", "severity",
        "duration_s", "country_src", "notes",
    }
    formule = next(a for a in cards if a["category"] == "invalid_domain" and a["column_name"] == "notes")
    assert "Formule suspecte" in formule["explanation"]
    # Valeurs manquantes : notes facultative, resolved_time requise seulement si CLOSED.
    missing = {a["column_name"]: a for a in cards if a["category"] == "missing"}
    assert "notes" not in missing
    assert missing["resolved_time"]["extra"]["row_indices"] == [3]
    # Une carte de cellule par cas planté, avec la valeur en cause.
    cell = next(a for a in analysis["anomalies"] if a["row_index"] == 11 and a["column_name"] == "dest_port")
    assert cell["current_value"] == "70000"
    # Score : formats dans la validité, règles enfreintes dans la cohérence.
    assert analysis["score"]["notes"]["validity_status"] == "active"
    assert "Cybersécurité" in analysis["score"]["notes"]["coherence"]
    assert "Cellules vides légitimes du profil « Cybersécurité" in analysis["score"]["notes"]["completeness"]

    html = client.get(f"/api/v1/analyses/{analysis['id']}/report", params={"format": "html"})
    assert html.status_code == 200
    assert "Profil de règles" in html.text and "Cybersécurité" in html.text


def test_profile_choice_at_upload(client, tmp_path):
    none = _upload(client, tmp_path, cyber_frame(), rules_profile="aucun").json()["analysis"]
    assert none["rules_profile"] is None
    assert not any(a["category"] in {"rule_violation", "profile_summary"} for a in none["anomalies"])

    other = pd.DataFrame({"identifiant": ["A", "B"], "dest_port": [80, 99999]})
    forced = _upload(client, tmp_path, other, "autre.csv", rules_profile="cyber").json()["analysis"]
    assert forced["rules_profile"]["mode"] == "choisi"
    assert any(a["category"] == "invalid_domain" and a["column_name"] == "dest_port" for a in forced["anomalies"])

    bad = _upload(client, tmp_path, other, "autre.csv", rules_profile="inconnu")
    assert bad.status_code == 422


def test_other_files_are_unchanged(client, tmp_path):
    df = pd.DataFrame(
        {"identifiant": ["A", "B", "C"], "age": [25, 200, 30], "status": ["CLOSED", "OPEN", "x"]}
    )
    analysis = _upload(client, tmp_path, df, "enquete.csv").json()["analysis"]
    assert analysis["rules_profile"] is None
    assert not any(a["category"] in {"rule_violation", "profile_summary"} for a in analysis["anomalies"])
    assert "profil" not in analysis["score"]["notes"]["coherence"]
    assert "profil" not in analysis["score"]["notes"]["completeness"]
    assert "profil" not in analysis["score"]["notes"]["validity"]
    profiles = client.get("/api/v1/analyses/rules-profiles").json()
    assert [p["id"] for p in profiles] == ["cyber", "fournisseurs", "incidents", "vulnerabilites"]


def test_correction_is_recounted_on_working_copy(client, tmp_path):
    analysis = _upload(client, tmp_path, cyber_frame()).json()["analysis"]
    cell = next(
        a for a in analysis["anomalies"]
        if a["category"] == "invalid_domain" and a["column_name"] == "dest_port" and a["row_index"] == 11
    )
    response = client.post(
        f"/api/v1/analyses/{analysis['id']}/decisions",
        json={"anomaly_id": cell["id"], "decision": "approve", "corrected_value": "8443"},
    )
    assert response.status_code == 201, response.text
    detail = client.get(f"/api/v1/analyses/{analysis['id']}").json()
    # La carte « colonne » du port n'a plus rien à signaler : elle disparaît.
    assert not any(
        a["category"] == "invalid_domain" and a["column_name"] == "dest_port" and a["row_index"] is None
        for a in detail["anomalies"]
    )
    assert detail["rules_profile"]["id"] == "cyber"
    score = client.get(f"/api/v1/analyses/{analysis['id']}/score").json()
    assert score["current"]["validity"] >= score["initial"]["validity"]


def test_missing_exemptions_follow_the_profile():
    df = cyber_frame()
    service = ProfileRulesService()
    exempt = service.missing_exempt(df, ActiveProfile(get_profile("cyber"), "auto"))
    assert bool(exempt["notes"].all())
    assert not exempt["resolved_time"][3] and exempt["resolved_time"][22]  # CLOSED / OPEN
    assert service.missing_exempt(df, None) == {}
    # Sans la colonne de condition, resolved_time redevient requise partout.
    assert "resolved_time" not in service.missing_exempt(
        df.drop(columns=["status"]), ActiveProfile(get_profile("cyber"), "choisi")
    )


def test_completeness_ignores_legitimate_empties():
    df = cyber_frame()
    service = ProfileRulesService()
    from app.core.config import get_settings
    from app.services.profiling_service import ProfilingService

    raw = ProfilingService(get_settings()).profile(df.replace("", None))
    adjusted = service.completeness_profile(raw, df.replace("", None), ActiveProfile(get_profile("cyber"), "auto"))
    assert raw.missing_by_column["notes"] > 0 and adjusted.missing_by_column["notes"] == 0
    # resolved_time : vide ligne 3 (CLOSED, compté) et ligne 22 (OPEN, non compté).
    assert raw.missing_by_column["resolved_time"] == 2 and adjusted.missing_by_column["resolved_time"] == 1
    assert raw.missing_by_column["dest_port"] == adjusted.missing_by_column["dest_port"] == 1
    assert service.completeness_profile(raw, df, None) is raw
