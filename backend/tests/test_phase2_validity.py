"""Phase 2 (partial) — SPSS coded-domain validity tests."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pyreadstat

from app.schemas.analysis import SpssDictionary, SpssVariable
from app.services.scoring_service import ScoringService
from app.services.validation_service import ValidationService
from app.schemas.analysis import DatasetProfile


def _write_domain_sav(path: Path) -> Path:
    df = pd.DataFrame(
        {
            "region": [1.0, 2.0, 3.0, 77.0],  # 77 invalid
            "sexe": [1.0, 2.0, 1.0, 2.0],
        }
    )
    pyreadstat.write_sav(
        df,
        str(path),
        column_labels={"region": "Region", "sexe": "Sexe"},
        variable_value_labels={
            "region": {1.0: "Djibouti", 2.0: "Arta", 3.0: "Ali Sabieh"},
            "sexe": {1.0: "Homme", 2.0: "Femme"},
        },
    )
    return path


def test_validate_coded_domains_flags_out_of_list():
    dictionary = SpssDictionary(
        source_filename="demo.sav",
        row_count=4,
        column_count=2,
        variables=[
            SpssVariable(
                name="region",
                label="Region",
                type_label="double",
                value_labels={"1": "Djibouti", "2": "Arta", "3": "Ali Sabieh"},
            ),
            SpssVariable(
                name="sexe",
                label="Sexe",
                type_label="double",
                value_labels={"1": "Homme", "2": "Femme"},
            ),
        ],
    )
    df = pd.DataFrame({"region": [1.0, 2.0, 77.0], "sexe": [1.0, 2.0, 1.0]})
    anomalies = ValidationService().validate(df, dictionary)
    categories = {a.category for a in anomalies}
    assert "invalid_domain" in categories
    assert "validity_summary" in categories
    summary = next(a for a in anomalies if a.category == "validity_summary")
    assert summary.extra["invalid_cells"] >= 1
    assert summary.extra["validity_active"] is True


def test_validate_without_dictionary_is_noop():
    df = pd.DataFrame({"region": [1, 99]})
    assert ValidationService().validate(df, dictionary=None) == []


def test_scoring_validity_active_penalizes_invalids(tmp_data_dirs):
    from app.core.config import Settings

    settings = Settings(
        weight_completeness=30,
        weight_uniqueness=20,
        weight_validity=20,
        weight_coherence=20,
        weight_outliers=10,
    )
    profile = DatasetProfile(
        row_count=10,
        column_count=2,
        memory_bytes_approx=100,
        duplicate_row_count=0,
        duplicate_row_pct=0.0,
        columns=[],
        missing_by_column={"region": 0, "sexe": 0},
    )
    from app.services.anomaly_service import DetectedAnomaly

    anomalies = [
        DetectedAnomaly(
            category="validity_summary",
            severity="to_verify",
            explanation="synthèse",
            method="spss_domain_summary",
            extra={"checked_cells": 100, "invalid_cells": 25, "validity_active": True},
        )
    ]
    score = ScoringService(settings).compute(profile, anomalies)
    assert score.notes["validity_status"] == "active"
    assert score.validity == 15.0  # 20 * 0.75


def test_import_sav_runs_validity(client, tmp_path):
    sav = _write_domain_sav(tmp_path / "domain_demo.sav")
    with sav.open("rb") as handle:
        response = client.post(
            "/api/v1/analyses",
            files={"file": ("domain_demo.sav", handle, "application/x-spss-sav")},
        )
    assert response.status_code == 201, response.text
    analysis = response.json()["analysis"]
    assert analysis["has_spss_dictionary"] is True
    assert analysis["score"]["notes"]["validity_status"] == "active"
    categories = {a["category"] for a in analysis["anomalies"]}
    assert "invalid_domain" in categories
    assert "validity_summary" in categories
    # Validity should be < full 20 because of the injected 77 code
    assert analysis["score"]["validity"] < 20
