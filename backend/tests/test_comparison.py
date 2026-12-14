"""« Comparaison avant / après » : instantané initial, état actuel, différences, cellules modifiées."""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.models.analysis import Analysis

MISSING_ROWS = list(range(2, 14))  # 12 manquants : plus que les 8 cellules listées par colonne


@pytest.fixture()
def cmp_csv(tmp_path) -> Path:
    rng = np.random.default_rng(11)
    n = 40
    df = pd.DataFrame(
        {
            "identifiant": [f"DJ-{i:04d}" for i in range(n)],
            "region": rng.choice(["Djibouti", "Arta", "Obock"], n).astype(object),
            "age": rng.integers(20, 60, n).astype(float),
        }
    )
    df.loc[MISSING_ROWS, "region"] = None
    df.loc[39] = df.loc[38]  # doublon exact (identifiant compris)
    path = tmp_path / "comparaison.csv"
    df.to_csv(path, index=False)
    return path


def _create(client, path: Path) -> str:
    with path.open("rb") as handle:
        response = client.post("/api/v1/analyses", files={"file": ("comparaison.csv", handle, "text/csv")})
    assert response.status_code == 201, response.text
    return response.json()["analysis"]["id"]


def _comparison(client, analysis_id: str, **params) -> dict:
    response = client.get(f"/api/v1/analyses/{analysis_id}/comparison", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _by_type(data: dict) -> dict[str, dict]:
    return {t["category"]: t for t in data["by_type"]}


def _cells(client, analysis_id: str, column: str) -> list[dict]:
    anomalies = client.get(f"/api/v1/analyses/{analysis_id}/anomalies").json()
    return sorted(
        (a for a in anomalies if a["category"] == "missing" and a["column_name"] == column and a["row_index"] is not None),
        key=lambda a: a["row_index"],
    )


def test_initial_comparison_uses_true_totals(client, cmp_csv):
    analysis_id = _create(client, cmp_csv)
    data = _comparison(client, analysis_id)
    assert data["snapshot_approximate"] is False
    types = _by_type(data)
    # Vrai total de la colonne (12), pas les 8 cellules listées.
    assert types["missing"]["before"] == len(MISSING_ROWS)
    assert types["duplicate"]["before"] == 1
    # Rien n'a encore été décidé : avant == après.
    assert all(t["difference"] == 0 for t in data["by_type"])
    assert data["summary"]["before"] == data["summary"]["after"]
    assert data["summary"]["before"]["rows"] == 40
    assert data["changed_cells"]["total"] == 0
    assert data["live"] is True


def test_comparison_after_decisions(client, cmp_csv):
    analysis_id = _create(client, cmp_csv)
    before = _comparison(client, analysis_id)
    cells = _cells(client, analysis_id, "region")
    base = f"/api/v1/analyses/{analysis_id}"

    # 1) Correction d'une cellule, 2) suppression du doublon, 3) ignorer, 4) rejeter.
    assert client.post(f"{base}/decisions", json={
        "anomaly_id": cells[0]["id"], "decision": "approve", "corrected_value": "Arta",
        "comment": "Questionnaire papier.",
    }).status_code == 201
    assert client.post(f"{base}/duplicates/remove").status_code == 200
    assert client.post(f"{base}/decisions", json={"anomaly_id": cells[1]["id"], "decision": "ignore"}).status_code == 201
    assert client.post(f"{base}/decisions", json={
        "anomaly_id": cells[2]["id"], "decision": "reject", "comment": "Région non applicable.",
    }).status_code == 201

    data = _comparison(client, analysis_id)
    types = _by_type(data)
    # Manquants : 12 → 9 (une corrigée, une ignorée, une rejetée). Doublons : 1 → 0.
    assert types["missing"]["before"] == len(MISSING_ROWS)
    assert types["missing"]["after"] == len(MISSING_ROWS) - 3
    assert types["missing"]["difference"] == -3
    assert types["duplicate"]["after"] == 0 and types["duplicate"]["difference"] == -1
    # « Avant » ne bouge pas : c'est l'instantané.
    assert data["summary"]["before"] == before["summary"]["before"]
    assert data["summary"]["after"]["rows"] == 39
    assert data["changes"]["rows_removed"] == 1
    assert data["changes"]["duplicates_removed"] == 1
    assert data["changes"]["cases"]["ignored"] == 1
    assert data["changes"]["cases"]["rejected"] == 1
    # Même total que les « problèmes restants » de la page de résultats.
    changes = client.get(f"{base}/changes").json()
    assert data["summary"]["after"]["remaining"] == changes["remaining_total"]
    assert data["changes"]["cases"] == changes["cases"]

    # Cellules modifiées : une seule, ancienne / nouvelle valeur, statut, justification.
    assert data["changes"]["cells_corrected"] == 1
    item = data["changed_cells"]["items"][0]
    assert item["row_index"] == cells[0]["row_index"]
    assert item["column"] == "region"
    assert item["old_value"] is None and item["new_value"] == "Arta"
    assert item["status"] == "resolved_by_correction"
    assert item["justification"] == "Questionnaire papier."


def test_changed_cells_paginated(client, cmp_csv):
    analysis_id = _create(client, cmp_csv)
    cells = _cells(client, analysis_id, "region")
    for cell in cells[:3]:
        client.post(
            f"/api/v1/analyses/{analysis_id}/decisions",
            json={"anomaly_id": cell["id"], "decision": "approve", "corrected_value": "Obock"},
        )
    page = _comparison(client, analysis_id, cells_offset=1, cells_limit=1)["changed_cells"]
    assert page["total"] == 3 and len(page["items"]) == 1
    assert page["items"][0]["row_index"] == cells[1]["row_index"]


def test_snapshot_rebuilt_for_older_analyses(client, cmp_csv, tmp_data_dirs):
    analysis_id = _create(client, cmp_csv)
    exact = _comparison(client, analysis_id)

    # Simule une analyse antérieure à l'instantané.
    from app.database.session import get_db

    db = next(client.app.dependency_overrides[get_db]())
    row = db.query(Analysis).filter(Analysis.id == analysis_id).first()
    row.initial_summary_json = None
    db.commit()

    rebuilt = _comparison(client, analysis_id)
    assert rebuilt["snapshot_approximate"] is True
    assert rebuilt["summary"]["before"] == exact["summary"]["before"]
    assert rebuilt["by_type"] == exact["by_type"]
    db.expire_all()
    assert db.query(Analysis).filter(Analysis.id == analysis_id).first().initial_summary_json  # enregistré
    db.close()


def test_comparison_unknown_analysis(client):
    assert client.get("/api/v1/analyses/inconnue/comparison").status_code == 404


# --------------------------------------------------------------------------- #
# Téléchargements
# --------------------------------------------------------------------------- #
def _assert_attachment(response, expected_name: str) -> None:
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert f'filename="{expected_name}"' in disposition
    assert response.headers["x-content-type-options"] == "nosniff"


def test_download_original_identical_bytes(client, cmp_csv):
    analysis_id = _create(client, cmp_csv)
    response = client.get(f"/api/v1/analyses/{analysis_id}/original")
    assert response.status_code == 200
    assert response.content == cmp_csv.read_bytes()  # octets identiques
    _assert_attachment(response, "comparaison.csv")


def test_download_original_refused_if_altered(client, cmp_csv, tmp_data_dirs):
    analysis_id = _create(client, cmp_csv)
    stored = next(tmp_data_dirs.originals_dir.iterdir())
    stored.write_bytes(stored.read_bytes() + b"DJ-9999,Arta,30\n")  # altération sur disque
    response = client.get(f"/api/v1/analyses/{analysis_id}/original")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "original_altered"


def test_download_corrected_and_report(client, cmp_csv):
    analysis_id = _create(client, cmp_csv)
    base = f"/api/v1/analyses/{analysis_id}"
    cells = _cells(client, analysis_id, "region")
    client.post(f"{base}/decisions", json={
        "anomaly_id": cells[0]["id"], "decision": "approve", "corrected_value": "=HYPERLINK(\"x\")",
        "comment": "+Test formule",
    })
    client.post(f"{base}/duplicates/remove")

    corrected = client.get(f"{base}/corrected")
    assert corrected.status_code == 200
    _assert_attachment(corrected, "comparaison_corrige.csv")
    frame = pd.read_csv(io.BytesIO(corrected.content), encoding="utf-8-sig", dtype=str)
    assert len(frame) == 39  # doublon retiré
    assert frame.loc[cells[0]["row_index"], "region"].startswith("'=")  # formule neutralisée

    report = client.get(f"{base}/comparison/report")
    assert report.status_code == 200
    _assert_attachment(report, "comparaison_comparaison.csv")
    text = report.content.decode("utf-8-sig")
    for section in ("A. Résumé", "B. Par type d'anomalie", "C. Ce qui a changé", "Cellules modifiées"):
        assert section in text
    assert "'=HYPERLINK" in text and "'+Test formule" in text
    assert "\n=HYPERLINK" not in text and ",=HYPERLINK" not in text

    # L'original n'a jamais bougé.
    assert client.get(f"{base}/integrity").json()["original_preserved"] is True
    assert client.get(f"{base}/original").content == cmp_csv.read_bytes()


def test_downloads_unknown_analysis(client):
    for route in ("original", "corrected", "comparison/report"):
        assert client.get(f"/api/v1/analyses/inconnue/{route}").status_code == 404
