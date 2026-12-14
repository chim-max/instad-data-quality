"""En-têtes de sécurité HTTP et gestion générique des erreurs.

- API (JSON, fichiers exportés, rapport HTML) : CSP stricte, aucun script autorisé, la page
  ne peut pas être affichée dans un cadre (iframe).
- Interface Gradio (/preprocessing) et documentation (/docs, /redoc) : elles chargent leurs
  propres scripts, on n'y impose donc que les règles de cadre (frame-ancestors) : seul le
  frontend autorisé (CORS) peut les intégrer dans un iframe.
- Erreurs inattendues : message générique, jamais de trace ni de chemin de fichier.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.config import Settings

logger = logging.getLogger(__name__)

# Aucun script, aucune ressource externe ; seuls les styles en ligne (rapport HTML imprimable).
API_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
# Préfixes servis par des interfaces tierces (scripts propres) : CSP limitée aux cadres.
RELAXED_PREFIXES = ("/preprocessing", "/docs", "/redoc", "/openapi.json")


def install_security(app: FastAPI, settings: Settings) -> None:
    frame_ancestors = " ".join(["'self'", *settings.cors_origins])

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        headers = response.headers
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("Referrer-Policy", "no-referrer")
        headers.setdefault("Cross-Origin-Resource-Policy", "same-site")
        path = request.url.path
        if path.startswith(RELAXED_PREFIXES):
            headers.setdefault("Content-Security-Policy", f"frame-ancestors {frame_ancestors}")
        else:
            headers.setdefault("Content-Security-Policy", API_CSP)
            headers.setdefault("X-Frame-Options", "DENY")
        return response

    @app.exception_handler(Exception)
    async def unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        # Journal : uniquement le type d'erreur (jamais le contenu du fichier ni les chemins).
        logger.error("Erreur interne non gérée (%s)", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={"detail": {"code": "internal_error", "message": "Erreur interne du serveur."}},
        )
