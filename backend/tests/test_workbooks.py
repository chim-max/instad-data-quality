"""Classeurs multi-feuilles : une analyse par feuille, un seul original, reprise d'une feuille en échec.

Données 100 % fictives : 3 feuilles (deux tableaux, une vide).
"""

from __future__ import annotations

import hashlib
import io
import json

import openpyxl
import pytest

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
HEADERS = ["Nom du fournisseur", "Numéro de facture", "Montant facturé", "Montant payé"]


def _sheet(ws, title: str, rows: list[tuple]) -> None:
    ws["A2"] = title
    for col, name in enumerate(HEADERS, start=1):
        ws.cell(row=5, column=col, value=name)
    for r, values in enumerate(rows, start=6):
        for col, value in enumerate(values, start=1):
            ws.cell(row=r, column=col, value=value)


def workbook_bytes() -> bytes:
    wb = openpyxl.Workbook()
    jan = wb.active
    jan.title = "jan"
    _sheet(jan, "SUIVI JANVIER (FICTIF)", [
        ("FOURNISSEUR ALPHA", "FAC-0001", 120.0, 120.0),
        ("FOURNISSEUR BETA", "FAC-0002", 80.5, 0.0),
        ("FOURNISSEUR GAMMA", "FAC-0003", 42.0, 42.0),
    ])
    fev = wb.create_sheet("fev")
    _sheet(fev, "SUIVI FÉVRIER (FICTIF)", [
        ("FOURNISSEUR DELTA", "FAC-0101", 300.0, 150.0),
        ("FOURNISSEUR ALPHA", "FAC-0102", 99.9, 99.9),
    ])
    wb.create_sheet("vide")  # aucune donnée
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


@pytest.fixture(autouse=True)
def inline_jobs(monkeypatch):
    """Analyse des feuilles exécutée directement (la base de test partage une seule connexion)."""
    from app.services import workbook_service

    monkeypatch.setattr(workbook_service, "_spawn", lambda target, args, name: target(*args))


def _post(client, sheets, data: bytes | None = None, name: str = "suivi.xlsx", mime: str = XLSX, raw=None):
    return client.post(
        "/api/v1/workbooks",
        files={"file": (name, io.BytesIO(data if data is not None else workbook_bytes()), mime)},
        data={"sheets": raw if raw is not None else json.dumps(sheets)},
    )


def _overview(client, workbook_id: str) -> dict:
    res = client.get(f"/api/v1/workbooks/{workbook_id}")
    assert res.status_code == 200, res.text
    return res.json()


def test_each_sheet_is_its_own_analysis_with_one_original(client, tmp_data_dirs):
    data = workbook_bytes()
    res = _post(client, [{"name": "jan"}, {"name": "fev"}], data)
    assert res.status_code == 202, res.text
    workbook_id = res.json()["workbook_id"]

    view = _overview(client, workbook_id)
    assert view["status"] == "terminé"
    sheets = {s["name"]: s for s in view["sheets"]}
    assert [s["name"] for s in view["sheets"]] == ["jan", "fev", "vide"]
    assert sheets["jan"]["status"] == sheets["fev"]["status"] == "analysée"
    assert sheets["vide"]["status"] == "non analysée" and sheets["vide"]["reason"] == "feuille vide"
    assert (view["done"], view["total"]) == (2, 2)
    assert (sheets["jan"]["rows"], sheets["fev"]["rows"]) == (3, 2)
    assert view["total_rows"] == 5  # lignes + lignes, jamais de cellules additionnées
    assert view["lowest_score_sheet"] in {"jan", "fev"}
    assert view["original_preserved"] is True

    # Chaque feuille est une analyse ordinaire, rattachée au classeur.
    sha = hashlib.sha256(data).hexdigest()
    for name in ("jan", "fev"):
        detail = client.get(f"/api/v1/analyses/{sheets[name]['analysis_id']}").json()
        assert detail["workbook_id"] == workbook_id and detail["sheet_name"] == name
        assert detail["columns"] == HEADERS
        assert detail["sha256"] == sha
        assert client.get(f"/api/v1/analyses/{detail['id']}/integrity").json()["original_preserved"] is True

    # Un seul original (octets identiques à l'envoi) ; copies de travail à nom uuid, une par feuille.
    originals = list(tmp_data_dirs.originals_dir.iterdir())
    assert len(originals) == 1 and originals[0].read_bytes() == data
    working = sorted(p.name for p in tmp_data_dirs.working_dir.iterdir())
    assert len(working) == 2
    assert all("jan" not in n and "fev" not in n for n in working)


