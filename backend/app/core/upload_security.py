"""Sécurité des fichiers téléversés — Data Trust.

À placer dans backend/app/core/upload_security.py

Principe : un fichier envoyé par un utilisateur n'est JAMAIS fiable. On vérifie avant
de l'ouvrir avec pandas, on ne l'exécute jamais, et on neutralise les cellules
dangereuses à l'export.

Ce module ne remplace pas un antivirus (voir validate_with_clamav, optionnel).
"""

from __future__ import annotations

import hashlib
import io
import re
import unicodedata
import uuid
import zipfile
from dataclasses import dataclass

import pandas as pd

ALLOWED_EXTENSIONS = {".csv", ".xlsx", ".xls", ".sav"}
MAX_BYTES = 50 * 1024 * 1024            # taille maximale du fichier envoyé
MAX_ZIP_UNCOMPRESSED = 500 * 1024 * 1024  # taille décompressée max d'un .xlsx
MAX_ZIP_ENTRIES = 2000
MAX_ZIP_RATIO = 100                      # taux de compression suspect (bombe zip)

# En-têtes (« magic bytes ») de formats qui n'ont rien à faire dans un CSV
_FORBIDDEN_IN_TEXT = (
    b"MZ",              # exécutable Windows
    b"\x7fELF",         # exécutable Linux
    b"PK\x03\x04",      # archive zip (un CSV n'est pas un zip)
    b"%PDF",
    b"\xd0\xcf\x11\xe0",  # ancien format Office
    b"#!",              # script
    b"<?php",
    b"<script",
    b"GIF8",
    b"\x89PNG",
)


class UploadRejected(Exception):
    """Fichier refusé. `code` est stable (utile pour les tests), `message` est affichable."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ValidatedUpload:
    display_name: str   # nom nettoyé, pour l'affichage seulement
    extension: str      # ".csv", ".xlsx"...
    size: int
    sha256: str
    stored_name: str    # nom généré (uuid) : le nom de l'utilisateur ne touche jamais le disque


def safe_display_name(filename: str) -> str:
    """Nom affichable : sans dossier, sans caractères de contrôle, longueur limitée."""
    name = (filename or "fichier").replace("\\", "/").split("/")[-1]
    name = unicodedata.normalize("NFKC", name)
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*')
    name = re.sub(r"\s+", " ", name).strip(" .")
    return (name or "fichier")[:100]


def _check_xlsx(data: bytes) -> None:
    if not data.startswith(b"PK\x03\x04"):
        raise UploadRejected("bad_magic", "Ce fichier n'est pas un vrai classeur .xlsx.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise UploadRejected("bad_zip", "Archive .xlsx corrompue.")
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        raise UploadRejected("zip_entries", "Classeur suspect : trop de fichiers internes.")
    total = 0
    for info in infos:
        name = info.filename
        # « zip slip » : chemin qui remonte ou chemin absolu
        if name.startswith(("/", "\\")) or ".." in name.replace("\\", "/").split("/"):
            raise UploadRejected("zip_path", "Classeur suspect : chemin interne dangereux.")
        low = name.lower()
        # macros et objets embarqués : on les refuse
        if low.endswith("vbaproject.bin") or low.startswith("xl/embeddings/") or low.endswith((".exe", ".dll", ".bat", ".js", ".vbs")):
            raise UploadRejected("macro_or_embedded", "Classeur refusé : macros ou objets intégrés détectés.")
        total += info.file_size
        if total > MAX_ZIP_UNCOMPRESSED:
            raise UploadRejected("zip_bomb", "Classeur refusé : contenu décompressé trop volumineux.")
        if info.compress_size and info.file_size / info.compress_size > MAX_ZIP_RATIO and info.file_size > 1_000_000:
            raise UploadRejected("zip_bomb", "Classeur refusé : taux de compression suspect.")
    names = {i.filename for i in infos}
    if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
        raise UploadRejected("bad_xlsx", "Ce fichier n'a pas la structure d'un classeur .xlsx.")


def validate_upload(filename: str, data: bytes, max_bytes: int = MAX_BYTES) -> ValidatedUpload:
    """Valide un fichier envoyé. Lève UploadRejected s'il est refusé."""
    display = safe_display_name(filename)
    ext = ("." + display.rsplit(".", 1)[-1].lower()) if "." in display else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadRejected("bad_extension", "Format non pris en charge. Formats acceptés : CSV, XLSX, XLS, SAV.")
    if not data:
        raise UploadRejected("empty", "Le fichier est vide.")
    if len(data) > max_bytes:
        raise UploadRejected("too_large", f"Fichier trop volumineux (maximum {max_bytes // (1024 * 1024)} Mo).")

    if ext == ".csv":
        head = data[:65536]
        if b"\x00" in head:
            raise UploadRejected("binary_csv", "Ce fichier contient des données binaires : ce n'est pas un CSV.")
        if head.lstrip(b"\xef\xbb\xbf").startswith(_FORBIDDEN_IN_TEXT):
            raise UploadRejected("disguised", "Le contenu ne correspond pas à un fichier CSV.")
    elif ext == ".xlsx":
        _check_xlsx(data)
    elif ext == ".xls":
        if not data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            raise UploadRejected("bad_magic", "Ce fichier n'est pas un vrai classeur .xls.")
    elif ext == ".sav":
        if not data.startswith((b"$FL2", b"$FL3")):
            raise UploadRejected("bad_magic", "Ce fichier n'est pas un vrai fichier SPSS (.sav).")

    return ValidatedUpload(
        display_name=display,
        extension=ext,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        stored_name=f"{uuid.uuid4().hex}{ext}",
    )


