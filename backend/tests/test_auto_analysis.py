"""Analyse automatique : colonne identifiant détectée, balises HTML, dates invalides,
résumé des modifications et « Annuler toutes les corrections ».

Jeu de test : ligne 2 commentaire « <b>Vérifié</b> », ligne 4 « Dossier &amp; suivi » ;
ligne 3 date « 31/02/2000 » (illisible), ligne 6 « 1850-03-12 » (trop ancienne),
ligne 7 « 2099-01-01 » (dans le futur) ; lignes 9 et 10 identiques (doublon).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from app.core.security import sha256_file
from app.services.anomaly_service import detect_id_column


@pytest.fixture()
def fmt_csv(tmp_path) -> Path:
    n = 12
    df = pd.DataFrame(
        {
            "id_menage": [1000 + i for i in range(n)],
            "region": ["Djibouti", "Arta", "Obock", "Tadjourah"] * 3,
            "date_enquete": [f"2024-0{1 + i % 9}-1{i % 9}" for i in range(n)],
            "commentaire": ["RAS"] * n,
        }
    )
    df.loc[2, "commentaire"] = "<b>Vérifié</b>"
    df.loc[4, "commentaire"] = "Dossier &amp; suivi"
    df.loc[3, "date_enquete"] = "31/02/2000"
    df.loc[6, "date_enquete"] = "1850-03-12"
    df.loc[7, "date_enquete"] = "2099-01-01"
    df.loc[10] = df.loc[9]
    path = tmp_path / "format.csv"
    df.to_csv(path, index=False)
    return path


def _create(client, path: Path) -> dict:
    with path.open("rb") as handle:
        # Aucune colonne identifiant envoyée : détection automatique.
        response = client.post("/api/v1/analyses", files={"file": (path.name, handle, "text/csv")})
    assert response.status_code == 201, response.text
    return response.json()["analysis"]


def _all(client, aid: str) -> list[dict]:
    return client.get(f"/api/v1/analyses/{aid}/anomalies").json()


def _find(anomalies: list[dict], row: int, column: str, category: str) -> dict:
    return next(
        a for a in anomalies if a["row_index"] == row and a["column_name"] == column and a["category"] == category
    )


def test_detect_id_column_by_name_then_uniqueness():
    assert detect_id_column(pd.DataFrame({"x": [1, 1], "ID_Ménage": [1, 1]})) == ("ID_Ménage", "nom")
    assert detect_id_column(pd.DataFrame({"code_id": ["a", "b"]})) == ("code_id", "nom")
    # Pas de nom évocateur : première colonne entière/texte 100 % unique et complète.
    frame = pd.DataFrame({"poids": [1.5, 2.5, 3.5], "ville": ["A", "A", "B"], "dossier": ["D1", "D2", "D3"]})
    assert detect_id_column(frame) == ("dossier", "unicité")
    assert detect_id_column(pd.DataFrame({"ville": ["A", "A"], "age": [3, 3]})) == (None, None)


def test_analysis_reports_id_column_and_format_anomalies(client, fmt_csv):
    analysis = _create(client, fmt_csv)
    assert analysis["id_column"] == "id_menage"
    assert analysis["id_column_reason"] == "nom"

    anomalies = _all(client, analysis["id"])
    html = {a["row_index"]: a for a in anomalies if a["category"] == "html_tags" and a["row_index"] is not None}
    assert set(html) == {2, 4}
    # Une carte « colonne entière » par colonne touchée (HTML et dates).
    cards = {(a["category"], a["column_name"]) for a in anomalies if a["row_index"] is None}
    assert {("html_tags", "commentaire"), ("invalid_date", "date_enquete")} <= cards
    assert html[2]["extra"]["suggestion"]["value"] == "Vérifié"
    assert html[4]["extra"]["suggestion"]["value"] == "Dossier & suivi"
    dates = {
        a["row_index"]: a["extra"]["problem"]
        for a in anomalies
        if a["category"] == "invalid_date" and a["row_index"] is not None
    }
    assert dates == {3: "illisible", 6: "trop ancienne", 7: "dans le futur"}
    # Les catégories demandées par le mentor sont toutes présentes.
    categories = {a["category"] for a in anomalies}
    assert {"duplicate", "html_tags", "invalid_date"} <= categories
    # Le contrôle de format compte dans la dimension « validité » du score.
    assert analysis["score"]["notes"]["validity_status"] == "active"
    assert analysis["score"]["validity"] < analysis["score"]["weights"]["validity"]


def test_html_correction_and_date_redetection(client, fmt_csv):
    aid = _create(client, fmt_csv)["id"]
    anomalies = _all(client, aid)

    html = _find(anomalies, 2, "commentaire", "html_tags")
    response = client.post(
        f"/api/v1/analyses/{aid}/decisions",
        json={"anomaly_id": html["id"], "decision": "approve", "corrected_value": "Vérifié"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "resolved_by_correction"

    # Corriger une date par une autre date invalide : re-détectée « en attente ».
    date = _find(anomalies, 6, "date_enquete", "invalid_date")
    response = client.post(
        f"/api/v1/analyses/{aid}/decisions",
        json={"anomaly_id": date["id"], "decision": "approve", "corrected_value": "2999-05-05"},
    )
    assert response.status_code == 201, response.text
    after = _all(client, aid)
    assert _find(after, 2, "commentaire", "html_tags")["status"] == "resolved_by_correction"
    redetected = [
        a for a in after
        if a["row_index"] == 6 and a["category"] == "invalid_date" and a["status"] == "pending"
    ]
    assert len(redetected) == 1 and redetected[0]["extra"]["problem"] == "dans le futur"

    # Le texte corrigé n'est plus signalé (pas de nouvelle anomalie HTML ligne 2).
    assert not [a for a in after if a["row_index"] == 2 and a["category"] == "html_tags" and a["status"] == "pending"]


def test_changes_summary_and_reset_all(client, fmt_csv, tmp_data_dirs):
    analysis = _create(client, fmt_csv)
    aid = analysis["id"]
    original = next(tmp_data_dirs.originals_dir.iterdir())
    original_hash = sha256_file(original)

    summary = client.get(f"/api/v1/analyses/{aid}/changes").json()
    assert summary["has_changes"] is False
    assert summary["rows_before"] == summary["rows_after"] == 12
    assert summary["cells_corrected"] == 0

    anomalies = _all(client, aid)
    html = _find(anomalies, 4, "commentaire", "html_tags")
    client.post(
        f"/api/v1/analyses/{aid}/decisions",
        json={"anomaly_id": html["id"], "decision": "approve", "corrected_value": "Dossier & suivi"},
    )
    assert client.post(f"/api/v1/analyses/{aid}/duplicates/remove").status_code == 200

    summary = client.get(f"/api/v1/analyses/{aid}/changes").json()
    assert summary["has_changes"] is True
    assert summary["rows_removed"] == 1 and summary["rows_after"] == 11
    assert summary["cells_corrected"] == 1 and summary["cells_by_column"] == {"commentaire": 1}
    by_cat = {c["category"]: c for c in summary["by_category"]}
    assert by_cat["html_tags"]["corrected"] == 1
    assert by_cat["duplicate"]["rows_deleted"] >= 1

    response = client.post(f"/api/v1/analyses/{aid}/corrections/reset")
    assert response.status_code == 200, response.text
    assert response.json()["decisions"] >= 1

    summary = client.get(f"/api/v1/analyses/{aid}/changes").json()
    assert summary["has_changes"] is False
    assert summary["rows_after"] == 12 and summary["cells_corrected"] == 0
    statuses = {a["status"] for a in _all(client, aid) if a["row_index"] is not None}
    assert statuses == {"pending"}
    # Copie de travail revenue au fichier importé ; l'original n'a jamais changé.
    exported = client.get(f"/api/v1/analyses/{aid}/working-copy/download")
    assert exported.status_code == 200
    assert pd.read_csv(fmt_csv).shape == (12, 4)
    assert "Dossier &amp; suivi" in exported.text
    assert sha256_file(original) == original_hash
    # Le journal garde la trace de la remise à zéro.
    log = client.get(f"/api/v1/analyses/{aid}/corrections/log").json()
    assert any(entry["kind"] == "reset" for entry in log)


def _card(anomalies: list[dict], category: str, column: str | None) -> dict:
    return next(
        a for a in anomalies if a["row_index"] is None and a["category"] == category and a["column_name"] == column
    )


def test_html_column_card_cleans_whole_column_and_undo(client, fmt_csv):
    aid = _create(client, fmt_csv)["id"]
    card = _card(_all(client, aid), "html_tags", "commentaire")
    response = client.post(
        f"/api/v1/analyses/{aid}/decisions",
        json={"anomaly_id": card["id"], "decision": "approve", "apply_to_column": True},
    )
    assert response.status_code == 201, response.text

    exported = client.get(f"/api/v1/analyses/{aid}/working-copy/download").text
    assert "<b>" not in exported and "&amp;" not in exported
    assert "Vérifié" in exported and "Dossier & suivi" in exported
    cells = [a for a in _all(client, aid) if a["category"] == "html_tags" and a["row_index"] is not None]
    assert {a["status"] for a in cells} == {"resolved_by_correction"}
    changes = client.get(f"/api/v1/analyses/{aid}/changes").json()
    assert changes["cells_by_column"] == {"commentaire": 2}
    assert not [r for r in changes["remaining"] if r["category"] == "html_tags"]

    # Annuler la carte annule aussi le nettoyage de la colonne.
    assert client.delete(f"/api/v1/analyses/{aid}/decisions/{card['id']}").status_code == 200
    assert "<b>Vérifié</b>" in client.get(f"/api/v1/analyses/{aid}/working-copy/download").text
    cells = [a for a in _all(client, aid) if a["category"] == "html_tags" and a["row_index"] is not None]
    assert {a["status"] for a in cells} == {"pending"}


def test_ready_only_when_every_problem_is_handled(client, fmt_csv):
    aid = _create(client, fmt_csv)["id"]
    changes = client.get(f"/api/v1/analyses/{aid}/changes").json()
    assert changes["ready"] is False
    remaining = {(r["category"], r["column"]): r["count"] for r in changes["remaining"]}
    assert remaining[("html_tags", "commentaire")] == 2
    assert remaining[("invalid_date", "date_enquete")] == 3
    assert remaining[("duplicate", None)] == 1  # une ligne en trop

    # Traiter une partie seulement (doublons) ne suffit pas.
    assert client.post(f"/api/v1/analyses/{aid}/duplicates/remove").status_code == 200
    changes = client.get(f"/api/v1/analyses/{aid}/changes").json()
    assert changes["ready"] is False
    assert not [r for r in changes["remaining"] if r["category"] in {"duplicate", "duplicate_id"}]

    # Une date corrigée sort du décompte ; les autres restent.
    anomalies = _all(client, aid)
    date = _find(anomalies, 3, "date_enquete", "invalid_date")
    client.post(
        f"/api/v1/analyses/{aid}/decisions",
        json={"anomaly_id": date["id"], "decision": "approve", "corrected_value": "2000-02-28"},
    )
    remaining = {
        (r["category"], r["column"]): r["count"]
        for r in client.get(f"/api/v1/analyses/{aid}/changes").json()["remaining"]
    }
    assert remaining[("invalid_date", "date_enquete")] == 2

    # Tout le reste : cartes « colonne entière » (nettoyer le HTML, ignorer le reste).
    for item in client.get(f"/api/v1/analyses/{aid}/changes").json()["remaining"]:
        card = _card(_all(client, aid), item["category"], item["column"])
        decision = "approve" if item["category"] == "html_tags" else "ignore"
        response = client.post(
            f"/api/v1/analyses/{aid}/decisions",
            json={"anomaly_id": card["id"], "decision": decision, "apply_to_column": True},
        )
        assert response.status_code == 201, response.text
    changes = client.get(f"/api/v1/analyses/{aid}/changes").json()
    assert changes["remaining"] == [] and changes["ready"] is True
