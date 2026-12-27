"""Décisions partagées entre la page de résultats et la page Validation.

Les deux pages lisent les mêmes données du backend : statut de chaque anomalie
(GET /anomalies) et compteurs par cas (GET /changes → « cases »). Pour chaque décision
(valider, rejeter, ignorer) : le statut est relu identique, le nombre de cas en attente
baisse de un ; l'annulation remet le cas en attente et le compteur remonte.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest


@pytest.fixture()
def shared_csv(tmp_path) -> Path:
    rng = np.random.default_rng(7)
    n = 40
    df = pd.DataFrame(
        {
            "identifiant": [f"DJ-{i:04d}" for i in range(n)],
            "region": rng.choice(["Djibouti", "Arta", "Obock"], n),
            "age": rng.integers(20, 60, n).astype(float),
            "revenu": rng.integers(40000, 90000, n).astype(float),
        }
    )
    # Cellules manquantes isolées : un cas = une seule anomalie.
    df.loc[[3, 8, 15, 22], "region"] = None
    df.loc[[4, 9], "age"] = None
    path = tmp_path / "partage.csv"
    df.to_csv(path, index=False)
    return path


def _create(client, path: Path) -> str:
    with path.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("partage.csv", handle, "text/csv")},
            data={"id_column": "identifiant"},
        )
    assert response.status_code == 201, response.text
    return response.json()["analysis"]["id"]


def _anomalies(client, analysis_id: str) -> dict[str, dict]:
    return {a["id"]: a for a in client.get(f"/api/v1/analyses/{analysis_id}/anomalies").json()}


def _cases(client, analysis_id: str) -> dict[str, int]:
    response = client.get(f"/api/v1/analyses/{analysis_id}/changes")
    assert response.status_code == 200, response.text
    return response.json()["cases"]


def _single_cell_cases(anomalies: dict[str, dict]) -> list[dict]:
    """Anomalies de cellule en attente, seules dans leur cas (aucun autre détecteur)."""
    return [
        a
        for a in anomalies.values()
        if a["row_index"] is not None
        and a["column_name"]
        and a["status"] == "pending"
        and not a["case_detectors"]
    ]


DECISIONS = [
    # (verbe, corps, statut attendu, groupe attendu dans les compteurs)
    ("approve", {"comment": "Valeur vérifiée sur le questionnaire papier."}, "value_confirmed", "resolved"),
    ("approve", {"corrected_value": "Arta", "comment": "Corrigé d'après le questionnaire."}, "resolved_by_correction", "resolved"),
    ("reject", {"comment": "Faux positif : valeur légitime."}, "rejected", "rejected"),
    ("ignore", {}, "ignored", "ignored"),
]


@pytest.mark.parametrize(("verb", "body", "expected_status", "group"), DECISIONS)
def test_decision_shared_then_undo(client, shared_csv, verb, body, expected_status, group):
    analysis_id = _create(client, shared_csv)
    anomalies = _anomalies(client, analysis_id)
    candidates = _single_cell_cases(anomalies)
    if "corrected_value" in body:
        candidates = [a for a in candidates if a["column_name"] == "region"]
    target = candidates[0]
    before = _cases(client, analysis_id)

    response = client.post(
        f"/api/v1/analyses/{analysis_id}/decisions",
        json={"anomaly_id": target["id"], "decision": verb, "decided_by": "agent_test", **body},
    )
    assert response.status_code == 201, response.text

    # Même statut relu par la liste (page Validation) que celui affiché par la page de résultats.
    after_anomalies = _anomalies(client, analysis_id)
    decided = after_anomalies[target["id"]]
    assert decided["status"] == expected_status
    assert decided["decided_by"] == "agent_test"
    assert decided["decided_at"] is not None
    if body.get("comment"):
        assert decided["decision_comment"] == body["comment"]
    if "corrected_value" in body:
        assert decided["decided_value"] == "Arta"
    # Aucune autre anomalie n'a été fermée en silence.
    others_closed = [
        a for a_id, a in after_anomalies.items() if a_id != target["id"] and a["status"] != anomalies[a_id]["status"]
    ]
    assert others_closed == []

    after = _cases(client, analysis_id)
    assert after["pending"] == before["pending"] - 1
    assert after[group] == before[group] + 1
    assert after["treated"] == before["treated"] + 1

    # Annuler la décision : de nouveau en attente, compteurs revenus.
    undo = client.delete(f"/api/v1/analyses/{analysis_id}/decisions/{target['id']}")
    assert undo.status_code == 200, undo.text
    reopened = _anomalies(client, analysis_id)[target["id"]]
    assert reopened["status"] == "pending"
    assert reopened["decided_at"] is None and reopened["decision_comment"] is None
    assert _cases(client, analysis_id) == before


def test_reject_requires_justification(client, shared_csv):
    analysis_id = _create(client, shared_csv)
    target = _single_cell_cases(_anomalies(client, analysis_id))[0]
    before = _cases(client, analysis_id)
    response = client.post(
        f"/api/v1/analyses/{analysis_id}/decisions",
        json={"anomaly_id": target["id"], "decision": "reject"},
    )
    assert response.status_code == 400
    assert _cases(client, analysis_id) == before


def test_column_card_stays_pending_until_decided(client, shared_csv):
    analysis_id = _create(client, shared_csv)
    anomalies = _anomalies(client, analysis_id)
    card = next(
        a for a in anomalies.values() if a["row_index"] is None and a["column_name"] == "region" and a["category"] == "missing"
    )
    cell = next(
        a for a in _single_cell_cases(anomalies) if a["column_name"] == "region" and a["category"] == "missing"
    )
    client.post(
        f"/api/v1/analyses/{analysis_id}/decisions",
        json={"anomaly_id": cell["id"], "decision": "ignore"},
    )
    assert _anomalies(client, analysis_id)[card["id"]]["status"] == "pending"


def test_case_counts_cover_every_listed_anomaly(client, shared_csv):
    analysis_id = _create(client, shared_csv)
    anomalies = _anomalies(client, analysis_id)
    # Cartes de synthèse (« …_summary ») : une information, pas un cas (ni dans D, ni dans F).
    cases = {a["case_id"] or f"card:{a['id']}" for a in anomalies.values() if not a["category"].endswith("_summary")}
    counts = _cases(client, analysis_id)
    assert counts["total"] == len(cases)
    assert counts["pending"] == counts["total"] and counts["treated"] == 0
