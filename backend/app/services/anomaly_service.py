"""Anomaly detection Phase 1: missing values and duplicate rows."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Literal

import pandas as pd


Severity = Literal["error", "to_verify"]
ProposedAction = Literal["correct", "ignore", "verify"]


@dataclass
class DetectedAnomaly:
    category: str
    severity: Severity
    explanation: str
    column_name: str | None = None
    row_index: int | None = None
    current_value: str | None = None
    proposed_action: ProposedAction = "verify"
    method: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


# Noms usuels d'une colonne identifiant (comparés sans accents, en minuscules, « _ » pour séparateur).
ID_NAMES = {
    "id", "identifiant", "identifier", "uid", "uuid", "numseq", "id_menage", "idmenage",
    "id_individu", "id_ind", "id_enquete", "code_id", "matricule", "numero", "num", "key", "cle",
}


def _norm_name(name: object) -> str:
    text = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower().strip()
    return re.sub(r"[\s\-.]+", "_", text)


def detect_id_column(df: pd.DataFrame) -> tuple[str | None, str | None]:
    """Colonne identifiant détectée automatiquement.

    1) nom évocateur (id, identifiant, id_menage, uid, …, « id_… » ou « …_id ») ;
    2) sinon, première colonne entière ou texte dont 100 % des valeurs sont présentes et uniques.
    Renvoie (colonne, raison) avec raison « nom » ou « unicité », ou (None, None).
    """
    for col in df.columns:
        name = _norm_name(col)
        if name in ID_NAMES or name.startswith("id_") or name.endswith("_id"):
            return str(col), "nom"
    if len(df) < 2:
        return None, None
    for col in df.columns:
        series = df[col]
        if not (pd.api.types.is_integer_dtype(series) or pd.api.types.is_string_dtype(series)
                or pd.api.types.is_object_dtype(series)):
            continue  # une mesure décimale ou une date n'est pas un identifiant
        if series.notna().all() and series.is_unique:
            return str(col), "unicité"
    return None, None


class AnomalyService:
    """Deterministic detectors for Phase 1. Stubs ready for Phase 2+ rules."""

    def detect_all(
        self,
        df: pd.DataFrame,
        id_column: str | None = None,
        missing_exempt: dict[str, pd.Series] | None = None,
    ) -> list[DetectedAnomaly]:
        anomalies: list[DetectedAnomaly] = []
        anomalies.extend(self.detect_missing(df, missing_exempt))
        anomalies.extend(self.detect_duplicate_rows(df))
        if id_column and id_column in df.columns:
            anomalies.extend(self.detect_duplicate_ids(df, id_column))
        return anomalies

    def detect_missing(
        self, df: pd.DataFrame, exempt: dict[str, pd.Series] | None = None
    ) -> list[DetectedAnomaly]:
        """Valeurs manquantes par colonne. `exempt` : {colonne: masque} des cellules vides
        légitimes (profil de règles : colonne facultative, requise seulement sous condition)."""
        results: list[DetectedAnomaly] = []
        exempt = exempt or {}
        for col in df.columns:
            null_mask = df[col].isna()
            if str(col) in exempt:
                null_mask &= ~exempt[str(col)].reindex(df.index, fill_value=False).astype(bool)
            null_indices = df.index[null_mask].tolist()
            if not null_indices:
                continue
            # Summary anomaly per column
            results.append(
                DetectedAnomaly(
                    category="missing",
                    severity="error",
                    column_name=str(col),
                    explanation=(
                        f"La colonne « {col} » contient {len(null_indices)} valeur(s) manquante(s) "
                        f"({len(null_indices) / len(df) * 100:.1f} % des lignes). "
                        "Argument : sans ces valeurs, les indicateurs (taux, moyennes) sont biaisés "
                        "et la décision publique s'appuie sur une base incomplète."
                    ),
                    proposed_action="correct",
                    method="null_count",
                    extra={"null_count": len(null_indices), "row_indices": null_indices[:100]},
                )
            )
            # Cap detailed row-level anomalies for UI + DB performance
            for idx in null_indices[:8]:
                results.append(
                    DetectedAnomaly(
                        category="missing",
                        severity="error",
                        column_name=str(col),
                        row_index=int(idx),
                        current_value=None,
                        explanation=(
                            f"Valeur manquante à la ligne {int(idx) + 1} "
                            f"dans la colonne « {col} »."
                        ),
                        proposed_action="correct",
                        method="null_cell",
                    )
                )
        return results

    def detect_duplicate_rows(self, df: pd.DataFrame) -> list[DetectedAnomaly]:
        results: list[DetectedAnomaly] = []
        dup_mask = df.duplicated(keep=False)
        if not dup_mask.any():
            return results

        dup_df = df[dup_mask]
        # `.indices` donne des positions DANS dup_df : on les reconvertit en vrais numéros de
        # ligne du fichier (sinon « ligne 1 » au lieu de « ligne 2 », etc.).
        positional = dup_df.groupby(list(df.columns), dropna=False).indices
        groups = {key: dup_df.index[pos].to_numpy() for key, pos in positional.items()}
        total_dup_rows = int(dup_mask.sum())

        results.append(
            DetectedAnomaly(
                category="duplicate",
                severity="error",
                explanation=(
                    f"{total_dup_rows} ligne(s) font partie de groupes entièrement identiques "
                    f"(doublons exacts). Argument : un doublon peut compter deux fois le même "
                    f"enregistrement dans les totaux officiels."
                ),
                proposed_action="verify",
                method="exact_row_duplicate",
                extra={"duplicate_row_count": total_dup_rows, "group_count": len(groups)},
            )
        )

        # Detail a few groups
        shown = 0
        for _, indices in groups.items():
            if len(indices) < 2:
                continue
            for idx in list(indices)[:5]:
                results.append(
                    DetectedAnomaly(
                        category="duplicate",
                        severity="error",
                        row_index=int(idx),
                        explanation=(
                            f"La ligne {int(idx) + 1} est un doublon exact "
                            f"(groupe de {len(indices)} lignes identiques)."
                        ),
                        proposed_action="verify",
                        method="exact_row_duplicate",
                        extra={"group_size": len(indices), "group_indices": [int(i) for i in indices]},
                    )
                )
                shown += 1
                if shown >= 40:
                    return results
        return results

    def detect_duplicate_ids(self, df: pd.DataFrame, id_column: str) -> list[DetectedAnomaly]:
        results: list[DetectedAnomaly] = []
        series = df[id_column]
        dup_mask = series.duplicated(keep=False) & series.notna()
        if not dup_mask.any():
            return results
        counts = series[dup_mask].value_counts()
        results.append(
            DetectedAnomaly(
                category="duplicate_id",
                severity="error",
                column_name=id_column,
                explanation=(
                    f"La colonne identifiant « {id_column} » contient "
                    f"{int(dup_mask.sum())} occurrence(s) d'identifiants répétés "
                    f"({len(counts)} valeur(s) distinctes concernées)."
                ),
                proposed_action="verify",
                method="duplicate_identifier",
                extra={"distinct_duplicated_ids": int(len(counts))},
            )
        )
        return results
