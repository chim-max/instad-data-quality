"""Non-régression : la lecture des fichiers CSV (et d'un .xlsx simple) ne change pas.

Valeurs de référence relevées sur feat/profil-cyber AVANT la détection de structure.
- Les échantillons du dépôt (data/samples) sont toujours testés.
- Les deux gros fichiers de test (≈ 1,7 Mo chacun) ne sont pas dans le dépôt : ils sont lus dans
  le dossier DQ_REGRESSION_DIR, sinon ~/Downloads ; le test est sauté s'ils sont absents.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXTERNAL = Path(os.environ.get("DQ_REGRESSION_DIR") or Path.home() / "Downloads")

BASELINE = {
    "collecte_djibouti_anomalies.csv": (ROOT / "data/samples", 328, 8, 78.56,
        {"completeness": 29.82, "uniqueness": 19.02, "validity": 19.95, "coherence": 0.0, "outliers": 9.77}),
    "collecte_djibouti_propre.csv": (ROOT / "data/samples", 320, 8, 100.0,
        {"completeness": 30.0, "uniqueness": 20.0, "validity": 20.0, "coherence": 20.0, "outliers": 10.0}),
    # .xlsx : 78.56 → 78.58 depuis les contrôles Excel du commit C : ses 2 cellules « texte à la place d'un
    # nombre » comptent maintenant dans la Validité (19.95 → 19.96). Le CSV identique ne change pas.
    "collecte_djibouti_anomalies.xlsx": (ROOT / "data/samples", 328, 8, 78.58,
        {"completeness": 29.82, "uniqueness": 19.02, "validity": 19.96, "coherence": 0.0, "outliers": 9.77}),
    "journaux_securite_test.csv": (EXTERNAL, 5060, 33, 78.53,
        {"completeness": 29.97, "uniqueness": 19.53, "validity": 19.98, "coherence": 0.0, "outliers": 9.05}),
    "donnees_financieres_test.csv": (EXTERNAL, 5060, 44, 76.9,
        {"completeness": 29.3, "uniqueness": 19.53, "validity": 19.99, "coherence": 0.0, "outliers": 8.09}),
}
FIRST_COLUMNS = {
    "journaux_securite_test.csv": ["event_id", "event_time", "ingest_time"],
    "donnees_financieres_test.csv": ["transaction_id", "account_id", "customer_id"],
}


@pytest.mark.parametrize("name", list(BASELINE))
def test_same_shape_and_score_as_before(client, tmp_data_dirs, name):
    folder, rows, cols, total, dims = BASELINE[name]
    path = folder / name
    if not path.exists():
        pytest.skip(f"{name} absent de {folder} (définir DQ_REGRESSION_DIR)")
    tmp_data_dirs.max_upload_bytes = 5 * 1024 * 1024
    mime = "text/csv" if path.suffix == ".csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    with path.open("rb") as handle:
        res = client.post("/api/v1/analyses", files={"file": (name, handle, mime)})
    assert res.status_code == 201, res.text
    analysis = res.json()["analysis"]
    assert (analysis["row_count"], analysis["column_count"]) == (rows, cols)
    score = analysis["score"]
    assert score["total"] == total
    assert {k: score[k] for k in dims} == dims
    if name in FIRST_COLUMNS:
        assert analysis["columns"][:3] == FIRST_COLUMNS[name]
    assert analysis["structure"]["rewritten"] is False
    assert analysis["structure"]["header_row"] == 1
