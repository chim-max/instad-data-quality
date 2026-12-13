"""Endpoint GET /analyses/{id}/rows — lignes précises, lecture seule (mise en évidence)."""

from __future__ import annotations

from pathlib import Path

from app.core.security import sha256_file


def _create(client, sample_csv) -> dict:
    with sample_csv.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("mini_collecte.csv", handle, "text/csv")},
            data={"id_column": "identifiant"},
        )
    assert response.status_code == 201, response.text
    return response.json()["analysis"]


def test_rows_returns_requested_rows_sorted_and_deduplicated(client, sample_csv):
    analysis = _create(client, sample_csv)
    response = client.get(f"/api/v1/analyses/{analysis['id']}/rows", params={"indices": "4,1,1,99,-3"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_rows"] == 5
    # 99 et -3 sont hors limites : ignorés ; 1 en double : une seule fois
    assert [r["row_index"] for r in body["rows"]] == [1, 4]
    assert body["requested"] == 2
    assert body["rows"][0]["values"]["identifiant"] == "DJ-0002"
    assert body["columns"][0] == "identifiant"


def test_rows_duplicate_group_indices_are_resolvable(client, sample_csv):
    analysis = _create(client, sample_csv)
    detail = [a for a in analysis["anomalies"] if a["category"] == "duplicate" and a["row_index"] is not None]
    assert detail, "au moins une anomalie doublon détaillée attendue"
    group = detail[0]["extra"]["group_indices"]
    body = client.get(
        f"/api/v1/analyses/{analysis['id']}/rows",
        params={"indices": ",".join(str(i) for i in group)},
    ).json()
    values = [r["values"] for r in body["rows"]]
    assert len(values) == len(group)
    assert all(v == values[0] for v in values)


def test_rows_is_capped_and_validated(client, sample_csv):
    analysis = _create(client, sample_csv)
    url = f"/api/v1/analyses/{analysis['id']}/rows"
    capped = client.get(url, params={"indices": "0,1,2,3,4", "limit": 2}).json()
    assert capped["returned"] == 2 and capped["requested"] == 5
    assert client.get(url, params={"indices": "abc"}).status_code == 400
    assert client.get(url, params={"indices": "1", "limit": 500}).status_code == 422
    assert client.get("/api/v1/analyses/inconnu/rows", params={"indices": "1"}).status_code == 404


def test_rows_never_modifies_original(client, sample_csv, tmp_data_dirs):
    analysis = _create(client, sample_csv)
    originals = list(Path(tmp_data_dirs.originals_dir).iterdir())
    before = sha256_file(originals[0])
    client.get(f"/api/v1/analyses/{analysis['id']}/rows", params={"indices": "0,1,2"})
    assert sha256_file(originals[0]) == before == analysis["sha256"]
