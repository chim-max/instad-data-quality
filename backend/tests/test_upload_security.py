"""Tests de sécurité : fichiers piégés, limites, injection de formules, en-têtes HTTP.

Chaque fichier refusé doit l'être AVANT toute lecture par pandas / pyreadstat, avec un
code stable et un message en français, et sans laisser de fichier sur le disque.
"""

from __future__ import annotations

import io
import time
import zipfile
from pathlib import Path

import pandas as pd
import pyreadstat
import pytest

from app.core.upload_security import neutralize_formulas, validate_upload
from app.services import analysis_service as analysis_module
from app.services.report_service import ReportService

API = "/api/v1/analyses"
PRE = "/api/v1/preprocessing"


# --------------------------------------------------------------------------- #
# Utilitaires
# --------------------------------------------------------------------------- #
def _post(client, name: str, data: bytes, url: str = API, mime: str = "application/octet-stream"):
    return client.post(url, files={"file": (name, data, mime)})


def _code(response) -> str:
    return response.json()["detail"]["code"]


def _assert_nothing_stored(settings) -> None:
    assert list(settings.originals_dir.iterdir()) == []
    assert list(settings.working_dir.iterdir()) == []


def _xlsx_bytes(extra: dict[str, bytes] | None = None, compress: bool = True) -> bytes:
    """Classeur minimal ; `extra` ajoute des entrées internes (macro, chemin piégé…)."""
    buf = io.BytesIO()
    pd.DataFrame({"a": [1, 2], "b": ["x", "y"]}).to_excel(buf, index=False, engine="openpyxl")
    if not extra:
        return buf.getvalue()
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    method = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
    with zipfile.ZipFile(out, "w", method) as zf:
        for info in src.infolist():
            zf.writestr(info.filename, src.read(info.filename))
        for name, payload in extra.items():
            zf.writestr(name, payload)
    return out.getvalue()


def _csv_bytes() -> bytes:
    return b"identifiant,age,region\nA1,30,Arta\nA2,40,Obock\nA3,25,Tadjourah\n"


def _sav_bytes(tmp_path: Path) -> bytes:
    path = tmp_path / "ok.sav"
    pyreadstat.write_sav(pd.DataFrame({"id": [1, 2, 3], "age": [30.0, 40.0, 25.0]}), str(path))
    return path.read_bytes()


# --------------------------------------------------------------------------- #
# Fichiers refusés (route d'analyse)
# --------------------------------------------------------------------------- #
def test_exe_renamed_to_csv_rejected(client, tmp_data_dirs):
    exe = b"MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff" + b"\x00" * 200
    response = _post(client, "donnees.csv", exe)
    assert response.status_code == 422
    assert _code(response) in {"binary_csv", "disguised"}
    assert response.json()["detail"]["message"]  # message affichable en français
    _assert_nothing_stored(tmp_data_dirs)


def test_script_disguised_as_csv_rejected(client, tmp_data_dirs):
    response = _post(client, "donnees.csv", b"#!/bin/sh\nrm -rf /\n")
    assert response.status_code == 422
    assert _code(response) == "disguised"
    _assert_nothing_stored(tmp_data_dirs)


def test_zip_bomb_xlsx_rejected(client, tmp_data_dirs):
    # 1,5 Mo de zéros compressés en quelques Ko : taux de compression > 100.
    bomb = _xlsx_bytes({"xl/media/bombe.bin": b"\x00" * 1_500_000})
    assert len(bomb) < 100_000
    response = _post(client, "classeur.xlsx", bomb)
    assert response.status_code == 422
    assert _code(response) == "zip_bomb"
    _assert_nothing_stored(tmp_data_dirs)


def test_xlsx_with_macro_rejected(client, tmp_data_dirs):
    response = _post(client, "classeur.xlsx", _xlsx_bytes({"xl/vbaProject.bin": b"Attribute VB_Name"}))
    assert response.status_code == 422
    assert _code(response) == "macro_or_embedded"
    _assert_nothing_stored(tmp_data_dirs)


