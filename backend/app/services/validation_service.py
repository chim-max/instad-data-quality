"""Phase 2 validation — domain / coded-value checks from SPSS dictionaries."""

from __future__ import annotations

import math
from typing import Any

import pandas as pd

from app.schemas.analysis import SpssDictionary
from app.services.anomaly_service import DetectedAnomaly


class ValidationService:
    """Type/domain validation. Currently activates coded-domain checks when a dictionary exists."""

    def __init__(self, max_detail_rows: int = 8, max_summary_examples: int = 8):
        self.max_detail_rows = max_detail_rows
        self.max_summary_examples = max_summary_examples

    def validate(
        self,
        df: pd.DataFrame,
        dictionary: SpssDictionary | None = None,
    ) -> list[DetectedAnomaly]:
        if dictionary is None:
            return []
        return self.validate_coded_domains(df, dictionary)

    def validate_coded_domains(
        self,
        df: pd.DataFrame,
        dictionary: SpssDictionary,
    ) -> list[DetectedAnomaly]:
        """Flag values outside the declared value-label set (defined missings allowed)."""
        results: list[DetectedAnomaly] = []
        checked_cells = 0
        invalid_cells = 0

        for variable in dictionary.variables:
            name = variable.name
            if name not in df.columns:
                continue
            if not variable.value_labels:
                continue

            allowed = {self._normalize_code(k) for k in variable.value_labels}
            allowed.update(self._normalize_code(m) for m in variable.missing_values)
            allowed.discard(None)  # type: ignore[arg-type]
            if not allowed:
                continue

            series = df[name]
            non_null_mask = series.notna()
            if series.dtype == object:
                non_null_mask = non_null_mask & series.astype(str).str.strip().ne("")
            checked = int(non_null_mask.sum())
            if checked == 0:
                continue
            checked_cells += checked

            normalized = series.map(self._normalize_code)
            invalid_mask = non_null_mask & ~normalized.isin(allowed)
            if not invalid_mask.any():
                continue

            invalid_indices = df.index[invalid_mask].tolist()
            invalid_cells += len(invalid_indices)
            examples = [str(v) for v in series[invalid_mask].head(self.max_summary_examples).tolist()]

            pct = (len(invalid_indices) / len(df) * 100) if len(df) else 0.0
            allowed_preview = ", ".join(sorted(allowed)[:12])
            if len(allowed) > 12:
                allowed_preview += ", …"

            results.append(
                DetectedAnomaly(
                    category="invalid_domain",
                    severity="error",
                    column_name=name,
                    explanation=(
                        f"La variable « {name} »"
                        + (f" ({variable.label})" if variable.label else "")
                        + f" contient {len(invalid_indices)} valeur(s) hors domaine "
                        f"({pct:.1f} % des lignes). "
                        f"Codes autorisés (extrait) : {allowed_preview}. "
                        "Argument : un code sans libellé SPSS invalide les tris par modalité "
                        "et peut cacher une erreur de saisie ou un code non prévu au questionnaire."
                    ),
                    proposed_action="correct",
                    method="spss_value_labels_domain",
                    extra={
                        "invalid_count": len(invalid_indices),
                        "allowed_codes": sorted(allowed)[:50],
                        "examples": examples,
                        "row_indices": invalid_indices[:50],
                        "checked_with_dictionary": True,
                    },
                )
            )

            for idx in invalid_indices[: self.max_detail_rows]:
                raw = series.loc[idx]
                results.append(
                    DetectedAnomaly(
                        category="invalid_domain",
                        severity="error",
                        column_name=name,
                        row_index=int(idx),
                        current_value=None if self._is_blank(raw) else str(raw),
                        explanation=(
                            f"Valeur hors domaine à la ligne {int(idx) + 1} "
                            f"dans « {name} » : {raw}."
                        ),
                        proposed_action="correct",
                        method="spss_value_labels_domain",
                        extra={"allowed_codes_count": len(allowed)},
                    )
                )

        if checked_cells > 0:
            results.append(
                DetectedAnomaly(
                    category="validity_summary",
                    severity="to_verify",
                    explanation=(
                        f"Contrôle de validité (domaines SPSS) : {invalid_cells} cellule(s) "
                        f"hors domaine sur {checked_cells} cellule(s) contrôlée(s) "
                        f"({(invalid_cells / checked_cells * 100) if checked_cells else 0:.1f} %)."
                    ),
                    proposed_action="verify",
                    method="spss_domain_summary",
                    extra={
                        "checked_cells": checked_cells,
                        "invalid_cells": invalid_cells,
                        "validity_active": True,
                    },
                )
            )

        return results

    @staticmethod
    def _is_blank(value: Any) -> bool:
        if value is None:
            return True
        if isinstance(value, float) and math.isnan(value):
            return True
        if isinstance(value, str) and value.strip() == "":
            return True
        try:
            if pd.isna(value):
                return True
        except (TypeError, ValueError):
            pass
        return False

    @staticmethod
    def _normalize_code(value: Any) -> str | None:
        if value is None:
            return None
        if isinstance(value, float) and math.isnan(value):
            return None
        if isinstance(value, bool):
            return str(int(value))
        if isinstance(value, int):
            return str(value)
        if isinstance(value, float):
            return str(int(value)) if value.is_integer() else str(value)
        text = str(value).strip()
        if not text:
            return None
        # Ranges like "99–99" from missing defs: keep as-is; also try numeric
        try:
            number = float(text.replace(",", "."))
            if number.is_integer():
                return str(int(number))
            return str(number)
        except ValueError:
            return text
