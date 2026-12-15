"""Décisions (approuver / rejeter / ignorer / annuler), corrections de la copie de travail,
suppression des doublons et export — l'original n'est jamais modifié (SHA-256)."""

from __future__ import annotations

import io
from pathlib import Path

import pandas as pd
import pytest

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


def _anomalies(client, analysis_id: str) -> list[dict]:
    response = client.get(f"/api/v1/analyses/{analysis_id}/anomalies")
    assert response.status_code == 200, response.text
    return response.json()


def _status(client, analysis_id: str, anomaly_id: str) -> str:
    return next(a["status"] for a in _anomalies(client, analysis_id) if a["id"] == anomaly_id)


def _decide(client, analysis_id: str, anomaly_id: str, decision: str, **extra):
    return client.post(
        f"/api/v1/analyses/{analysis_id}/decisions",
        json={"anomaly_id": anomaly_id, "decision": decision, **extra},
    )


def _row(client, analysis_id: str, index: int) -> dict | None:
    body = client.get(f"/api/v1/analyses/{analysis_id}/rows", params={"indices": str(index)}).json()
    return body["rows"][0]["values"] if body["rows"] else None


def _row_level(anomalies: list[dict], category: str) -> list[dict]:
    return [a for a in anomalies if a["category"] == category and a["row_index"] is not None]


def test_new_anomalies_are_pending(client, sample_csv):
    analysis = _create(client, sample_csv)
    assert analysis["anomalies"]
    assert {a["status"] for a in analysis["anomalies"]} == {"pending"}


@pytest.mark.parametrize(
    ("decision", "comment", "expected"),
    [
        # Doublon = erreur certaine : confirmer la valeur exige une justification
        ("approve", "Deux ménages distincts aux réponses identiques.", "value_confirmed"),
        ("reject", "Faux positif : valeur vérifiée sur le questionnaire papier.", "rejected"),
        ("ignore", None, "ignored"),
    ],
)
def test_each_decision_sets_status(client, sample_csv, decision, comment, expected):
    analysis = _create(client, sample_csv)
    target = _row_level(analysis["anomalies"], "duplicate")[0]
    payload = {"comment": comment} if comment else {}
    response = _decide(client, analysis["id"], target["id"], decision, **payload)
    assert response.status_code == 201, response.text
    assert response.json()["decision"] == decision
    assert _status(client, analysis["id"], target["id"]) == expected
    # Le statut est aussi renvoyé par l'endpoint de l'analyse
    detail = client.get(f"/api/v1/analyses/{analysis['id']}").json()
    assert next(a for a in detail["anomalies"] if a["id"] == target["id"])["status"] == expected


def test_reject_requires_justification_but_ignore_does_not(client, sample_csv):
    analysis = _create(client, sample_csv)
    first, second = _row_level(analysis["anomalies"], "duplicate")[:2]
    refused = _decide(client, analysis["id"], first["id"], "reject", comment="   ")
    assert refused.status_code == 400
    assert "justification" in refused.json()["detail"].lower()
    assert _status(client, analysis["id"], first["id"]) == "pending"
    assert _decide(client, analysis["id"], second["id"], "ignore").status_code == 201


def test_undo_decision_returns_to_pending(client, sample_csv):
    analysis = _create(client, sample_csv)
    target = _row_level(analysis["anomalies"], "duplicate")[0]
    url = f"/api/v1/analyses/{analysis['id']}/decisions/{target['id']}"
    assert client.delete(url).status_code == 400  # rien à annuler
    _decide(client, analysis["id"], target["id"], "ignore")
    assert client.delete(url).status_code == 200
    assert _status(client, analysis["id"], target["id"]) == "pending"
    # L'historique est conservé : la décision reste, désactivée
    history = client.get(f"/api/v1/analyses/{analysis['id']}/decisions").json()
    mine = [d for d in history if d["anomaly_id"] == target["id"]]
    assert [(d["decision"], d["active"]) for d in mine] == [("ignore", False)]