def test_selected_empty_sheet_is_marked_not_analysed(client):
    res = _post(client, [{"name": "jan"}, {"name": "vide"}])
    assert res.status_code == 202, res.text
    sheets = {s["name"]: s for s in _overview(client, res.json()["workbook_id"])["sheets"]}
    assert sheets["jan"]["status"] == "analysée"
    assert sheets["vide"]["status"] == "non analysée"
    assert "vide" in sheets["vide"]["reason"]
    assert sheets["vide"]["analysis_id"] is None


def test_forced_failure_then_retry(client, monkeypatch):
    from app.services.analysis_service import AnalysisService

    real = AnalysisService._compute
    calls = {"fev": 0}

    def flaky(self, stored, *args, **kwargs):
        structure = args[4] if len(args) > 4 else kwargs.get("structure_override")
        if structure and structure.get("sheet_name") == "fev":
            calls["fev"] += 1
            if calls["fev"] == 1:
                raise RuntimeError("panne simulée")
        return real(self, stored, *args, **kwargs)

    monkeypatch.setattr(AnalysisService, "_compute", flaky)
    res = _post(client, [{"name": "jan"}, {"name": "fev"}])
    workbook_id = res.json()["workbook_id"]
    sheets = {s["name"]: s for s in _overview(client, workbook_id)["sheets"]}
    assert sheets["jan"]["status"] == "analysée"
    assert sheets["fev"]["status"] == "échec" and "relancez" in sheets["fev"]["reason"]

    # Une feuille analysée ne se relance pas ; la feuille en échec, si.
    assert client.post(f"/api/v1/workbooks/{workbook_id}/sheets/0/retry").status_code == 409
    retried = client.post(f"/api/v1/workbooks/{workbook_id}/sheets/1/retry")
    assert retried.status_code == 200, retried.text
    view = _overview(client, workbook_id)
    sheets = {s["name"]: s for s in view["sheets"]}
    assert sheets["fev"]["status"] == "analysée" and sheets["fev"]["rows"] == 2
    assert view["status"] == "terminé"


def test_upload_checks_and_sheet_names(client, tmp_data_dirs):
    # Noms de feuilles : vérifiés contre le fichier, jamais utilisés dans un chemin.
    for sheets, code in (
        ([{"name": "jan"}, {"name": "../../secret"}], "unknown_sheet"),
        ([{"name": "jan"}], "too_few_sheets"),
    ):
        res = _post(client, sheets)
        assert res.status_code == 422 and res.json()["detail"]["code"] == code
    assert _post(client, None, raw="pas du json").json()["detail"]["code"] == "bad_sheets"
    many = [{"name": f"f{i}"} for i in range(21)]
    assert _post(client, many).json()["detail"]["code"] == "too_many_sheets"
    bad_header = [{"name": "jan", "header_row": 0}, {"name": "fev"}]
    assert _post(client, bad_header).json()["detail"]["code"] == "bad_header_row"
    # Mêmes contrôles d'envoi que POST /analyses : faux .xlsx refusé, CSV refusé ici.
    assert _post(client, [{"name": "a"}, {"name": "b"}], b"ceci n'est pas un classeur").status_code in {400, 415, 422}
    csv = _post(client, [{"name": "a"}, {"name": "b"}], b"a,b\n1,2\n", "x.csv", "text/csv")
    assert csv.status_code == 422 and csv.json()["detail"]["code"] == "workbook_xlsx_only"
    # Rien n'est resté sur le disque après ces refus.
    assert list(tmp_data_dirs.originals_dir.iterdir()) == []
    assert list(tmp_data_dirs.working_dir.iterdir()) == []


