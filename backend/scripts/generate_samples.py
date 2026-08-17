"""Generate synthetic Djibouti statistical collection samples (fictional, non-confidential)."""

from __future__ import annotations

import random
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLES = REPO_ROOT / "data" / "samples"

REGIONS = [
    "Djibouti",
    "Ali Sabieh",
    "Dikhil",
    "Tadjourah",
    "Obock",
    "Arta",
]
SEXES = ["Homme", "Femme"]
STATUTS = ["Actif", "Inactif", "Étudiant", "Retraité"]


def build_clean(n: int = 320, seed: int = 42) -> pd.DataFrame:
    rng = random.Random(seed)
    rows = []
    for i in range(1, n + 1):
        age = rng.randint(18, 75)
        statut = rng.choice(STATUTS)
        if statut == "Étudiant":
            age = rng.randint(18, 28)
            revenu = rng.randint(0, 80_000)
        elif statut == "Retraité":
            age = rng.randint(60, 75)
            revenu = rng.randint(40_000, 180_000)
        else:
            revenu = rng.randint(50_000, 450_000)
        rows.append(
            {
                "identifiant": f"DJ-{i:04d}",
                "region": rng.choice(REGIONS),
                "sexe": rng.choice(SEXES),
                "age": age,
                "date_collecte": f"2025-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
                "statut": statut,
                "revenu": revenu,
                "taille_menage": rng.randint(1, 10),
            }
        )
    return pd.DataFrame(rows)


def inject_anomalies(df: pd.DataFrame, seed: int = 99) -> tuple[pd.DataFrame, dict]:
    """
    Inject documented anomalies into a copy of the clean frame.

    Targets:
    - 15 missing values
    - 8 duplicate rows (exact)
    - 6 invalid regions
    - 5 bad dates
    - 5 impossible ages
    - 6 atypical incomes
    - several cross-column inconsistencies
    """
    rng = random.Random(seed)
    dirty = df.copy().reset_index(drop=True)
    doc: dict = {
        "missing": [],
        "duplicates": [],
        "invalid_regions": [],
        "bad_dates": [],
        "impossible_ages": [],
        "atypical_incomes": [],
        "inconsistencies": [],
    }

    # --- 15 missing values across columns ---
    missing_plan = (
        [("region", 3), ("sexe", 2), ("age", 3), ("revenu", 3), ("statut", 2), ("taille_menage", 2)]
    )
    used_rows: set[int] = set()
    for col, count in missing_plan:
        for _ in range(count):
            r = rng.randint(0, len(dirty) - 1)
            while r in used_rows:
                r = rng.randint(0, len(dirty) - 1)
            used_rows.add(r)
            dirty.at[r, col] = pd.NA
            doc["missing"].append({"row": r, "column": col})

    # --- 8 duplicate rows: copy 8 existing rows onto unused indices ---
    # Create 4 pairs by appending 4 full duplicate rows + overwriting 4 others
    # Simpler: duplicate 4 source rows twice each into new appended rows → 8 duplicate rows in groups
    # Spec: 8 duplicates — we append 8 rows that are exact copies of existing ones
    sources = rng.sample(range(20, 60), 8)
    for src in sources:
        dirty = pd.concat([dirty, dirty.iloc[[src]]], ignore_index=True)
        doc["duplicates"].append({"source_row": src, "duplicated_as": len(dirty) - 1})

    # --- 6 invalid regions ---
    bad_regions = ["Paris", "Addis", "Unknown", "Nairobi", "xyz", "Région X"]
    for i, region in enumerate(bad_regions):
        r = 70 + i
        dirty.at[r, "region"] = region
        doc["invalid_regions"].append({"row": r, "value": region})

    # --- 5 bad dates ---
    bad_dates = ["32/01/2025", "2025-13-01", "01-02-25", "not-a-date", "2025/02/30"]
    for i, value in enumerate(bad_dates):
        r = 90 + i
        dirty.at[r, "date_collecte"] = value
        doc["bad_dates"].append({"row": r, "value": value})

    # --- 5 impossible ages ---
    impossible = [-3, 0, 150, 200, 999]
    for i, age in enumerate(impossible):
        r = 100 + i
        dirty.at[r, "age"] = age
        doc["impossible_ages"].append({"row": r, "value": age})

    # --- 6 atypical incomes ---
    atypical = [5, 12, 2_500_000, 3_000_000, 4_500_000, 9_999_999]
    for i, revenu in enumerate(atypical):
        r = 110 + i
        dirty.at[r, "revenu"] = revenu
        doc["atypical_incomes"].append({"row": r, "value": revenu})

    # --- Cross-column inconsistencies ---
    # Retraité too young
    dirty.at[120, "statut"] = "Retraité"
    dirty.at[120, "age"] = 25
    doc["inconsistencies"].append(
        {"row": 120, "rule": "retraite_age_min", "detail": "Retraité âgé de 25 ans"}
    )
    # Étudiant too old
    dirty.at[121, "statut"] = "Étudiant"
    dirty.at[121, "age"] = 70
    doc["inconsistencies"].append(
        {"row": 121, "rule": "etudiant_age_max", "detail": "Étudiant âgé de 70 ans"}
    )
    # Household size 0
    dirty.at[122, "taille_menage"] = 0
    doc["inconsistencies"].append(
        {"row": 122, "rule": "taille_menage_positive", "detail": "Taille du ménage = 0"}
    )
    # Negative income with Actif
    dirty.at[123, "statut"] = "Actif"
    dirty.at[123, "revenu"] = -5000
    doc["inconsistencies"].append(
        {"row": 123, "rule": "revenu_non_negatif", "detail": "Revenu négatif pour un actif"}
    )

    return dirty, doc