def test_inline_correction_updates_working_copy_and_log(client, sample_csv, tmp_data_dirs):
    analysis = _create(client, sample_csv)
    missing = next(
        a for a in _row_level(analysis["anomalies"], "missing") if a["column_name"] == "region"
    )
    row_index = missing["row_index"]
    assert _row(client, analysis["id"], row_index)["region"] is None

    response = _decide(
        client, analysis["id"], missing["id"], "approve", corrected_value="Tadjourah", comment="Vu sur le terrain"
    )
    assert response.status_code == 201, response.text
    assert _row(client, analysis["id"], row_index)["region"] == "Tadjourah"
    assert _status(client, analysis["id"], missing["id"]) == "resolved_by_correction"

    log = client.get(f"/api/v1/analyses/{analysis['id']}/corrections/log").json()
    entry = next(e for e in log if e["anomaly_id"] == missing["id"])
    assert entry["kind"] == "cell"
    assert (entry["row_index"], entry["column_name"]) == (row_index, "region")
    assert (entry["old_value"], entry["new_value"]) == (None, "Tadjourah")
    assert entry["decision"] == "approve" and entry["justification"] == "Vu sur le terrain"
    assert entry["created_at"] and entry["case_id"] == f"{row_index}:region"
    assert "missing → resolved_by_correction" in entry["detectors_closed"]

    # Annuler la décision retire la correction de la copie de travail
    client.delete(f"/api/v1/analyses/{analysis['id']}/decisions/{missing['id']}")
    assert _row(client, analysis["id"], row_index)["region"] is None
    assert _status(client, analysis["id"], missing["id"]) == "pending"

    # Le fichier original n'a jamais bougé
    original = next(Path(tmp_data_dirs.originals_dir).iterdir())
    assert sha256_file(original) == analysis["sha256"]


def test_numeric_correction_keeps_number_type(client, sample_csv):
    analysis = _create(client, sample_csv)
    target = _row_level(analysis["anomalies"], "duplicate")[0]
    # Correction d'une colonne numérique via une anomalie ligne+colonne fabriquée par la décision
    from app.database.session import get_db
    from app.models.analysis import Anomaly

    db = next(client.app.dependency_overrides[get_db]())
    anomaly = Anomaly(
        analysis_id=analysis["id"],
        category="outlier_iqr",
        severity="to_verify",
        column_name="age",
        row_index=0,
        current_value="30",
        explanation="test",
    )
    db.add(anomaly)
    db.commit()
    assert _decide(client, analysis["id"], anomaly.id, "approve", corrected_value="31").status_code == 201
    assert _row(client, analysis["id"], 0)["age"] == 31
    # Rejeter ou ignorer ne modifie jamais la valeur
    assert _decide(client, analysis["id"], target["id"], "ignore").status_code == 201
    assert _row(client, analysis["id"], target["row_index"]) is not None
    db.close()