def test_interrupted_workbook_is_marked_failed(client, tmp_data_dirs):
    from app.database.session import get_db
    from app.models.analysis import Workbook

    db = next(client.app.dependency_overrides[get_db]())
    sheets = [
        {"index": 0, "name": "jan", "selected": True, "status": "en cours", "reason": None, "header_row": None,
         "analysis_id": None},
    ]
    db.add(Workbook(id="wb-interrompu", original_filename="x.xlsx", stored_filename="x.xlsx",
                    original_path=str(tmp_data_dirs.originals_dir / "absent.xlsx"), sha256="0" * 64,
                    file_size_bytes=1, mime_hint=XLSX, status="en cours", sheets_json=json.dumps(sheets)))
    db.commit()
    view = _overview(client, "wb-interrompu")
    assert view["status"] == "terminé"
    assert view["sheets"][0]["status"] == "échec" and "interrompue" in view["sheets"][0]["reason"]


def test_single_file_analysis_has_no_workbook(client):
    res = client.post(
        "/api/v1/analyses", files={"file": ("a.csv", io.BytesIO(b"id,v\n1,2\n2,3\n"), "text/csv")}
    )
    assert res.status_code == 201, res.text
    assert res.json()["analysis"]["workbook_id"] is None


def test_report_and_comparison_name_the_sheet(client):
    created = _post(client, [{"name": "jan"}, {"name": "fev"}]).json()
    fev = next(s for s in _overview(client, created["workbook_id"])["sheets"] if s["name"] == "fev")
    aid = fev["analysis_id"]

    report = client.get(f"/api/v1/analyses/{aid}/report", params={"format": "json"}).json()["analysis"]
    assert report["sheet_name"] == "fev" and report["workbook_id"] == created["workbook_id"]
    html = client.get(f"/api/v1/analyses/{aid}/report", params={"format": "html"}).text
    assert "<strong>Feuille :</strong> fev" in html

    comparison = client.get(f"/api/v1/analyses/{aid}/comparison").json()
    assert comparison["sheet_name"] == "fev" and comparison["workbook_id"] == created["workbook_id"]
    assert "Feuille" in client.get(f"/api/v1/analyses/{aid}/comparison/report").text


def test_single_excel_file_report_and_comparison_unchanged(client):
    """Fichier Excel analysé seul : aucun champ ni ligne « Feuille » (affichage identique à avant)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "jan"
    ws.append(["id", "montant"])
    for i in range(1, 6):
        ws.append([i, 10 * i])
    buf = io.BytesIO()
    wb.save(buf)
    res = client.post("/api/v1/analyses", files={"file": ("seul.xlsx", io.BytesIO(buf.getvalue()), XLSX)})
    assert res.status_code == 201, res.text
    aid = res.json()["analysis"]["id"]
    assert res.json()["analysis"]["sheet_name"] is None

    report = client.get(f"/api/v1/analyses/{aid}/report", params={"format": "json"}).json()["analysis"]
    assert "sheet_name" not in report and "workbook_id" not in report
    html = client.get(f"/api/v1/analyses/{aid}/report", params={"format": "html"}).text
    assert "Feuille :" not in html and "<title>Rapport — seul.xlsx</title>" in html

    comparison = client.get(f"/api/v1/analyses/{aid}/comparison").json()
    assert "sheet_name" not in comparison and "workbook_id" not in comparison
    assert "Feuille" not in client.get(f"/api/v1/analyses/{aid}/comparison/report").text