def build_spss_demo() -> Path:
    """Small non-confidential .sav with labels and defined missings for exploratory demo."""
    import pyreadstat
    from pyreadstat.pyclasses import MissingRange

    df = pd.DataFrame(
        {
            "identifiant": [1, 2, 3, 4, 5, 5],
            "region": [1.0, 2.0, 3.0, 99.0, 1.0, 1.0],
            "sexe": [1.0, 2.0, 1.0, 9.0, 2.0, 2.0],
            "age": [28.0, 41.0, 33.0, 25.0, None, 41.0],
        }
    )
    column_labels = {
        "identifiant": "Identifiant du menage",
        "region": "Region de residence",
        "sexe": "Sexe du repondant",
        "age": "Age en annees",
    }
    value_labels = {
        "region": {1.0: "Djibouti", 2.0: "Arta", 3.0: "Ali Sabieh", 99.0: "Non declare"},
        "sexe": {1.0: "Homme", 2.0: "Femme", 9.0: "Non declare"},
    }
    missing_ranges = {
        "region": [MissingRange(lo=99.0, hi=99.0)],
        "sexe": [MissingRange(lo=9.0, hi=9.0)],
    }
    path = SAMPLES / "collecte_djibouti_demo.sav"
    pyreadstat.write_sav(
        df,
        str(path),
        column_labels=column_labels,
        variable_value_labels=value_labels,
        missing_ranges=missing_ranges,
    )
    return path


def main() -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    clean = build_clean(320)
    dirty, doc = inject_anomalies(clean)

    clean_csv = SAMPLES / "collecte_djibouti_propre.csv"
    dirty_csv = SAMPLES / "collecte_djibouti_anomalies.csv"
    dirty_xlsx = SAMPLES / "collecte_djibouti_anomalies.xlsx"
    doc_path = SAMPLES / "ANOMALIES_DOCUMENTATION.md"
    sav_path = build_spss_demo()

    clean.to_csv(clean_csv, index=False)
    dirty.to_csv(dirty_csv, index=False)
    dirty.to_excel(dirty_xlsx, index=False, engine="openpyxl")

    lines = [
        "# Documentation des anomalies injectées (données fictives)",
        "",
        "Ces fichiers sont **entièrement synthétiques**. Aucune donnée réelle de l'INSTAD.",
        "",
        f"- Fichier propre : `{clean_csv.name}` ({len(clean)} lignes)",
        f"- Fichier avec anomalies : `{dirty_csv.name}` / `{dirty_xlsx.name}` ({len(dirty)} lignes)",
        f"- Démo SPSS exploratoire : `{sav_path.name}` (dictionnaire + aperçu limité)",
        "",
        "## Inventaire",
        "",
        f"- Valeurs manquantes : **{len(doc['missing'])}**",
        f"- Doublons exacts ajoutés : **{len(doc['duplicates'])}**",
        f"- Régions invalides : **{len(doc['invalid_regions'])}**",
        f"- Dates mal formatées : **{len(doc['bad_dates'])}**",
        f"- Âges impossibles : **{len(doc['impossible_ages'])}**",
        f"- Revenus atypiques : **{len(doc['atypical_incomes'])}**",
        f"- Incohérences inter-colonnes : **{len(doc['inconsistencies'])}**",
        "",
        "## Détail JSON-like",
        "",
        "```",
        str(doc),
        "```",
        "",
    ]
    doc_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Generated: {clean_csv}")
    print(f"Generated: {dirty_csv}")
    print(f"Generated: {dirty_xlsx}")
    print(f"Generated: {sav_path}")
    print(f"Generated: {doc_path}")


if __name__ == "__main__":
    main()
