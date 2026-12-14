"""Limitation de débit (slowapi) sur les routes coûteuses : téléversement et analyse.

Clé : adresse IP du client. Les limites viennent des réglages (variables d'environnement
INSTAD_DQ_RATE_LIMIT_UPLOAD / INSTAD_DQ_RATE_LIMIT_PREPROCESSING) et sont relues à chaque
requête. Stockage en mémoire : suffisant pour un seul processus (prototype local).
"""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.core.config import get_settings

limiter = Limiter(key_func=get_remote_address, storage_uri="memory://")


def upload_limit() -> str:
    return get_settings().rate_limit_upload


def preprocessing_limit() -> str:
    return get_settings().rate_limit_preprocessing


def rate_limit_exceeded_handler(_request: Request, _exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={
            "detail": {
                "code": "rate_limited",
                "message": "Trop de requêtes. Patientez une minute avant de réessayer.",
            }
        },
        headers={"Retry-After": "60"},
    )
