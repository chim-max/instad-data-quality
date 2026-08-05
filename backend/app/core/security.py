"""File safety helpers: sanitization, hashing, extension checks."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from fastapi import HTTPException, UploadFile, status

from app.core.config import Settings


SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(filename: str) -> str:
    """Clean a user-provided filename (basename only, ASCII-safe)."""
    name = Path(filename).name.strip()
    if not name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nom de fichier manquant.",
        )
    cleaned = SAFE_FILENAME_RE.sub("_", name)
    cleaned = cleaned.strip("._")
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nom de fichier invalide après nettoyage.",
        )
    return cleaned[:180]


def get_extension(filename: str) -> str:
    return Path(filename).suffix.lower()


def validate_upload(file: UploadFile, settings: Settings) -> str:
    """Validate extension only (size checked while streaming). Returns sanitized name."""
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Fichier sans nom.",
        )
    safe_name = sanitize_filename(file.filename)
    ext = get_extension(safe_name)
    if ext not in settings.allowed_extensions:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Extension non autorisée ({ext or 'aucune'}). "
                f"Autorisées : {', '.join(settings.allowed_extensions)}."
            ),
        )
    return safe_name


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