def test_xlsx_zip_slip_rejected(client, tmp_data_dirs):
    response = _post(client, "classeur.xlsx", _xlsx_bytes({"../../evil.txt": b"pwned"}))
    assert response.status_code == 422
    assert _code(response) == "zip_path"
    _assert_nothing_stored(tmp_data_dirs)


def test_zip_without_workbook_rejected(client, tmp_data_dirs):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("readme.txt", "pas un classeur")
    response = _post(client, "classeur.xlsx", buf.getvalue())
    assert response.status_code == 422
    assert _code(response) == "bad_xlsx"


def test_oversize_file_rejected_413(client, tmp_data_dirs):
    # conftest : limite à 2 Mo pour les tests.
    big = b"a,b\n" + b"1,2\n" * (tmp_data_dirs.max_upload_bytes // 4 + 10)
    response = _post(client, "gros.csv", big, mime="text/csv")
    assert response.status_code == 413
    assert _code(response) == "too_large"
    _assert_nothing_stored(tmp_data_dirs)


def test_empty_file_rejected(client, tmp_data_dirs):
    response = _post(client, "vide.csv", b"", mime="text/csv")
    assert response.status_code == 422
    assert _code(response) == "empty"


def test_sav_with_wrong_magic_rejected(client, tmp_data_dirs):
    response = _post(client, "enquete.sav", b"identifiant,age\n1,30\n")
    assert response.status_code == 422
    assert _code(response) == "bad_magic"
    _assert_nothing_stored(tmp_data_dirs)


def test_xls_with_wrong_magic_rejected(client):
    # .xls n'est accepté que par le prétraitement (l'analyse refuse l'extension).
    response = _post(client, "ancien.xls", b"PK\x03\x04 faux classeur", url=PRE)
    assert response.status_code == 422
    assert _code(response) == "bad_magic"
    assert validate_upload  # la même fonction sert aux deux routes


def test_path_traversal_filename_is_display_only(client, tmp_data_dirs):
    response = _post(client, "../../etc/passwd.csv", _csv_bytes(), mime="text/csv")
    assert response.status_code == 201, response.text
    assert response.json()["analysis"]["original_filename"] == "passwd.csv"
    stored = list(tmp_data_dirs.originals_dir.iterdir())
    assert len(stored) == 1 and stored[0].name != "passwd.csv"
    assert not (tmp_data_dirs.data_root.parent / "etc").exists()


# --------------------------------------------------------------------------- #
# Fichiers valides toujours acceptés
# --------------------------------------------------------------------------- #
def test_valid_csv_xlsx_sav_accepted(client, tmp_path):
    for name, data in (
        ("ok.csv", _csv_bytes()),
        ("ok.xlsx", _xlsx_bytes()),
        ("ok.sav", _sav_bytes(tmp_path)),
    ):
        response = _post(client, name, data)
        assert response.status_code == 201, (name, response.text)
        assert response.json()["analysis"]["row_count"] in (2, 3)


def test_valid_files_accepted_by_preprocessing(client):
    for name, data in (("ok.csv", _csv_bytes()), ("ok.xlsx", _xlsx_bytes())):
        response = _post(client, name, data, url=PRE)
        assert response.status_code == 201, (name, response.text)


def test_preprocessing_rejects_disguised_file(client):
    response = _post(client, "donnees.csv", b"MZ\x00\x00binaire", url=PRE)
    assert response.status_code == 422
    assert _code(response) == "binary_csv"


# --------------------------------------------------------------------------- #
# Injection de formules à l'export
# --------------------------------------------------------------------------- #
FORMULA_CSV = (
    "identifiant,commentaire,solde\n"
    'A1,"=HYPERLINK(""http://evil"",""clic"")",-5\n'
    "A2,+cmd|' /C calc'!A0,10\n"
    "A3,@SUM(1+1),-2.5\n"
    "A4,texte normal,7\n"
).encode()


def test_formula_cells_neutralized_in_corrected_csv(client):
    created = _post(client, "formules.csv", FORMULA_CSV, mime="text/csv")
    assert created.status_code == 201, created.text
    analysis_id = created.json()["analysis"]["id"]

    download = client.get(f"{API}/{analysis_id}/working-copy/download")
    assert download.status_code == 200
    exported = pd.read_csv(io.BytesIO(download.content), encoding="utf-8-sig", dtype=str)
    comments = exported["commentaire"].tolist()
    assert comments[0].startswith("'=")
    assert comments[1].startswith("'+")
    assert comments[2].startswith("'@")
    assert comments[3] == "texte normal"
    # Les nombres négatifs ne sont pas touchés.
    assert exported["solde"].tolist()[0] in ("-5", "-5.0")

    # L'original, lui, n'est jamais modifié.
    assert client.get(f"{API}/{analysis_id}/integrity").json()["original_preserved"] is True


def test_formula_cells_neutralized_in_preprocessing_download(client):
    created = _post(client, "formules.csv", FORMULA_CSV, url=PRE, mime="text/csv")
    assert created.status_code == 201, created.text
    sid = created.json()["session_id"]
    download = client.get(f"{PRE}/{sid}/cleaned")
    assert download.status_code == 200
    assert "\n'=HYPERLINK" not in download.text  # cellule non exécutable…
    assert "'=HYPERLINK" in download.text  # …mais la donnée reste lisible


def test_neutralize_formulas_unit():
    df = pd.DataFrame({"=col": ["=1+2", "-5", "ok", "@SUM(A1)", "-x", None]})
    out = neutralize_formulas(df)
    assert list(out.columns) == ["'=col"]
    assert out.iloc[:, 0].tolist()[:5] == ["'=1+2", "-5", "ok", "'@SUM(A1)", "'-x"]
    assert df.iloc[0, 0] == "=1+2"  # copie : le DataFrame source n'est pas modifié


# --------------------------------------------------------------------------- #
# Limites contre l'épuisement des ressources
# --------------------------------------------------------------------------- #
def test_too_many_columns_rejected_and_cleaned(client, tmp_data_dirs, monkeypatch):
    monkeypatch.setattr(tmp_data_dirs, "max_columns", 2)
    response = _post(client, "large.csv", _csv_bytes(), mime="text/csv")
    assert response.status_code == 422
    assert _code(response) == "too_many_columns"
    _assert_nothing_stored(tmp_data_dirs)


def test_too_many_rows_rejected(client, tmp_data_dirs, monkeypatch):
    monkeypatch.setattr(tmp_data_dirs, "max_rows", 2)
    response = _post(client, "long.csv", _csv_bytes(), mime="text/csv")
    assert response.status_code == 422
    assert _code(response) == "too_many_rows"
    _assert_nothing_stored(tmp_data_dirs)


def test_concurrent_analyses_limited(client, tmp_data_dirs):
    slots = analysis_module._analysis_slots(tmp_data_dirs.max_concurrent_analyses)
    taken = 0
    while slots.acquire(blocking=False):
        taken += 1
    try:
        response = _post(client, "ok.csv", _csv_bytes(), mime="text/csv")
        assert response.status_code == 429
        assert _code(response) == "too_many_analyses"
        _assert_nothing_stored(tmp_data_dirs)
    finally:
        for _ in range(taken):
            slots.release()


def test_analysis_timeout(client, tmp_data_dirs, monkeypatch):
    monkeypatch.setattr(tmp_data_dirs, "analysis_timeout_seconds", 0.2)
    original = analysis_module.AnalysisService._compute

    def slow(self, stored, *args, **kwargs):
        time.sleep(0.6)
        return original(self, stored, *args, **kwargs)

    monkeypatch.setattr(analysis_module.AnalysisService, "_compute", slow)
    response = _post(client, "ok.csv", _csv_bytes(), mime="text/csv")
    assert response.status_code == 504
    assert _code(response) == "analysis_timeout"
    _assert_nothing_stored(tmp_data_dirs)
    time.sleep(0.6)  # laisse le thread finir et libérer son créneau


def test_unreadable_file_gives_generic_error(client, tmp_data_dirs):
    # Texte valide pour la validation, mais illisible pour pandas.
    response = _post(client, "casse.csv", b'"a,"b\n"""\n\x01', mime="text/csv")
    if response.status_code == 201:
        pytest.skip("pandas a réussi à lire ce contenu")
    assert response.status_code in (400, 422)
    body = response.text
    assert "Traceback" not in body and str(tmp_data_dirs.data_root) not in body


def test_preprocessing_sessions_expire():
    from app.services.preprocessing_service import PreprocessingService, SessionNotFound

    service = PreprocessingService(ttl_seconds=0.05)
    sid = service.create(_csv_bytes(), "ok.csv")["session_id"]
    service.size(sid)
    time.sleep(0.1)
    with pytest.raises(SessionNotFound):
        service.size(sid)


def test_old_exports_are_purged(tmp_data_dirs):
    from app.services.file_service import FileService

    old = tmp_data_dirs.exports_dir / "vieux.csv"
    old.write_text("a\n1\n")
    past = time.time() - (tmp_data_dirs.temp_ttl_minutes + 5) * 60
    import os

    os.utime(old, (past, past))
    keep = tmp_data_dirs.exports_dir / ".gitkeep"
    keep.write_text("")
    os.utime(keep, (past, past))
    fresh = tmp_data_dirs.exports_dir / "recent.csv"
    fresh.write_text("a\n1\n")
    assert FileService(tmp_data_dirs).purge_old_exports() == 1
    assert not old.exists() and fresh.exists() and keep.exists()


# --------------------------------------------------------------------------- #
# Durcissement de l'API
# --------------------------------------------------------------------------- #
def test_rate_limit_on_upload(client, tmp_data_dirs, monkeypatch):
    monkeypatch.setattr(tmp_data_dirs, "rate_limit_upload", "2/minute")
    codes = [_post(client, "ok.csv", _csv_bytes(), mime="text/csv").status_code for _ in range(3)]
    assert codes[:2] == [201, 201]
    assert codes[2] == 429


def test_security_headers_on_api(client):
    response = client.get("/api/v1/health")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Frame-Options"] == "DENY"


def test_gradio_keeps_frame_rules_only(client):
    response = client.get("/preprocessing/", follow_redirects=True)
    csp = response.headers.get("Content-Security-Policy", "")
    assert csp.startswith("frame-ancestors")
    assert "X-Frame-Options" not in response.headers


def test_cors_only_frontend_origin(client):
    allowed = client.get("/api/v1/health", headers={"Origin": "http://localhost:3000"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"
    denied = client.get("/api/v1/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in denied.headers


def test_cors_wildcard_refused(monkeypatch):
    from pydantic import ValidationError

    from app.core.config import Settings

    monkeypatch.setenv("FRONTEND_ORIGINS", "*")
    with pytest.raises(ValidationError):
        Settings()


def test_unexpected_error_is_generic(tmp_data_dirs):
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app()

    @app.get("/api/v1/boom")
    def boom():
        raise RuntimeError(f"secret {tmp_data_dirs.data_root}")

    with TestClient(app, raise_server_exceptions=False) as test_client:
        response = test_client.get("/api/v1/boom")
    assert response.status_code == 500
    assert response.json()["detail"]["message"] == "Erreur interne du serveur."
    assert "secret" not in response.text and "Traceback" not in response.text


def test_html_report_escapes_values():
    payload = {
        "analysis": {
            "original_filename": "<script>alert(1)</script>.csv",
            "quality_score": 80,
            "sha256": "abc",
            "row_count": 1,
            "column_count": 1,
        },
        "anomaly_totals": {"total": 1, "errors": 1, "to_verify": 0, "by_category": {"<img src=x onerror=alert(1)>": 1}},
        "decisions": [{"decision": "approve", "anomaly_id": "1", "decided_by": "<b>moi</b>"}],
        "generated_at": "2026-01-01",
        "version": "1",
    }
    page = ReportService._to_html(payload)
    assert "<script>" not in page and "<img" not in page and "<b>moi" not in page
    assert "&lt;script&gt;" in page
    assert "onclick" not in page
