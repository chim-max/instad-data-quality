"""Phase 2 detectors — coherence, IQR, Isolation Forest, decisions, report."""

from __future__ import annotations

from pathlib import Path

import pandas as pd


def test_coherence_flags_impossible_age(client, tmp_path):
    df = pd.DataFrame(
        {
            "identifiant": ["A", "B", "C"],
            "age": [25, 200, 30],
            "statut": ["Actif", "Étudiant", "Actif"],
            "revenu": [1000, 2000, -50],
            "taille_menage": [3, 0, 4],
        }
    )
    path = tmp_path / "coherence.csv"
    df.to_csv(path, index=False)
    with path.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("coherence.csv", handle, "text/csv")},
        )
    assert response.status_code == 201, response.text
    analysis = response.json()["analysis"]
    cats = {a["category"] for a in analysis["anomalies"]}
    assert "incoherence" in cats
    assert "coherence_summary" in cats
    assert analysis["score"]["notes"]["coherence_status"] == "active"
    assert analysis["score"]["coherence"] < 20


def test_outliers_iqr_and_iforest(client, tmp_path):
    # Mostly normal values + clear outliers
    ages = [20 + (i % 10) for i in range(40)] + [120, 130, 140]
    revenus = [100_000 + i * 100 for i in range(40)] + [5_000_000, 6_000_000, 7_000_000]
    df = pd.DataFrame(
        {
            "identifiant": [f"ID-{i}" for i in range(len(ages))],
            "age": ages,
            "revenu": revenus,
        }
    )
    path = tmp_path / "outliers.csv"
    df.to_csv(path, index=False)
    with path.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("outliers.csv", handle, "text/csv")},
        )
    assert response.status_code == 201, response.text
    analysis = response.json()["analysis"]
    cats = {a["category"] for a in analysis["anomalies"]}
    assert "outlier_iqr" in cats or "outlier_iforest" in cats
    assert analysis["score"]["notes"]["outliers_status"] == "active"


def test_decision_and_corrected_export(client, sample_csv, tmp_data_dirs):
    with sample_csv.open("rb") as handle:
        created = client.post(
            "/api/v1/analyses",
            files={"file": ("mini_collecte.csv", handle, "text/csv")},
        )
    analysis = created.json()["analysis"]
    analysis_id = analysis["id"]
    # Pick a row-level missing anomaly
    detail = next(
        a
        for a in analysis["anomalies"]
        if a["category"] == "missing" and a["row_index"] is not None and a["column_name"]
    )
    decision = client.post(
        f"/api/v1/analyses/{analysis_id}/decisions",
        json={
            "anomaly_id": detail["id"],
            "decision": "approve",
            "corrected_value": "INCONNU",
            "decided_by": "testeur",
        },
    )
    assert decision.status_code == 201, decision.text
    listing = client.get(f"/api/v1/analyses/{analysis_id}/decisions")
    assert listing.status_code == 200
    assert len(listing.json()) == 1

    applied = client.post(f"/api/v1/analyses/{analysis_id}/corrections/apply")
    assert applied.status_code == 200, applied.text
    export_name = applied.json()["filename"]
    export_path = Path(tmp_data_dirs.exports_dir) / export_name
    assert export_path.exists()

    # Original still intact
    integrity = client.get(f"/api/v1/analyses/{analysis_id}/integrity")
    assert integrity.json()["original_preserved"] is True


def test_report_html(client, sample_csv):
    with sample_csv.open("rb") as handle:
        created = client.post(
            "/api/v1/analyses",
            files={"file": ("mini_collecte.csv", handle, "text/csv")},
        )
    analysis_id = created.json()["analysis"]["id"]
    report = client.get(f"/api/v1/analyses/{analysis_id}/report?format=html")
    assert report.status_code == 200
    assert "text/html" in report.headers.get("content-type", "")
    assert b"INSTAD" in report.content
