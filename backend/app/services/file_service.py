"""Secure file import: preserve original, copy working, never overwrite originals."""

from __future__ import annotations

import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from fastapi import HTTPException, UploadFile, status

from app.core.config import Settings
from app.core.security import get_extension, sha256_file, validate_upload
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


class FileService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.spss = SpssService()

    async def save_upload(self, upload: UploadFile) -> StoredFile:
        safe_name = validate_upload(upload, self.settings)
        analysis_id = str(uuid.uuid4())
        ext = get_extension(safe_name)
        stored_filename = f"{analysis_id}__{safe_name}"

        original_path = self.settings.originals_dir / stored_filename
        working_path = self.settings.working_dir / stored_filename

        if original_path.exists():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Conflit de stockage : le fichier original existe déjà.",
            )

        size = 0
        try:
            with original_path.open("wb") as out:
                while True:
                    chunk = await upload.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > self.settings.max_upload_bytes:
                        out.close()
                        original_path.unlink(missing_ok=True)
                        raise HTTPException(
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail=(
                                f"Fichier trop volumineux "
                                f"(max {self.settings.max_upload_bytes // (1024 * 1024)} Mo)."
                            ),
                        )
                    out.write(chunk)
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            original_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Échec de l'enregistrement du fichier : {exc}",
            ) from exc
        finally:
            await upload.close()

        if size == 0:
            original_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Fichier vide.",
            )

        shutil.copy2(original_path, working_path)
        digest = sha256_file(original_path)

        mime_map = {
            ".csv": "text/csv",
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ".sav": "application/x-spss-sav",
        }
        mime_hint = mime_map.get(ext, "application/octet-stream")

        return StoredFile(
            analysis_id=analysis_id,
            original_filename=safe_name,
            stored_filename=stored_filename,
            original_path=original_path,
            working_path=working_path,
            sha256=digest,
            file_size_bytes=size,
            mime_hint=mime_hint,
        )

    def load_dataset(self, path: Path) -> LoadedDataset:
        """Load a working copy. For .sav, also extract the SPSS dictionary."""
        ext = get_extension(path.name)
        try:
            if ext == ".csv":
                return LoadedDataset(dataframe=pd.read_csv(path), source_format="csv")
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
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Impossible de lire le fichier : {exc}",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Extension non supportée pour lecture : {ext}",
        )

    def load_dataframe(self, path: Path) -> pd.DataFrame:
        return self.load_dataset(path).dataframe

    def assert_original_intact(self, original_path: Path, expected_sha256: str) -> bool:
        if not original_path.exists():
            return False
        return sha256_file(original_path) == expected_sha256
