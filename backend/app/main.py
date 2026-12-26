"""FastAPI entrypoint — INSTAD Data Quality AI."""

from __future__ import annotations

from contextlib import asynccontextmanager

import gradio as gr  # NEW
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from slowapi.errors import RateLimitExceeded

from app.api.routes import analyses, health, preprocessing, workbooks
from app.core.config import get_settings
from app.core.http_security import install_security
from app.core.rate_limit import limiter, rate_limit_exceeded_handler
from app.database.session import init_db
from app.services.file_service import FileService
from app.preprocessing_ui import demo as preprocessing_demo  # NEW


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    init_db()
    # Démarrage : nettoyage des exports temporaires trop anciens.
    FileService(settings).purge_old_exports()
    yield
    _ = settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Prototype local d'analyse de qualité des données pour l'INSTAD "
            "(Concours National de Prototypage IA — Djibouti). "
            "Les fichiers originaux ne sont jamais modifiés."
        ),
        lifespan=lifespan,
        debug=settings.debug,  # False par défaut : jamais de trace renvoyée au client
    )
    # Limitation de débit (slowapi) : compteurs remis à zéro à chaque création d'application.
    limiter.enabled = settings.rate_limit_enabled
    limiter.reset()
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)
    # En-têtes de sécurité + message générique pour les erreurs inattendues.
    install_security(app, settings)
    # CORS : uniquement l'origine du frontend (FRONTEND_ORIGINS), jamais « * », pas de cookies.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept"],
        expose_headers=["Content-Disposition"],
    )
    app.include_router(health.router, prefix=settings.api_prefix)
    app.include_router(analyses.router, prefix=settings.api_prefix)
    app.include_router(preprocessing.router, prefix=settings.api_prefix)
    app.include_router(workbooks.router, prefix=settings.api_prefix)
    app = gr.mount_gradio_app(
        app,
        preprocessing_demo,
        path="/preprocessing",
        max_file_size=settings.max_upload_bytes,  # même limite que l'API (MAX_UPLOAD_MB)
    )
    return app


app = create_app()