"""Inventaire local de fichiers SPSS (.sav) — MÉTADONNÉES UNIQUEMENT.

Ne lit pas / n'affiche pas le contenu des lignes (microdonnées).
Produit :
  - un CSV récapitulatif des fichiers
  - un CSV dictionnaire (variables) par fichier (optionnel agrégé)
  - un rapport Markdown lisible

Usage (PowerShell) :
  .\\.venv\\Scripts\\Activate.ps1
  $env:PYTHONPATH = \"$PWD\\backend\"
  python backend\\scripts\\inventory_sav_folder.py \"D:\\chemin\\vers\\tes_31_sav\"

Par défaut, cherche dans data/incoming_sav/ s'il existe.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pyreadstat

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = REPO_ROOT / "data" / "incoming_sav"
DEFAULT_OUT = REPO_ROOT / "data" / "exports" / "sav_inventory"


def _label_map(meta) -> dict[str, str | None]:
    names = list(getattr(meta, "column_names", None) or [])
    labels_raw = getattr(meta, "column_labels", None) or []
    if isinstance(labels_raw, dict):
        return {str(k): (str(v) if v is not None else None) for k, v in labels_raw.items()}
    return {
        str(name): (str(lbl) if lbl is not None else None)
        for name, lbl in zip(names, labels_raw)
    }


def inspect_sav(path: Path) -> tuple[dict, list[dict]]:
    """Return file summary + variable rows. Never returns microdata."""
    _, meta = pyreadstat.read_sav(path.as_posix(), metadataonly=True)

    names: list[str] = list(getattr(meta, "column_names", None) or [])
    labels = _label_map(meta)
    types_map = dict(getattr(meta, "readstat_variable_types", None) or {})
    orig_types = dict(getattr(meta, "original_variable_types", None) or {})
    value_labels = dict(getattr(meta, "variable_value_labels", None) or {})
    missing_user = dict(getattr(meta, "missing_user_values", None) or {})
    missing_ranges = dict(getattr(meta, "missing_ranges", None) or {})

    n_with_label = sum(1 for n in names if labels.get(str(n)))
    n_with_value_labels = sum(1 for n in names if value_labels.get(n))
    n_with_missing_def = sum(
        1 for n in names if missing_user.get(n) or missing_ranges.get(n)
    )

    file_row = {
        "fichier": path.name,
        "chemin": str(path.resolve()),
        "taille_ko": round(path.stat().st_size / 1024, 1),
        "lignes_meta": int(getattr(meta, "number_rows", 0) or 0),
        "colonnes": int(getattr(meta, "number_columns", 0) or len(names)),
        "vars_avec_libelle": n_with_label,
        "pct_libelles": round((n_with_label / len(names) * 100) if names else 0, 1),
        "vars_avec_codes": n_with_value_labels,
        "vars_manquants_definis": n_with_missing_def,
        "dictionnaire_embarque": "oui" if n_with_label or n_with_value_labels else "faible/absent",
        "file_label": getattr(meta, "file_label", None) or "",
        "notes": (getattr(meta, "notes", None) or "") if not isinstance(getattr(meta, "notes", None), list) else " | ".join(map(str, meta.notes)),
    }

    var_rows: list[dict] = []
    for name in names:
        vl = value_labels.get(name) or {}
        codes_txt = "; ".join(f"{k}={v}" for k, v in list(vl.items())[:30])
        if len(vl) > 30:
            codes_txt += f"; … (+{len(vl) - 30})"
        miss_parts: list[str] = []
        if missing_user.get(name):
            miss_parts.extend(str(x) for x in missing_user[name])
        if missing_ranges.get(name):
            miss_parts.append(str(missing_ranges[name]))
        var_rows.append(
            {
                "fichier": path.name,
                "variable": name,
                "libelle": labels.get(str(name)) or "",
                "type": str(types_map.get(name) or orig_types.get(name) or ""),
                "format_spss": str(orig_types.get(name) or ""),
                "nb_codes": len(vl),
                "codes_apercu": codes_txt,
                "manquants_definis": "; ".join(miss_parts),
            }
        )

    return file_row, var_rows


def guess_common_theme(all_var_names: list[str]) -> list[tuple[str, int]]:
    """Most frequent variable names across files (clue about survey family)."""
    counts = Counter(all_var_names)
    return counts.most_common(40)


def main() -> int:
    parser = argparse.ArgumentParser(description="Inventaire métadonnées .sav (sans microdonnées).")
    parser.add_argument(
        "dossier",
        nargs="?",
        default=str(DEFAULT_INPUT),
        help="Dossier contenant les .sav (défaut: data/incoming_sav)",
    )
    parser.add_argument(
        "--out",
        default=str(DEFAULT_OUT),
        help="Dossier de sortie des rapports",
    )
    args = parser.parse_args()

    folder = Path(args.dossier)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    if not folder.exists():
        print(f"Dossier introuvable : {folder}")
        print("Crée-le et copies-y tes .sav, ou passe le chemin en argument.")
        print(f"Exemple : python backend/scripts/inventory_sav_folder.py \"D:\\mes_sav\"")
        return 1

    files = sorted(folder.rglob("*.sav")) + sorted(folder.rglob("*.SAV"))
    # dedupe
    seen: set[Path] = set()
    unique: list[Path] = []
    for f in files:
        rp = f.resolve()
        if rp not in seen:
            seen.add(rp)
            unique.append(f)

    if not unique:
        print(f"Aucun .sav trouvé dans {folder}")
        return 1

    print(f"Inventaire de {len(unique)} fichier(s) dans {folder}")
    print("Mode : metadataonly — aucune ligne de données exportée.")

    file_rows: list[dict] = []
    var_rows: list[dict] = []
    errors: list[str] = []

    for path in unique:
        try:
            frow, vrows = inspect_sav(path)
            file_rows.append(frow)
            var_rows.extend(vrows)
            print(
                f"  OK  {path.name}  "
                f"({frow['lignes_meta']} × {frow['colonnes']})  "
                f"libellés={frow['pct_libelles']}%  "
                f"dict={frow['dictionnaire_embarque']}"
            )
        except Exception as exc:  # noqa: BLE001
            msg = f"{path.name}: {type(exc).__name__}: {exc}"
            errors.append(msg)
            print(f"  ERR {msg}")

    files_df = pd.DataFrame(file_rows)
    vars_df = pd.DataFrame(var_rows)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    files_csv = out_dir / f"inventaire_fichiers_{stamp}.csv"
    vars_csv = out_dir / f"inventaire_variables_{stamp}.csv"
    report_md = out_dir / f"rapport_inventaire_{stamp}.md"

    files_df.to_csv(files_csv, index=False, encoding="utf-8-sig")
    vars_df.to_csv(vars_csv, index=False, encoding="utf-8-sig")

    common = guess_common_theme(vars_df["variable"].tolist()) if not vars_df.empty else []
    with_dict = int((files_df["dictionnaire_embarque"] == "oui").sum()) if not files_df.empty else 0
    weak_dict = int((files_df["dictionnaire_embarque"] != "oui").sum()) if not files_df.empty else 0

    lines = [
        "# Rapport d’inventaire SPSS (métadonnées seules)",
        "",
        f"- Généré : `{stamp}` (UTC)",
        f"- Dossier source : `{folder.resolve()}`",
        f"- Fichiers lus : **{len(file_rows)}** / {len(unique)}",
        f"- Erreurs de lecture : **{len(errors)}**",
        f"- Fichiers avec dictionnaire embarqué utile : **{with_dict}**",
        f"- Fichiers à dictionnaire faible/absent : **{weak_dict}**",
        "",
        "## Ce que ça veut dire",
        "",
        "Un fichier `.sav` **peut déjà contenir** le dictionnaire (libellés de variables,",
        "libellés de valeurs, manquants définis). Tu n’as pas forcément besoin d’un Word/Excel séparé.",
        "",
        "- **dictionnaire_embarque = oui** → tu peux démarrer l’exploration Phase 2 sur ce fichier.",
        "- **faible/absent** → noms techniques seulement ; il faudra un dictionnaire externe ou l’enquête d’origine.",
        "",
        "## Fichiers",
        "",
        "| Fichier | Lignes | Colonnes | % libellés | Codes | Manquants déf. | Dict |",
        "|---------|--------|----------|------------|-------|----------------|------|",
    ]
    for row in file_rows:
        lines.append(
            f"| `{row['fichier']}` | {row['lignes_meta']} | {row['colonnes']} | "
            f"{row['pct_libelles']}% | {row['vars_avec_codes']} | "
            f"{row['vars_manquants_definis']} | {row['dictionnaire_embarque']} |"
        )

    lines.extend(["", "## Variables les plus fréquentes (indice d’enquête)", ""])
    if common:
        lines.append("| Variable | Nb de fichiers où elle apparaît |")
        lines.append("|----------|----------------------------------|")
        for name, count in common[:25]:
            lines.append(f"| `{name}` | {count} |")
    else:
        lines.append("_Aucune variable listée._")

    if errors:
        lines.extend(["", "## Erreurs", ""])
        for err in errors:
            lines.append(f"- {err}")

    lines.extend(
        [
            "",
            "## Fichiers générés",
            "",
            f"- `{files_csv.name}` — 1 ligne par .sav",
            f"- `{vars_csv.name}` — 1 ligne par variable (pas de microdonnées)",
            "",
            "## Prochaine étape recommandée",
            "",
            "1. Ouvre le CSV fichiers, trie par `% libellés` décroissant.",
            "2. Choisis **1 à 3** fichiers riches en libellés comme pilotes Phase 2.",
            "3. Importe-les dans l’app (Nouvelle analyse) et ouvre le **Dictionnaire des variables**.",
            "4. Note les règles métier évidentes (listes de codes, manquants 99/9, âges, etc.).",
            "5. Ne commence PAS la Phase 2 sur les 31 d’un coup.",
            "",
        ]
    )
    report_md.write_text("\n".join(lines), encoding="utf-8")

    print("")
    print("Termine.")
    print(f"  CSV fichiers   : {files_csv}")
    print(f"  CSV variables  : {vars_csv}")
    print(f"  Rapport MD     : {report_md}")
    return 0 if not errors or file_rows else 2


if __name__ == "__main__":
    sys.exit(main())