def test_remove_duplicates_then_undo(client, sample_csv):
    analysis = _create(client, sample_csv)
    base = f"/api/v1/analyses/{analysis['id']}"

    dups = client.get(f"{base}/duplicates").json()
    assert dups["total_groups"] == 1 and dups["total_to_remove"] == 2
    assert [r["row_index"] for r in dups["rows"]] == [1, 3, 4]
    assert [r["is_first"] for r in dups["rows"]] == [True, False, False]
    assert {r["first_row"] for r in dups["rows"]} == {1}
    assert dups["can_undo"] is False

    removed = client.post(f"{base}/duplicates/remove")
    assert removed.status_code == 200, removed.text
    assert removed.json()["removed"] == 2

    after = client.get(f"{base}/duplicates").json()
    assert after["total_to_remove"] == 0 and after["rows"] == [] and after["can_undo"] is True
    rows = client.get(f"{base}/rows", params={"first": 30}).json()
    assert rows["total_rows"] == 3 and rows["deleted_rows"] == 2
    assert [r["row_index"] for r in rows["rows"]] == [0, 1, 2]  # la 1re occurrence (1) est conservée
    assert client.post(f"{base}/duplicates/remove").status_code == 400  # plus aucun doublon
    by_row = {a["row_index"]: a["status"] for a in _row_level(_anomalies(client, analysis["id"]), "duplicate")}
    # lignes supprimées → resolved_row_deleted ; 1re occurrence conservée → plus de doublon
    assert by_row == {1: "resolved_by_correction", 3: "resolved_row_deleted", 4: "resolved_row_deleted"}
    assert any(e["kind"] == "drop_rows" for e in client.get(f"{base}/corrections/log").json())

    undone = client.post(f"{base}/duplicates/undo")
    assert undone.status_code == 200 and undone.json()["restored"] == 2
    assert client.get(f"{base}/duplicates").json()["total_to_remove"] == 2
    assert {a["status"] for a in _row_level(_anomalies(client, analysis["id"]), "duplicate")} == {"pending"}
    assert client.post(f"{base}/duplicates/undo").status_code == 400


def test_download_corrected_working_copy(client, sample_csv, tmp_data_dirs):
    analysis = _create(client, sample_csv)
    base = f"/api/v1/analyses/{analysis['id']}"
    missing = next(
        a for a in _row_level(analysis["anomalies"], "missing") if a["column_name"] == "region"
    )
    _decide(client, analysis["id"], missing["id"], "approve", corrected_value="Obock")
    client.post(f"{base}/duplicates/remove")

    response = client.get(f"{base}/working-copy/download")
    assert response.status_code == 200, response.text
    exported = pd.read_csv(io.BytesIO(response.content), encoding="utf-8-sig")
    assert len(exported) == 3
    assert not exported.duplicated().any()
    assert "Obock" in exported["region"].tolist()

    original = next(Path(tmp_data_dirs.originals_dir).iterdir())
    assert sha256_file(original) == analysis["sha256"]
    assert pd.read_csv(original).shape[0] == 5  # l'original garde ses 5 lignes


def test_batch_decisions_persist_and_are_all_or_nothing(client, sample_csv):
    analysis = _create(client, sample_csv)
    base = f"/api/v1/analyses/{analysis['id']}"
    first, second, third = _row_level(analysis["anomalies"], "duplicate")[:3]

    refused = client.post(
        f"{base}/decisions/batch",
        json={"decisions": [
            {"anomaly_id": first["id"], "decision": "ignore"},
            {"anomaly_id": second["id"], "decision": "reject"},  # sans justification
        ]},
    )
    assert refused.status_code == 400
    assert _status(client, analysis["id"], first["id"]) == "pending"  # rien n'a été enregistré

    accepted = client.post(
        f"{base}/decisions/batch",
        json={"decisions": [
            {"anomaly_id": first["id"], "decision": "ignore"},
            {"anomaly_id": second["id"], "decision": "reject", "comment": "Faux positif confirmé."},
            {"anomaly_id": third["id"], "decision": "approve", "comment": "Doublon légitime."},
        ]},
    )
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["recorded"] == 3
    # Relecture complète (équivalent d'un rechargement de page)
    statuses = {a["id"]: a["status"] for a in client.get(base).json()["anomalies"]}
    assert (statuses[first["id"]], statuses[second["id"]], statuses[third["id"]]) == (
        "ignored",
        "rejected",
        "value_confirmed",
    )
    assert client.post(f"{base}/decisions/batch", json={"decisions": []}).status_code == 422


