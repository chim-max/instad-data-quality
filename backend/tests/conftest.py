"""Pytest configuration and shared fixtures."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.database.session import Base, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import analysis as _models  # noqa: E402, F401


@pytest.fixture()
def tmp_data_dirs(tmp_path, monkeypatch):
    originals = tmp_path / "originals"
    working = tmp_path / "working"
    exports = tmp_path / "exports"
    samples = tmp_path / "samples"
    for p in (originals, working, exports, samples):
        p.mkdir()

    db_path = tmp_path / "test.db"
    monkeypatch.setenv("INSTAD_DQ_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")

    from app.core.config import get_settings

    get_settings.cache_clear()
    settings = get_settings()
    monkeypatch.setattr(settings, "originals_dir", originals)
    monkeypatch.setattr(settings, "working_dir", working)
    monkeypatch.setattr(settings, "exports_dir", exports)
    monkeypatch.setattr(settings, "samples_dir", samples)
    monkeypatch.setattr(settings, "data_root", tmp_path)
    monkeypatch.setattr(settings, "database_url", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setattr(settings, "max_upload_bytes", 2 * 1024 * 1024)
    return settings


@pytest.fixture()
def client(tmp_data_dirs):
    engine = create_engine(
        tmp_data_dirs.database_url,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    app = create_app()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    get_settings = __import__("app.core.config", fromlist=["get_settings"]).get_settings
    get_settings.cache_clear()


@pytest.fixture()
def sample_csv(tmp_path) -> Path:
    df = pd.DataFrame(
        {
            "identifiant": ["DJ-0001", "DJ-0002", "DJ-0003", "DJ-0002"],
            "region": ["Djibouti", "Arta", None, "Arta"],
            "sexe": ["Homme", "Femme", "Homme", "Femme"],
            "age": [30, 25, 40, 25],
            "date_collecte": ["2025-01-10", "2025-02-11", "2025-03-12", "2025-02-11"],
            "statut": ["Actif", "Étudiant", "Actif", "Étudiant"],
            "revenu": [200000, 50000, 180000, 50000],
            "taille_menage": [4, 3, 5, 3],
        }
    )
    # Add an exact duplicate of row 1
    df = pd.concat([df, df.iloc[[1]]], ignore_index=True)
    path = tmp_path / "mini_collecte.csv"
    df.to_csv(path, index=False)
    return path


@pytest.fixture()
def sample_xlsx(tmp_path, sample_csv) -> Path:
    df = pd.read_csv(sample_csv)
    path = tmp_path / "mini_collecte.xlsx"
    df.to_excel(path, index=False, engine="openpyxl")
    return path
