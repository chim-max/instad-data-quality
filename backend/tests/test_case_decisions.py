"""Décisions par cas : une même cellule signalée par plusieurs détecteurs.

Jeu de test : ligne 5 âge = 999 → Incohérence (erreur certaine) + Atypique IQR (à vérifier)
+ Isolation Forest (anomalie de ligne). Ligne 6 âge = 150 → Incohérence + IQR.
Lignes 10 et 11 identiques (doublon) avec une région manquante.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.core.security import sha256_file


@pytest.fixture()
def case_csv(tmp_path) -> Path:
    rng = np.random.default_rng(3)
    n = 40
    df = pd.DataFrame(
        {
            "identifiant": [f"DJ-{i:04d}" for i in range(n)],
            "region": rng.choice(["Djibouti", "Arta", "Obock"], n),
            "age": rng.integers(20, 60, n),
            "revenu": rng.integers(40000, 90000, n),
            "taille_menage": rng.integers(2, 8, n),
        }
    )
    df.loc[5, "age"] = 999
    df.loc[6, "age"] = 150
    df.loc[11] = df.loc[10]
    df.loc[[10, 11], "region"] = None
    path = tmp_path / "cas.csv"
    df.to_csv(path, index=False)
    return path


def _create(client, path: Path) -> dict:
    with path.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("cas.csv", handle, "text/csv")},
            data={"id_column": "identifiant"},
        )
    assert response.status_code == 201, response.text
    return response.json()["analysis"]


def _all(client, analysis_id: str) -> list[dict]:
    return client.get(f"/api/v1/analyses/{analysis_id}/anomalies").json()


def _cell(anomalies: list[dict], row: int, column: str | None, category: str) -> dict:
    return next(
        a
        for a in anomalies
        if a["row_index"] == row and a["column_name"] == column and a["category"] == category
    )


def _decide(client, analysis_id: str, anomaly_id: str, decision: str, **extra):
    return client.post(
        f"/api/v1/analyses/{analysis_id}/decisions",
        json={"anomaly_id": anomaly_id, "decision": decision, **extra},
    )


def _statuses(client, analysis_id: str) -> dict[str, str]:
    return {a["id"]: a["status"] for a in _all(client, analysis_id)}


def test_case_payload_lists_other_detectors(client, case_csv):
    analysis = _create(client, case_csv)
    anomalies = _all(client, analysis["id"])
    incoherence = _cell(anomalies, 5, "age", "incoherence")
    assert incoherence["case_id"] == "5:age"
    assert {d["category"] for d in incoherence["case_detectors"]} == {"outlier_iqr"}
    assert {d["category"] for d in incoherence["row_detectors"]} == {"outlier_iforest"}
    iforest = _cell(anomalies, 5, None, "outlier_iforest")
    assert iforest["case_id"] == "5:*"


def test_validate_with_value_closes_siblings_and_redetects(client, case_csv, tmp_data_dirs):
    analysis = _create(client, case_csv)
    aid = analysis["id"]
    anomalies = _all(client, aid)
    incoherence = _cell(anomalies, 5, "age", "incoherence")
    iqr = _cell(anomalies, 5, "age", "outlier_iqr")
    iforest = _cell(anomalies, 5, None, "outlier_iforest")

    response = _decide(client, aid, incoherence["id"], "approve", corrected_value="45")
    assert response.status_code == 201, response.text
    after = _all(client, aid)
    statuses = {a["id"]: a["status"] for a in after}
    assert statuses[incoherence["id"]] == "resolved_by_correction"
    assert statuses[iqr["id"]] == "resolved_by_correction"
    # « Résolu via : Incohérence » pour l'IQR
    assert _cell(after, 5, "age", "outlier_iqr")["resolved_via"] == "Incohérence"
    # Anomalie de ligne réévaluée (plus jamais simplement « en attente »)
    assert statuses[iforest["id"]] in {"to_reevaluate", "resolved_by_correction"}
    # 45 est un âge normal : aucune nouvelle anomalie sur la cellule
    assert [a for a in after if a["row_index"] == 5 and a["column_name"] == "age" and a["status"] == "pending"] == []

    # Ligne 6 : 150 → 130, toujours impossible → nouvelle Incohérence « en attente » sur 130
    inc6 = _cell(anomalies, 6, "age", "incoherence")
    assert _decide(client, aid, inc6["id"], "approve", corrected_value="130").status_code == 201
    after = _all(client, aid)
    fresh = [
        a
        for a in after
        if a["row_index"] == 6 and a["column_name"] == "age" and a["status"] == "pending"
    ]
    assert {a["category"] for a in fresh} >= {"incoherence"}
    assert all(a["current_value"] == "130" and a["extra"]["redetected"] for a in fresh)

    # Journal d'audit : cas, ancienne/nouvelle valeur, détecteurs fermés, nouvelles détections
    log = client.get(f"/api/v1/analyses/{aid}/corrections/log").json()
    entry = next(e for e in log if e["case_id"] == "6:age")
    assert (entry["old_value"], entry["new_value"], entry["kind"]) == ("150", "130", "cell")
    assert "incoherence → resolved_by_correction" in entry["detectors_closed"]
    assert "incoherence" in entry["new_detections"]

    original = next(Path(tmp_data_dirs.originals_dir).iterdir())
    assert sha256_file(original) == analysis["sha256"]


def test_validate_without_change_closes_to_verify_only(client, case_csv):
    analysis = _create(client, case_csv)
    aid = analysis["id"]
    anomalies = _all(client, aid)
    incoherence = _cell(anomalies, 5, "age", "incoherence")
    iqr = _cell(anomalies, 5, "age", "outlier_iqr")

    # La cellule contient une erreur certaine : justification obligatoire
    refused = _decide(client, aid, iqr["id"], "approve")
    assert refused.status_code == 400
    assert "Justification obligatoire" in refused.json()["detail"]

    ok = _decide(client, aid, iqr["id"], "approve", comment="Valeur vérifiée sur la fiche.")
    assert ok.status_code == 201, ok.text
    statuses = _statuses(client, aid)
    assert statuses[iqr["id"]] == "value_confirmed"
    assert statuses[incoherence["id"]] == "pending"  # l'erreur certaine reste ouverte


def test_reject_applies_to_checked_detectors_only(client, case_csv):
    analysis = _create(client, case_csv)
    aid = analysis["id"]
    anomalies = _all(client, aid)
    inc5, iqr5 = _cell(anomalies, 5, "age", "incoherence"), _cell(anomalies, 5, "age", "outlier_iqr")
    inc6, iqr6 = _cell(anomalies, 6, "age", "incoherence"), _cell(anomalies, 6, "age", "outlier_iqr")

    assert _decide(client, aid, inc5["id"], "reject").status_code == 400  # justification obligatoire
    # Case cochée : le rejet s'applique aussi à l'IQR de la même cellule
    assert _decide(client, aid, inc5["id"], "reject", comment="Saisie vérifiée.", also_apply=[iqr5["id"]]).status_code == 201
    # Case décochée : seule l'Incohérence est rejetée
    assert _decide(client, aid, inc6["id"], "reject", comment="Saisie vérifiée.", also_apply=[]).status_code == 201
    statuses = _statuses(client, aid)
    assert (statuses[inc5["id"]], statuses[iqr5["id"]]) == ("rejected", "rejected")
    assert (statuses[inc6["id"]], statuses[iqr6["id"]]) == ("rejected", "pending")


def test_reject_default_skips_certain_errors(client, case_csv):
    analysis = _create(client, case_csv)
    aid = analysis["id"]
    anomalies = _all(client, aid)
    inc5, iqr5 = _cell(anomalies, 5, "age", "incoherence"), _cell(anomalies, 5, "age", "outlier_iqr")
    assert _decide(client, aid, iqr5["id"], "reject", comment="Faux positif.").status_code == 201
    statuses = _statuses(client, aid)
    assert (statuses[iqr5["id"]], statuses[inc5["id"]]) == ("rejected", "pending")


def test_ignore_applies_to_whole_case_without_justification(client, case_csv):
    analysis = _create(client, case_csv)
    aid = analysis["id"]
    anomalies = _all(client, aid)
    inc5, iqr5 = _cell(anomalies, 5, "age", "incoherence"), _cell(anomalies, 5, "age", "outlier_iqr")
    assert _decide(client, aid, iqr5["id"], "ignore").status_code == 201
    statuses = _statuses(client, aid)
    assert (statuses[inc5["id"]], statuses[iqr5["id"]]) == ("ignored", "ignored")
    # L'annulation rouvre tout le cas d'un coup
    assert client.delete(f"/api/v1/analyses/{aid}/decisions/{inc5['id']}").status_code == 200
    statuses = _statuses(client, aid)
    assert (statuses[inc5["id"]], statuses[iqr5["id"]]) == ("pending", "pending")


def test_duplicate_delete_closes_every_anomaly_of_deleted_rows(client, case_csv):
    analysis = _create(client, case_csv)
    aid = analysis["id"]
    anomalies = _all(client, aid)
    missing_kept = _cell(anomalies, 10, "region", "missing")
    missing_deleted = _cell(anomalies, 11, "region", "missing")
    dup_deleted = _cell(anomalies, 11, None, "duplicate")

    assert client.post(f"/api/v1/analyses/{aid}/duplicates/remove").json()["removed"] == 1
    statuses = _statuses(client, aid)
    assert statuses[missing_deleted["id"]] == "resolved_row_deleted"
    assert statuses[dup_deleted["id"]] == "resolved_row_deleted"
    assert statuses[missing_kept["id"]] == "pending"  # la ligne conservée garde son problème

    assert client.post(f"/api/v1/analyses/{aid}/duplicates/undo").status_code == 200
    statuses = _statuses(client, aid)
    assert statuses[missing_deleted["id"]] == "pending"
    assert statuses[dup_deleted["id"]] == "pending"


def test_decision_becomes_obsolete_when_value_changes(client, case_csv):
    analysis = _create(client, case_csv)
    aid = analysis["id"]
    anomalies = _all(client, aid)
    inc6 = _cell(anomalies, 6, "age", "incoherence")
    assert _decide(client, aid, inc6["id"], "approve", corrected_value="130").status_code == 201
    redetected = next(
        a for a in _all(client, aid) if a["row_index"] == 6 and a["category"] == "incoherence" and a["status"] == "pending"
    )
    assert _statuses(client, aid)[inc6["id"]] == "resolved_by_correction"

    # La copie de travail change ensuite (ex. autre correction de la même cellule hors de ce cas)
    from app.database.session import get_db
    from app.models.analysis import Correction

    db = next(client.app.dependency_overrides[get_db]())
    entry = db.query(Correction).filter(Correction.case_id == "6:age", Correction.kind == "cell").one()
    entry.new_value = "35"
    db.add(Correction(analysis_id=aid, kind="undo", decision="test"))  # nouvelle version du journal
    db.commit()
    db.close()

    after = {a["id"]: a for a in _all(client, aid)}
    # La décision prise pour la valeur 130 est obsolète : l'anomalie redevient « en attente »
    assert after[inc6["id"]]["status"] == "pending"
    assert after[inc6["id"]]["stale_decision"] is True
    # L'anomalie détectée sur 130 ne correspond plus à rien : elle n'est plus listée
    assert redetected["id"] not in after


def test_score_endpoint_reflects_decisions(client, case_csv):
    analysis = _create(client, case_csv)
    aid = analysis["id"]
    before = client.get(f"/api/v1/analyses/{aid}/score").json()
    assert before["current"]["total"] == before["initial"]["total"]
    client.post(f"/api/v1/analyses/{aid}/duplicates/remove")
    after = client.get(f"/api/v1/analyses/{aid}/score").json()
    assert after["current"]["uniqueness"] > after["initial"]["uniqueness"]
