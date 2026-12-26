"""Secure file import: preserve original, copy working, never overwrite originals."""

from __future__ import annotations

import logging
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from fastapi import HTTPException, UploadFile, status

from app.core.config import Settings
from app.core.security import check_upload, get_extension, read_upload, rejected_to_http, sha256_file
from app.core.upload_security import UploadRejected
from app.schemas.analysis import SpssDictionary
from app.services.spss_service import SpssService


@dataclass
class StoredFile:
    analysis_id: str
    original_filename: str
    stored_filename: str
    original_path: Path
    working_path: Path
    sha256: str
    file_size_bytes: int
    mime_hint: str


@dataclass
class LoadedDataset:
    dataframe: pd.DataFrame
    dictionary: SpssDictionary | None = None
    source_format: str = "csv"


logger = logging.getLogger(__name__)

# Classeur multi-feuilles : un seul original partagé par N analyses. Son empreinte est vérifiée
# une fois puis réutilisée tant que le fichier ne change pas (taille, date) et au plus 60 s.
_INTEGRITY_CACHE: dict[tuple[str, int, int, str], tuple[float, bool]] = {}
_INTEGRITY_TTL = 60.0


class FileService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.spss = SpssService()

    async def read_validated(self, upload: UploadFile) -> tuple[bytes, str]:
        """Mêmes contrôles que `save_upload` (taille, extension, octets magiques), sans rien enregistrer."""
        data = await read_upload(upload, self.settings)
        validated = check_upload(upload.filename or "", data, self.settings)
        if validated.extension not in self.settings.allowed_extensions:
            raise rejected_to_http(
                UploadRejected(
                    "bad_extension",
                    "Format non pris en charge pour l'analyse. Formats acceptés : CSV, XLSX, SAV.",
                )
            )
        return data, validated.extension

    async def save_upload(self, upload: UploadFile) -> StoredFile:
        """Valide puis enregistre le fichier envoyé.

        1) lecture bornée en mémoire, 2) validate_upload (+ ClamAV si activé) AVANT toute
        ouverture par pandas / pyreadstat, 3) stockage sous un nom généré (uuid) : le nom
        donné par l'utilisateur ne touche jamais le disque (affichage seulement).
        """
        data = await read_upload(upload, self.settings)
        validated = check_upload(upload.filename or "", data, self.settings)
        if validated.extension not in self.settings.allowed_extensions:
            raise rejected_to_http(
                UploadRejected(
                    "bad_extension",
                    "Format non pris en charge pour l'analyse. Formats acceptés : CSV, XLSX, SAV.",
                )
            )
        analysis_id = str(uuid.uuid4())
        stored_filename = validated.stored_name
        original_path = self.settings.originals_dir / stored_filename
        working_path = self.settings.working_dir / stored_filename
        if original_path.exists():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Conflit de stockage : le fichier original existe déjà.",
            )
        try:
            original_path.write_bytes(data)
            shutil.copy2(original_path, working_path)
        except OSError as exc:
            original_path.unlink(missing_ok=True)
            working_path.unlink(missing_ok=True)
            logger.error("Échec d'enregistrement d'un fichier téléversé (%s)", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Échec de l'enregistrement du fichier.",
            ) from exc

        mime_map = {
            ".csv": "text/csv",
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ".sav": "application/x-spss-sav",
        }
        return StoredFile(
            analysis_id=analysis_id,
            original_filename=validated.display_name,
            stored_filename=stored_filename,
            original_path=original_path,
            working_path=working_path,
            sha256=validated.sha256,
            file_size_bytes=validated.size,
            mime_hint=mime_map.get(validated.extension, "application/octet-stream"),
        )

    def discard(self, stored: StoredFile) -> None:
        """Supprime les copies d'un fichier refusé après enregistrement (lecture impossible, limites…)."""
        for path in (stored.original_path, stored.working_path):
            path.unlink(missing_ok=True)

    def purge_old_exports(self) -> int:
        """Supprime les exports (fichiers corrigés, rapports, dictionnaires) plus vieux que
        `temp_ttl_minutes` : ils sont régénérés à chaque demande. Originaux jamais touchés."""
        limit = time.time() - self.settings.temp_ttl_minutes * 60
        removed = 0
        folder = self.settings.exports_dir
        if not folder.is_dir():
            return 0
        for path in folder.iterdir():
            try:
                # Fichiers cachés (.gitkeep…) conservés.
                if path.is_file() and not path.name.startswith(".") and path.stat().st_mtime < limit:
                    path.unlink()
                    removed += 1
            except OSError:
                pass  # fichier en cours de téléchargement : supprimé au prochain passage
        return removed

    def check_limits(self, df: pd.DataFrame) -> None:
        """Refuse les fichiers trop grands (lignes / colonnes) : protège la mémoire du serveur."""
        if df.shape[1] > self.settings.max_columns:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "too_many_columns",
                    "message": f"Fichier refusé : plus de {self.settings.max_columns} colonnes.",
                },
            )
        if df.shape[0] > self.settings.max_rows:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "too_many_rows",
                    "message": f"Fichier refusé : plus de {self.settings.max_rows:,} lignes.".replace(",", " "),
                },
            )

    def load_dataset(self, path: Path) -> LoadedDataset:
        """Load a working copy. For .sav, also extract the SPSS dictionary."""
        ext = get_extension(path.name)
        try:
            if ext == ".csv":
                # nrows : on ne charge jamais plus que la limite (+1 pour la détecter).
                return LoadedDataset(
                    dataframe=pd.read_csv(path, nrows=self.settings.max_rows + 1), source_format="csv"
                )
            if ext == ".xlsx":
                return LoadedDataset(
                    dataframe=pd.read_excel(path, engine="openpyxl"),
                    source_format="xlsx",
                )
            if ext == ".sav":
                dataframe, dictionary = self.spss.read_with_dictionary(path)
                return LoadedDataset(
                    dataframe=dataframe,
                    dictionary=dictionary,
                    source_format="sav",
                )
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            # Message générique : jamais de chemin ni de trace renvoyés au client.
            logger.warning("Lecture impossible d'un fichier %s (%s)", ext, type(exc).__name__)
            detail = "Impossible de lire le fichier : contenu illisible ou corrompu."
            if self.settings.debug:
                detail += f" ({type(exc).__name__})"
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail) from exc
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Extension non supportée pour lecture : {ext}",
        )

    def load_dataframe(self, path: Path) -> pd.DataFrame:
        return self.load_dataset(path).dataframe

    def shared_original_intact(self, original_path: Path, expected_sha256: str) -> bool:
        """Même contrôle que `assert_original_intact`, calculé une fois pour toutes les feuilles."""
        if not original_path.exists():
            return False
        stat = original_path.stat()
        key = (str(original_path), stat.st_size, stat.st_mtime_ns, expected_sha256)
        hit = _INTEGRITY_CACHE.get(key)
        now = time.monotonic()
        if hit and now - hit[0] < _INTEGRITY_TTL:
            return hit[1]
        ok = sha256_file(original_path) == expected_sha256
        if len(_INTEGRITY_CACHE) > 64:
            _INTEGRITY_CACHE.clear()
        _INTEGRITY_CACHE[key] = (now, ok)
        return ok

    def assert_original_intact(self, original_path: Path, expected_sha256: str) -> bool:
        if not original_path.exists():
            return False
        return sha256_file(original_path) == expected_sha256
