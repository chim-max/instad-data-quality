"""Application configuration (local-first, no cloud dependency)."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


# backend/ → repo root
REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_ROOT = REPO_ROOT / "data"


class Settings(BaseSettings):
    """Runtime settings for INSTAD Data Quality AI."""

    model_config = SettingsConfigDict(env_prefix="INSTAD_DQ_", env_file=".env", extra="ignore")

    app_name: str = "INSTAD Data Quality AI"
    app_version: str = "0.3.1"
    api_prefix: str = "/api/v1"
    debug: bool = True

    # File constraints
    max_upload_bytes: int = 20 * 1024 * 1024  # 20 Mo
    allowed_extensions: tuple[str, ...] = (".csv", ".xlsx", ".sav")

    # Storage paths (local only)
    data_root: Path = DATA_ROOT
    originals_dir: Path = DATA_ROOT / "originals"
    working_dir: Path = DATA_ROOT / "working"
    exports_dir: Path = DATA_ROOT / "exports"
    samples_dir: Path = DATA_ROOT / "samples"

    # SQLite
    database_url: str = f"sqlite:///{(DATA_ROOT / 'instad_dq.db').as_posix()}"

    # Preview / profiling
    preview_rows: int = 30

    # Performance knobs
    outlier_max_if_rows: int = 4000
    outlier_n_estimators: int = 40

    # Score weights (configurable later)
    weight_completeness: float = 30.0
    weight_uniqueness: float = 20.0
    weight_validity: float = 20.0
    weight_coherence: float = 20.0
    weight_outliers: float = 10.0

    # CORS for local Next.js
    cors_origins: list[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    for path in (
        settings.originals_dir,
        settings.working_dir,
        settings.exports_dir,
        settings.samples_dir,
    ):
        path.mkdir(parents=True, exist_ok=True)
    return settings
