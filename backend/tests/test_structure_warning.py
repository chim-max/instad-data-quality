"""« Structure du fichier à vérifier » : section C (détail), comparaison et rapport."""

from __future__ import annotations

import io

from app.services.structure_service import assess_structure

# Titre sur la première ligne : pandas prend ce titre pour l'en-tête → colonnes « Unnamed ».
TITLED_CSV = (
    "Suivi fournisseurs (fictif),,\n"
    "fournisseur,facture,montant\n"
    "FOURNISSEUR ALPHA,FAC-0001,120\n"
    "FOURNISSEUR BETA,FAC-0002,80\n"
)
CLEAN_CSV = "fournisseur,facture,montant\nFOURNISSEUR ALPHA,FAC-0001,120\nFOURNISSEUR BETA,FAC-0002,80\n"


def _create(client, text: str, **form) -> dict:
    res = client.post(
        "/api/v1/analyses",
        files={"file": ("suivi.csv", io.BytesIO(text.encode()), "text/csv")},
        data={k: str(v) for k, v in form.items()} or None,
    )
    assert res.status_code == 201, res.text
    return res.json()["analysis"]


def test_unnamed_columns_flag_structure_everywhere(client):
    analysis = _create(client, TITLED_CSV)
    assert analysis["columns"][1:] == ["Unnamed: 1", "Unnamed: 2"]
    check = analysis["structure_check"]
    assert check["doubtful"] is True
    assert "2 colonne(s) sur 3 sans nom" in check["reasons"][0]

    # Même avertissement relu sur la page, la comparaison et le rapport.
    aid = analysis["id"]
    assert client.get(f"/api/v1/analyses/{aid}").json()["structure_check"]["doubtful"] is True
    assert client.get(f"/api/v1/analyses/{aid}/comparison").json()["structure_check"]["doubtful"] is True
    report = client.get(f"/api/v1/analyses/{aid}/report?format=json")
    assert report.status_code == 200
    html = client.get(f"/api/v1/analyses/{aid}/report?format=html")
    assert "Structure du fichier à vérifier" in html.text


def test_clean_file_and_chosen_header_are_not_flagged(client):
    assert _create(client, CLEAN_CSV)["structure_check"] == {"doubtful": False, "reasons": []}
    fixed = _create(client, TITLED_CSV, header_row=2)
    assert fixed["columns"] == ["fournisseur", "facture", "montant"]
    assert fixed["structure_check"]["doubtful"] is False
    html = client.get(f"/api/v1/analyses/{fixed['id']}/report?format=html").text
    assert "Structure du fichier à vérifier" not in html


def test_rules_of_assessment():
    # Seuil : plus de 30 % de colonnes sans nom.
    assert not assess_structure(None, ["a", "b", "c", "Unnamed: 3"])["doubtful"]  # 25 %
    assert assess_structure(None, ["a", "b", "Unnamed: 2"])["doubtful"]  # 33 %
    # En-tête incertain, sauf s'il a été choisi par l'utilisateur.
    assert assess_structure({"header_confidence": "faible", "header_mode": "détectée", "header_row": 3}, ["a", "b"])[
        "doubtful"
    ]
    assert not assess_structure({"header_confidence": "faible", "header_mode": "choisie"}, ["a", "b"])["doubtful"]
    # Feuille d'une colonne alors qu'une autre feuille a un vrai tableau (feuille non choisie).
    sheets = [{"name": "recap", "data_rows": 12, "columns": 1}, {"name": "jan", "data_rows": 18, "columns": 8}]
    auto = {"sheet_name": "recap", "sheet_mode": "auto", "sheets": sheets}
    assert assess_structure(auto, ["MOIS"])["doubtful"]
    assert not assess_structure({**auto, "sheet_mode": "choisie"}, ["MOIS"])["doubtful"]


# ---------------------------------------------------------------- colonnes sans nom presque vides

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ROWS = 20


def _sheet(ws, named: int, unnamed: int, filled: bool) -> None:
    """`named` colonnes nommées, puis `unnamed` colonnes sans en-tête : remplies, ou une seule note."""
    ws.append([f"Colonne {i + 1}" for i in range(named)] + [None] * unnamed)
    for r in range(ROWS):
        side = [f"valeur {r}-{j}" for j in range(unnamed)] if filled else [None] * unnamed
        if not filled and r == 3:
            side = ["note"] * unnamed  # une seule case saisie sur 20 (95 % vides)
        ws.append([f"FOURNISSEUR {r}-{i}" for i in range(named)] + side)


def _inspect(client, layout: dict[str, tuple[int, int, bool]]) -> dict[str, dict]:
    import openpyxl

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, (named, unnamed, filled) in layout.items():
        _sheet(wb.create_sheet(name), named, unnamed, filled)
    out = io.BytesIO()
    wb.save(out)
    res = client.post("/api/v1/analyses/inspect", files={"file": ("suivi.xlsx", io.BytesIO(out.getvalue()), XLSX)})
    assert res.status_code == 200, res.text
    return {s["name"]: s["structure_check"] for s in res.json()["sheets"]}


def test_sparse_unnamed_columns_do_not_make_structure_doubtful(client):
    checks = _inspect(
        client,
        {
            "marges": (8, 3, False),  # 8 nommées + 3 colonnes de marge presque vides = correct
            "notes": (6, 4, False),  # 40 % sans nom, mais presque vides : correct (douteux avant)
            "trous": (2, 4, True),  # 4 colonnes sans nom remplies sur 6 : douteux
        },
    )
    assert checks["marges"] == {"doubtful": False, "reasons": []}
    assert checks["notes"] == {"doubtful": False, "reasons": []}
    assert checks["trous"]["doubtful"] is True
    assert "4 colonne(s) sur 6 sans nom" in checks["trous"]["reasons"][0]


def test_formula_only_unnamed_column_counts_as_empty():
    """Une colonne sans nom qui ne porte que des formules (résultat en cache) est une marge."""
    from app.services.structure_service import _Row, build_table

    header = _Row(1, ["Fournisseur", "Montant", None], [False, False, False])
    data = [_Row(r, [f"F{r}", 100 + r, 100 + r], [False, False, True]) for r in range(2, 2 + ROWS)]
    guess = build_table([header, *data], 0, "haute")
    assert guess.unnamed_columns == ["Sans en-tête (C)"]
    assert guess.sparse_columns == ["Sans en-tête (C)"]
    structure = {"header_confidence": "haute", "header_mode": "détectée", "unnamed_columns": guess.unnamed_columns}
    assert assess_structure(structure, guess.columns)["doubtful"]  # 1 sur 3 = 33 % sans l'exclusion
    assert not assess_structure({**structure, "sparse_columns": guess.sparse_columns}, guess.columns)["doubtful"]
