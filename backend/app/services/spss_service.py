"""Exploratory SPSS (.sav) metadata extraction via pyreadstat.

Never logs row-level data content — only structural metadata and counts.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pandas as pd
import pyreadstat
from fastapi import HTTPException, status

from app.schemas.analysis import SpssDictionary, SpssVariable

logger = logging.getLogger(__name__)


class SpssService:
    """Read SPSS files for exploratory dictionary support (not Phase 2 corrections)."""

    def read_with_dictionary(self, path: Path) -> tuple[pd.DataFrame, SpssDictionary]:
        try:
            # Do not apply user_missing→NaN here so coded missings remain visible in preview;
            # dictionary reports defined missings separately.
            dataframe, meta = pyreadstat.read_sav(path.as_posix())
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lecture SPSS impossible pour %s (%s)", path.name, type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Impossible de lire le fichier SPSS (.sav).",
            ) from exc

        dictionary = self.build_dictionary(meta, path.name)
        logger.info(
            "SPSS lu: fichier=%s lignes=%s colonnes=%s",
            path.name,
            dictionary.row_count,
            dictionary.column_count,
        )
        return dataframe, dictionary

    def build_dictionary(self, meta: Any, source_filename: str) -> SpssDictionary:
        names: list[str] = list(getattr(meta, "column_names", None) or [])
        labels_raw = getattr(meta, "column_labels", None) or []
        if isinstance(labels_raw, dict):
            label_map = {str(k): (str(v) if v is not None else None) for k, v in labels_raw.items()}
        else:
            label_map = {
                str(name): (str(lbl) if lbl is not None else None)
                for name, lbl in zip(names, labels_raw)
            }

        types_map = dict(getattr(meta, "readstat_variable_types", None) or {})
        orig_types = dict(getattr(meta, "original_variable_types", None) or {})
        value_labels_raw = dict(getattr(meta, "variable_value_labels", None) or {})
        missing_user = dict(getattr(meta, "missing_user_values", None) or {})
        missing_ranges = dict(getattr(meta, "missing_ranges", None) or {})

        variables: list[SpssVariable] = []
        for name in names:
            value_labels = {
                self._label_key(k): str(v)
                for k, v in (value_labels_raw.get(name) or {}).items()
            }
            defined_missing = self._collect_missings(
                missing_user.get(name),
                missing_ranges.get(name),
            )
            type_label = str(types_map.get(name) or orig_types.get(name) or "inconnu")
            variables.append(
                SpssVariable(
                    name=str(name),
                    label=label_map.get(str(name)),
                    type_label=type_label,
                    spss_format=str(orig_types.get(name)) if orig_types.get(name) else None,
                    value_labels=value_labels,
                    missing_values=defined_missing,
                )
            )

        row_count = int(getattr(meta, "number_rows", 0) or 0)
        column_count = int(getattr(meta, "number_columns", 0) or len(names))
        return SpssDictionary(
            source_filename=source_filename,
            row_count=row_count,
            column_count=column_count,
            variables=variables,
            engine="pyreadstat",
            notes=[
                "Support exploratoire SPSS — métadonnées uniquement.",
                "L’export du dictionnaire n’inclut pas les données individuelles.",
                "Les valeurs manquantes définies sont reportées lorsqu’elles sont présentes dans le .sav.",
            ],
        )

    @staticmethod
    def _label_key(key: Any) -> str:
        if isinstance(key, float) and key.is_integer():
            return str(int(key))
        return str(key)

    @staticmethod
    def _collect_missings(user_vals: Any, ranges: Any) -> list[str]:
        found: list[str] = []
        if user_vals:
            for item in user_vals:
                found.append(str(item))
        if ranges:
            for item in ranges:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    lo, hi = item[0], item[1]
                    found.append(f"{lo}–{hi}" if lo != hi else str(lo))
                elif isinstance(item, dict) and "lo" in item and "hi" in item:
                    lo, hi = item["lo"], item["hi"]
                    found.append(f"{lo}–{hi}" if lo != hi else str(lo))
                else:
                    found.append(str(item))
        # dedupe preserve order
        seen: set[str] = set()
        ordered: list[str] = []
        for value in found:
            if value not in seen:
                seen.add(value)
                ordered.append(value)
        return ordered

    def dictionary_to_frame(self, dictionary: SpssDictionary) -> pd.DataFrame:
        """Tabular dictionary for CSV/XLSX export — no microdata rows."""
        rows: list[dict[str, str]] = []
        for var in dictionary.variables:
            value_labels_txt = "; ".join(f"{k}={v}" for k, v in var.value_labels.items())
            missing_txt = "; ".join(var.missing_values)
            rows.append(
                {
                    "variable": var.name,
                    "libelle": var.label or "",
                    "type": var.type_label,
                    "format_spss": var.spss_format or "",
                    "libelles_valeurs": value_labels_txt,
                    "valeurs_manquantes_definies": missing_txt,
                }
            )
        return pd.DataFrame(rows)
