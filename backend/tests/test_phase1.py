"""Phase 1 API and service tests."""

from __future__ import annotations

from pathlib import Path

from app.core.security import sha256_file


def test_health(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "INSTAD" in body["app"]


def test_import_csv(client, sample_csv):
    with sample_csv.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("mini_collecte.csv", handle, "text/csv")},
            data={"id_column": "identifiant"},
        )
    assert response.status_code == 201, response.text
    payload = response.json()
    analysis = payload["analysis"]
    assert analysis["row_count"] == 5
    assert analysis["column_count"] == 8
    assert analysis["quality_score"] is not None
    assert analysis["profile"]["duplicate_row_count"] >= 2
    assert any(a["category"] == "missing" for a in analysis["anomalies"])
    assert any(a["category"] == "duplicate" for a in analysis["anomalies"])
    assert len(analysis["preview"]) > 0


def test_import_excel(client, sample_xlsx):
    with sample_xlsx.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={
                "file": (
                    "mini_collecte.xlsx",
                    handle,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
    assert response.status_code == 201, response.text
    assert response.json()["analysis"]["row_count"] == 5


def test_reject_invalid_extension(client, tmp_path):
    bad = tmp_path / "notes.txt"
    bad.write_text("pas un csv", encoding="utf-8")
    with bad.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("notes.txt", handle, "text/plain")},
        )
    # Refus avant toute lecture : 422 avec un code et un message en français.
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "bad_extension"


def test_original_preserved(client, sample_csv, tmp_data_dirs):
    original_bytes = sample_csv.read_bytes()
    with sample_csv.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("mini_collecte.csv", handle, "text/csv")},
        )
    assert response.status_code == 201
    analysis = response.json()["analysis"]
    analysis_id = analysis["id"]
    sha = analysis["sha256"]

    # Find stored original
    stored_files = list(tmp_data_dirs.originals_dir.glob("*"))
    assert len(stored_files) == 1
    stored = stored_files[0]
    assert stored.read_bytes() == original_bytes
    assert sha256_file(stored) == sha

    # Working copy exists separately
    working_files = list(tmp_data_dirs.working_dir.glob("*"))
    assert len(working_files) == 1
    assert working_files[0].resolve() != stored.resolve()

    integrity = client.get(f"/api/v1/analyses/{analysis_id}/integrity")
    assert integrity.status_code == 200
    assert integrity.json()["original_preserved"] is True


def test_detect_missing_and_duplicates(client, sample_csv):
    with sample_csv.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("mini_collecte.csv", handle, "text/csv")},
        )
    analysis_id = response.json()["analysis"]["id"]
    anomalies = client.get(f"/api/v1/analyses/{analysis_id}/anomalies").json()
    categories = {a["category"] for a in anomalies}
    assert "missing" in categories
    assert "duplicate" in categories

    missing_only = client.get(
        f"/api/v1/analyses/{analysis_id}/anomalies",
        params={"category": "missing"},
    ).json()
    assert all(a["category"] == "missing" for a in missing_only)
    assert all(a["severity"] == "error" for a in missing_only)


def test_quality_score_breakdown(client, sample_csv):
    with sample_csv.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("mini_collecte.csv", handle, "text/csv")},
        )
    score = response.json()["analysis"]["score"]
    assert score["total"] <= 100
    assert score["weights"]["completeness"] == 30
    assert score["weights"]["uniqueness"] == 20
    # With missing + duplicates, completeness and uniqueness should be < max
    assert score["completeness"] < 30
    assert score["uniqueness"] < 20


def test_list_and_get_analysis(client, sample_csv):
    with sample_csv.open("rb") as handle:
        created = client.post(
            "/api/v1/analyses",
            files={"file": ("mini_collecte.csv", handle, "text/csv")},
        ).json()["analysis"]
    listing = client.get("/api/v1/analyses")
    assert listing.status_code == 200
    assert any(item["id"] == created["id"] for item in listing.json())
    detail = client.get(f"/api/v1/analyses/{created['id']}")
    assert detail.status_code == 200
    assert detail.json()["id"] == created["id"]


def test_traceability_tables_ready(client, sample_csv):
    """Phase 1 stores anomalies ready for future human decisions (Decision model)."""
    with sample_csv.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("mini_collecte.csv", handle, "text/csv")},
        )
    analysis = response.json()["analysis"]
    assert analysis["anomaly_count"] > 0
    # Each anomaly exposes proposed_action for later human validation
    for anomaly in analysis["anomalies"]:
        assert anomaly["proposed_action"] in {"correct", "ignore", "verify"}
        assert anomaly["explanation"]
