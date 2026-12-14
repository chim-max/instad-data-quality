"""Fichiers : empreintes SHA-256, extension, et contrôle des envois (voir upload_security.py)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import HTTPException, UploadFile, status

from app.core.config import Settings

if TYPE_CHECKING:
    from app.core.upload_security import UploadRejected, ValidatedUpload


def get_extension(filename: str) -> str:
    return Path(filename).suffix.lower()


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Compute SHA-256 of a file on disk without loading it entirely."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------- #
# Contrôle des fichiers téléversés (voir app/core/upload_security.py)
# --------------------------------------------------------------------------- #
def rejected_to_http(exc: "UploadRejected") -> HTTPException:
    """UploadRejected → HTTP 413 (trop volumineux) ou 422, avec code stable + message français."""
    code = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE if exc.code == "too_large" else 422
    return HTTPException(status_code=code, detail={"code": exc.code, "message": exc.message})


def check_upload(filename: str, data: bytes, settings: Settings) -> "ValidatedUpload":
    """Valide un fichier AVANT toute lecture par pandas / pyreadstat.

    Taille, extension, octets d'en-tête, structure .xlsx (macros, bombe zip, zip slip),
    puis antivirus ClamAV si CLAMAV_ENABLED=1. Lève HTTPException (413 / 422) si refusé.
    """
    from app.core.upload_security import UploadRejected, validate_upload, validate_with_clamav

    try:
        validated = validate_upload(filename, data, max_bytes=settings.max_upload_bytes or len(data))
        if settings.clamav_enabled:
            try:
                validate_with_clamav(data, host=settings.clamav_host, port=settings.clamav_port)
            except ImportError as exc:  # module clamd absent : on refuse par précaution
                raise UploadRejected(
                    "av_unavailable", "Analyse antivirus indisponible : fichier refusé par précaution."
                ) from exc
    except UploadRejected as exc:
        raise rejected_to_http(exc) from exc
    return validated


async def read_upload(upload: UploadFile, settings: Settings) -> bytes:
    """Lit le fichier envoyé en mémoire, sans dépasser la taille maximale (+1 octet pour détecter)."""
    limit = settings.max_upload_bytes or 0
    chunks: list[bytes] = []
    size = 0
    try:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            chunks.append(chunk)
            if limit and size > limit:
                break  # inutile de lire la suite : validate_upload refusera (« too_large »)
    finally:
        await upload.close()
    return b"".join(chunks)