def test_batch_undo_reopens_the_whole_batch(client, sample_csv):
    """Ignorer toute une catégorie (carte « colonne entière » + cellules) puis annuler le lot."""
    analysis = _create(client, sample_csv)
    base = f"/api/v1/analyses/{analysis['id']}"
    missing = [a for a in analysis["anomalies"] if a["category"] == "missing"]
    cards = [a for a in missing if a["row_index"] is None]
    cells = [a for a in missing if a["row_index"] is not None]
    assert cards and cells
    before = client.get(f"{base}/changes").json()["cases"]

    response = client.post(
        f"{base}/decisions/batch",
        json={"decisions": [
            *({"anomaly_id": c["id"], "decision": "ignore", "apply_to_column": True} for c in cards),
            *({"anomaly_id": c["id"], "decision": "ignore"} for c in cells),
        ]},
    )
    assert response.status_code == 201, response.text
    action_ids = response.json()["action_ids"]
    assert action_ids
    statuses = {a["id"]: a["status"] for a in _anomalies(client, analysis["id"])}
    assert {statuses[a["id"]] for a in missing} == {"ignored"}
    after = client.get(f"{base}/changes").json()
    assert after["cases"]["pending"] < before["pending"]
    assert not [r for r in after["remaining"] if r["category"] == "missing"]

    undone = client.post(f"{base}/decisions/batch/undo", json={"action_ids": action_ids})
    assert undone.status_code == 200, undone.text
    assert undone.json()["reopened"] >= len(missing)
    statuses = {a["id"]: a["status"] for a in _anomalies(client, analysis["id"])}
    assert {statuses[a["id"]] for a in missing} == {"pending"}
    assert client.get(f"{base}/changes").json()["cases"] == before

    # Deuxième annulation : plus rien d'actif dans ce lot.
    again = client.post(f"{base}/decisions/batch/undo", json={"action_ids": action_ids})
    assert again.status_code == 400
    # Les actions d'une autre analyse ne sont jamais touchées.
    other = _create(client, sample_csv)
    foreign = client.post(f"/api/v1/analyses/{other['id']}/decisions/batch/undo", json={"action_ids": action_ids})
    assert foreign.status_code == 400


def test_column_cards_are_recounted_after_row_deletion(client, sample_csv):
    """Cartes « colonne entière » recalculées sur la copie corrigée ; retirées si le compte tombe à 0."""
    analysis = _create(client, sample_csv)
    base = f"/api/v1/analyses/{analysis['id']}"

    def card(category: str, column: str | None) -> dict | None:
        return next(
            (
                a
                for a in _anomalies(client, analysis["id"])
                if a["category"] == category and a["row_index"] is None and a["column_name"] == column
            ),
            None,
        )

    assert "3 occurrence(s)" in card("duplicate_id", "identifiant")["explanation"]
    assert card("duplicate", None) is not None
    assert client.post(f"{base}/duplicates/remove").status_code == 200

    # Les 3 « DJ-0002 » identiques → 1 conservé : plus d'identifiant répété, plus de doublon.
    assert card("duplicate_id", "identifiant") is None
    assert card("duplicate", None) is None
    missing = card("missing", "region")  # ligne 3 conservée : toujours 1 manquant, sur 3 lignes
    assert missing["extra"]["null_count"] == 1 and missing["extra"]["recounted"] is True
    assert "33.3 %" in missing["explanation"]
    assert not [r for r in client.get(f"{base}/changes").json()["remaining"] if r["category"] == "duplicate_id"]

    # Annulation : cartes d'origine.
    assert client.post(f"{base}/duplicates/undo").status_code == 200
    assert "3 occurrence(s)" in card("duplicate_id", "identifiant")["explanation"]
    assert "recounted" not in (card("missing", "region")["extra"] or {})