# --------------------------------------------------------------------------- #
# Injection de formules (CSV / Excel) à l'export
# --------------------------------------------------------------------------- #
# Une cellule texte qui commence par = + @ (ou - suivi de texte) est exécutée comme
# formule par Excel quand l'utilisateur ouvre le fichier corrigé. On la neutralise
# avec une apostrophe. Les nombres négatifs (-5) ne sont pas touchés.
_FORMULA = re.compile(r"^(?:[=+@\t\r]|-(?!\s*\d[\d.,]*\s*$))")


def neutralize_formulas(df: pd.DataFrame) -> pd.DataFrame:
    """Copie du DataFrame sûre à exporter en CSV/XLSX."""
    out = df.copy()
    for col in out.columns:
        s = out[col]
        if pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s):
            as_str = s.astype("string")
            mask = as_str.str.match(_FORMULA).fillna(False).astype(bool)
            if mask.any():
                out[col] = s.where(~mask, "'" + as_str)
    out.columns = [("'" + str(c)) if _FORMULA.match(str(c)) else c for c in out.columns]
    return out


# --------------------------------------------------------------------------- #
# Antivirus (optionnel, recommandé en production)
# --------------------------------------------------------------------------- #
def validate_with_clamav(data: bytes, host: str = "127.0.0.1", port: int = 3310) -> None:
    """Analyse antivirus via ClamAV (démon clamd). pip install clamd.

    Si clamd n'est pas installé ou pas joignable, on LÈVE une erreur (on refuse plutôt
    que de laisser passer un fichier non analysé) : à vous de choisir de l'activer
    selon l'environnement (variable d'environnement, par exemple CLAMAV_ENABLED=1).
    """
    import clamd  # import local : dépendance optionnelle

    try:
        result = clamd.ClamdNetworkSocket(host, port).instream(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        raise UploadRejected("av_unavailable", "Analyse antivirus indisponible : fichier refusé par précaution.") from exc
    status, signature = result.get("stream", ("ERROR", None))
    if status == "FOUND":
        raise UploadRejected("virus", "Fichier refusé : un logiciel malveillant a été détecté.")
    if status != "OK":
        raise UploadRejected("av_unavailable", "Analyse antivirus impossible : fichier refusé par précaution.")
