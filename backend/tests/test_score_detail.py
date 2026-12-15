"""Détail du score avant / après : contributions par dimension, cellules invalides, atypiques des
lignes supprimées. La formule du score n'est pas modifiée."""

from __future__ import annotations

import numpy as np
import pandas as pd


def _upload(client, tmp_path, df: pd.DataFrame, name: str) -> dict:
    path = tmp_path / name
    df.to_csv(path, index=False)
    with path.open("rb") as handle:
        response = client.post("/api/v1/analyses", files={"file": (name, handle, "text/csv")})
    assert response.status_code == 201, response.text
    return response.json()["analysis"]


def _outlier_frame() -> pd.DataFrame:
    """120 lignes « normales » + 6 atypiques nets ; 3 atypiques sont aussi en double exact."""
    rng = np.random.default_rng(7)
    normal = pd.DataFrame(
        {
            "region": rng.choice(["Djibouti", "Arta", "Obock"], size=120),
            "montant": rng.normal(100, 8, size=120).round(1),
            "age": rng.integers(20, 60, size=120),
        }
    )
    outliers = pd.DataFrame(
        {"region": ["Tadjourah"] * 6, "montant": [950.0, 990.0, 1010.0, 1040.0, 1080.0, 1120.0], "age": [30] * 6}
    )
    return pd.concat([normal, outliers, outliers.iloc[:3]], ignore_index=True)


def test_deleting_outlier_rows_does_not_lower_the_outlier_dimension(client, tmp_path):
    analysis = _upload(client, tmp_path, _outlier_frame(), "atypiques.csv")
    base = f"/api/v1/analyses/{analysis['id']}"
    card = next(
        a
        for a in analysis["anomalies"]
        if a["category"] == "outlier_iqr" and a["row_index"] is None and a["column_name"] == "montant"
    )
    assert card["extra"]["invalid_count"] == 9  # 6 atypiques + 3 copies
    before = client.get(f"{base}/score").json()["current"]["outliers"]
    remaining_before = {
        (r["category"], r["column"]): r["count"] for r in client.get(f"{base}/changes").json()["remaining"]
    }

    # Suppression des doublons : les 3 copies (des lignes atypiques) sont retirées.
    assert client.post(f"{base}/duplicates/remove").json()["removed"] == 3
    after = client.get(f"{base}/score").json()["current"]["outliers"]
    assert after >= before, (before, after)
    remaining_after = {
        (r["category"], r["column"]): r["count"] for r in client.get(f"{base}/changes").json()["remaining"]
    }
    # Les atypiques des lignes supprimées ne comptent plus (9 → 6).
    assert remaining_before[("outlier_iqr", "montant")] == 9
    assert remaining_after[("outlier_iqr", "montant")] == 6

    # Annulation : retour exact au score de départ.
    client.post(f"{base}/duplicates/undo")
    assert client.get(f"{base}/score").json()["current"]["outliers"] == before


def test_comparison_shows_dimensions_and_invalid_cells(client, tmp_path):
    dates = ["2025-01-10", "2025-02-11", "2025-13-45", "2025-03-12", "2025-04-13", "31/02/2025", "2025-06-15"]
    df = pd.DataFrame({"code": [f"C{i}" for i in range(7)], "date_collecte": dates})
    analysis = _upload(client, tmp_path, df, "dates.csv")
    base = f"/api/v1/analyses/{analysis['id']}"

    data = client.get(f"{base}/comparison").json()
    cells = data["validity_cells"]
    assert cells["before"]["invalid"] == 2 and cells["after"]["invalid"] == 2
    assert cells["before"]["checked"] > 0
    dims = {d["key"]: d for d in data["score_dimensions"]}
    assert set(dims) == {"completeness", "uniqueness", "validity", "coherence", "outliers"}
    assert dims["validity"]["weight"] == 20 and dims["completeness"]["weight"] == 30

    bad = next(
        a for a in analysis["anomalies"] if a["category"] == "invalid_date" and a["row_index"] == 2
    )
    response = client.post(
        f"{base}/decisions", json={"anomaly_id": bad["id"], "decision": "approve", "corrected_value": "2025-03-14"}
    )
    assert response.status_code == 201, response.text

    data = client.get(f"{base}/comparison").json()
    assert data["validity_cells"]["before"]["invalid"] == 2
    assert data["validity_cells"]["after"]["invalid"] == 1
    dims = {d["key"]: d for d in data["score_dimensions"]}
    assert dims["validity"]["after"] > dims["validity"]["before"]
    # Le total garde son arrondi à 1 décimale.
    assert data["summary"]["after"]["score"] == round(data["summary"]["after"]["score"], 1)