def test_changes_summary_uses_true_duplicate_totals(client, tmp_path):
    """Section G : lignes supprimées = vrai total, même au-delà du plafond des cas de ligne (40)."""
    rows = [{"code": f"ID-{i:03d}", "valeur": i} for i in range(80)]
    df = pd.DataFrame(rows + rows[:60])  # 60 paires de doublons exacts → 120 lignes concernées
    path = tmp_path / "doublons.csv"
    df.to_csv(path, index=False)
    with path.open("rb") as handle:
        created = client.post(
            "/api/v1/analyses", files={"file": ("doublons.csv", handle, "text/csv")}, data={"id_column": "code"}
        )
    assert created.status_code == 201, created.text
    analysis = created.json()["analysis"]
    base = f"/api/v1/analyses/{analysis['id']}"
    assert len(_row_level(analysis["anomalies"], "duplicate")) == 40  # plafond à la détection

    assert client.post(f"{base}/duplicates/remove").json()["removed"] == 60
    summary = client.get(f"{base}/changes").json()
    assert summary["rows_removed"] == 60
    dup = next(c for c in summary["by_category"] if c["category"] == "duplicate")
    assert (dup["rows_deleted"], dup["corrected"], dup["open"]) == (60, 60, 0)


def test_clear_value_empties_the_cell_and_can_be_undone(client, tmp_path):
    """« Mettre à vide » : la cellule devient manquante (pas une chaîne vide) ; annulable."""
    dates = ["2025-01-10", "2025-02-11", "2025-13-45", "2025-03-12", "2025-04-13", "2025-05-14", "2025-06-15"]
    path = tmp_path / "dates.csv"
    pd.DataFrame({"code": [f"C{i}" for i in range(7)], "date_collecte": dates}).to_csv(path, index=False)
    with path.open("rb") as handle:
        created = client.post("/api/v1/analyses", files={"file": ("dates.csv", handle, "text/csv")})
    assert created.status_code == 201, created.text
    analysis = created.json()["analysis"]
    base = f"/api/v1/analyses/{analysis['id']}"
    bad = next(a for a in _row_level(analysis["anomalies"], "invalid_date") if a["row_index"] == 2)

    # Seulement pour Valider une cellule.
    assert _decide(client, analysis["id"], bad["id"], "ignore", clear_value=True).status_code == 400
    response = _decide(client, analysis["id"], bad["id"], "approve", clear_value=True)
    assert response.status_code == 201, response.text
    assert _row(client, analysis["id"], 2)["date_collecte"] is None
    assert _status(client, analysis["id"], bad["id"]) == "resolved_by_correction"
    # La cellule vidée est désormais une valeur manquante, détectée comme telle.
    assert [a for a in _row_level(_anomalies(client, analysis["id"]), "missing") if a["row_index"] == 2]
    summary = client.get(f"{base}/changes").json()
    assert summary["cells_corrected"] == 1
    assert next(c for c in summary["by_category"] if c["category"] == "invalid_date")["corrected"] == 1

    assert client.delete(f"{base}/decisions/{bad['id']}").status_code == 200
    assert _row(client, analysis["id"], 2)["date_collecte"] == "2025-13-45"
    assert _status(client, analysis["id"], bad["id"]) == "pending"
    assert not [a for a in _row_level(_anomalies(client, analysis["id"]), "missing") if a["row_index"] == 2]


def test_remove_duplicates_resolves_every_duplicate_anomaly(client, sample_csv):
    analysis = _create(client, sample_csv)
    base = f"/api/v1/analyses/{analysis['id']}"
    duplicates = [a for a in analysis["anomalies"] if a["category"] == "duplicate"]
    assert any(a["row_index"] is None for a in duplicates)  # résumé + détails
    client.post(f"{base}/duplicates/remove")
    after = {a["id"]: a["status"] for a in _anomalies(client, analysis["id"])}
    rows = [a for a in duplicates if a["row_index"] is not None]
    assert {after[a["id"]] for a in rows} == {"resolved_by_correction", "resolved_row_deleted"}
    # Plus aucun doublon dans la copie de travail : la carte de synthèse n'est plus listée.
    assert not [a for a in duplicates if a["row_index"] is None and a["id"] in after]
    client.post(f"{base}/duplicates/undo")
    after = {a["id"]: a["status"] for a in _anomalies(client, analysis["id"])}
    assert {after[a["id"]] for a in duplicates} == {"pending"}
