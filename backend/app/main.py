"""FastAPI entrypoint — INSTAD Data Quality AI."""

from __future__ import annotations

from contextlib import asynccontextmanager

import gradio as gr  # NEW
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import analyses, health, preprocessing
from app.core.config import get_settings
from app.database.session import init_db
from app.preprocessing_ui import demo as preprocessing_demo  # NEW


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    init_db()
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
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health.router, prefix=settings.api_prefix)
    app.include_router(analyses.router, prefix=settings.api_prefix)
    app.include_router(preprocessing.router, prefix=settings.api_prefix)
    app = gr.mount_gradio_app(app, preprocessing_demo, path="/preprocessing")  # NEW
    return app


app = create_app()