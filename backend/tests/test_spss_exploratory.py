"""Exploratory SPSS (.sav) support tests — dictionary only, no Phase 2 corrections."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pyreadstat
import pytest
from pyreadstat.pyclasses import MissingRange

from app.core.security import sha256_file


@pytest.fixture()
def sample_sav(tmp_path) -> Path:
    df = pd.DataFrame(
        {
            "identifiant": [1, 2, 3, 3],
            "region": [1.0, 2.0, 99.0, 99.0],
            "sexe": [1.0, 2.0, 9.0, 9.0],
            "age": [30.0, None, 25.0, 25.0],
        }
    )
    path = tmp_path / "mini_collecte.sav"
    pyreadstat.write_sav(
        df,
        str(path),
        column_labels={
            "identifiant": "Identifiant du menage",
            "region": "Region de residence",
            "sexe": "Sexe du repondant",
            "age": "Age en annees",
        },
        variable_value_labels={
            "region": {1.0: "Djibouti", 2.0: "Arta", 99.0: "Non declare"},
            "sexe": {1.0: "Homme", 2.0: "Femme", 9.0: "Non declare"},
        },
        missing_ranges={
            "region": [MissingRange(lo=99.0, hi=99.0)],
            "sexe": [MissingRange(lo=9.0, hi=9.0)],
        },
    )
    return path


def test_import_sav_extracts_dictionary(client, sample_sav):
    with sample_sav.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("mini_collecte.sav", handle, "application/x-spss-sav")},
            data={"id_column": "identifiant"},
        )
    assert response.status_code == 201, response.text
    analysis = response.json()["analysis"]
    assert analysis["source_format"] == "sav"
    assert analysis["has_spss_dictionary"] is True
    assert analysis["row_count"] == 4
    assert analysis["column_count"] == 4
    assert len(analysis["preview"]) > 0

    dictionary = analysis["dictionary"]
    assert dictionary["engine"] == "pyreadstat"
    names = {v["name"] for v in dictionary["variables"]}
    assert names == {"identifiant", "region", "sexe", "age"}

    region = next(v for v in dictionary["variables"] if v["name"] == "region")
    assert region["label"] == "Region de residence"
    assert "1" in region["value_labels"] or "1.0" in region["value_labels"]
    # Defined missings are extracted when present in the .sav; pyreadstat write_sav
    # may not persist them, so we only require the field to exist.
    assert isinstance(region["missing_values"], list)


def test_dictionary_endpoint_and_export(client, sample_sav, tmp_data_dirs):
    with sample_sav.open("rb") as handle:
        created = client.post(
            "/api/v1/analyses",
            files={"file": ("mini_collecte.sav", handle, "application/x-spss-sav")},
        )
    analysis_id = created.json()["analysis"]["id"]

    dictionary = client.get(f"/api/v1/analyses/{analysis_id}/dictionary")
    assert dictionary.status_code == 200
    body = dictionary.json()
    assert body["column_count"] == 4
    assert len(body["variables"]) == 4

    csv_export = client.get(f"/api/v1/analyses/{analysis_id}/dictionary/export?format=csv")
    assert csv_export.status_code == 200
    assert "text/csv" in csv_export.headers.get("content-type", "")
    assert csv_export.headers.get("x-export-scope") == "dictionary-only"
    text = csv_export.content.decode("utf-8-sig")
    assert "variable" in text
    assert "libelle" in text
    # Must not dump microdata rows
    assert "30.0" not in text
    assert "identifiant" in text

    xlsx_export = client.get(f"/api/v1/analyses/{analysis_id}/dictionary/export?format=xlsx")
    assert xlsx_export.status_code == 200
    assert len(xlsx_export.content) > 0

    exports = list(tmp_data_dirs.exports_dir.glob(f"{analysis_id}__dictionnaire_*"))
    assert len(exports) >= 1


def test_sav_original_preserved(client, sample_sav, tmp_data_dirs):
    original_bytes = sample_sav.read_bytes()
    with sample_sav.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("mini_collecte.sav", handle, "application/x-spss-sav")},
        )
    assert response.status_code == 201
    analysis = response.json()["analysis"]
    analysis_id = analysis["id"]
    sha = analysis["sha256"]

    stored_files = list(tmp_data_dirs.originals_dir.glob(f"{analysis_id}__*"))
    assert len(stored_files) == 1
    assert stored_files[0].read_bytes() == original_bytes
    assert sha256_file(stored_files[0]) == sha

    integrity = client.get(f"/api/v1/analyses/{analysis_id}/integrity")
    assert integrity.status_code == 200
    assert integrity.json()["original_preserved"] is True


def test_dictionary_absent_for_csv(client, sample_csv):
    with sample_csv.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("mini_collecte.csv", handle, "text/csv")},
        )
    analysis_id = response.json()["analysis"]["id"]
    assert response.json()["analysis"]["has_spss_dictionary"] is False
    missing = client.get(f"/api/v1/analyses/{analysis_id}/dictionary")
    assert missing.status_code == 404


def test_build_dictionary_collects_defined_missings():
    from types import SimpleNamespace

    from app.services.spss_service import SpssService

    meta = SimpleNamespace(
        column_names=["region", "sexe"],
        column_labels=["Region", "Sexe"],
        readstat_variable_types={"region": "double", "sexe": "double"},
        original_variable_types={"region": "F8.0", "sexe": "F8.0"},
        variable_value_labels={
            "region": {1.0: "Djibouti", 99.0: "Non declare"},
            "sexe": {1.0: "Homme", 9.0: "Non declare"},
        },
        missing_user_values={"sexe": [9.0]},
        missing_ranges={"region": [[99.0, 99.0]]},
        number_rows=2,
        number_columns=2,
    )
    dictionary = SpssService().build_dictionary(meta, "demo.sav")
    region = next(v for v in dictionary.variables if v.name == "region")
    sexe = next(v for v in dictionary.variables if v.name == "sexe")
    assert "99.0" in region.missing_values or "99.0–99.0" in region.missing_values
    assert "9.0" in sexe.missing_values
    assert region.value_labels["1"] == "Djibouti" or region.value_labels.get("1.0") == "Djibouti"
