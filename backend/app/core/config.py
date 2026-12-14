"""Application configuration (local-first, no cloud dependency)."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


# backend/ → repo root
REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_ROOT = REPO_ROOT / "data"


class Settings(BaseSettings):
    """Runtime settings for INSTAD Data Quality AI."""

    model_config = SettingsConfigDict(env_prefix="INSTAD_DQ_", env_file=".env", extra="ignore")

    app_name: str = "INSTAD Data Quality AI"
    app_version: str = "0.3.1"
    api_prefix: str = "/api/v1"
    # Désactivé par défaut : messages d'erreur génériques, jamais de trace ni de chemin.
    debug: bool = False

    # ---- Fichiers téléversés (voir app/core/upload_security.py)
    # Taille maximale en Mo : variable d'environnement MAX_UPLOAD_MB (défaut 50).
    max_upload_mb: int = Field(default=50, validation_alias=AliasChoices("MAX_UPLOAD_MB", "INSTAD_DQ_MAX_UPLOAD_MB"))
    # Calculée depuis max_upload_mb si non fournie.
    max_upload_bytes: int | None = None
    allowed_extensions: tuple[str, ...] = (".csv", ".xlsx", ".sav")
    # Antivirus ClamAV (démon clamd) : CLAMAV_ENABLED=1 pour l'activer (désactivé en local).
    clamav_enabled: bool = Field(default=False, validation_alias=AliasChoices("CLAMAV_ENABLED", "INSTAD_DQ_CLAMAV_ENABLED"))
    clamav_host: str = "127.0.0.1"
    clamav_port: int = 3310

    # ---- Limites contre l'épuisement des ressources
    max_rows: int = 1_000_000
    max_columns: int = 500
    analysis_timeout_seconds: int = 120
    max_concurrent_analyses: int = 2
    # Sessions de prétraitement et fichiers temporaires plus vieux que ce délai : supprimés.
    temp_ttl_minutes: int = 60

    # ---- Limitation de débit (slowapi), par adresse IP
    rate_limit_enabled: bool = True
    rate_limit_upload: str = "10/minute"
    rate_limit_preprocessing: str = "20/minute"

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

    # CORS : origine(s) du frontend uniquement, jamais « * ».
    # Variable d'environnement FRONTEND_ORIGINS="http://localhost:3000,https://exemple.dj".
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default=["http://localhost:3000", "http://127.0.0.1:3000"],
        validation_alias=AliasChoices("FRONTEND_ORIGINS", "INSTAD_DQ_CORS_ORIGINS"),
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value):
        if isinstance(value, str):
            value = [v.strip() for v in value.split(",")]
        origins = [o.rstrip("/") for o in (value or []) if o and o.strip()]
        if any(o == "*" for o in origins):
            raise ValueError("CORS : « * » est interdit, indiquez l'origine du frontend.")
        return origins

    @model_validator(mode="after")
    def _derive_upload_bytes(self):
        if self.max_upload_bytes is None:
            self.max_upload_bytes = self.max_upload_mb * 1024 * 1024
        return self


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
