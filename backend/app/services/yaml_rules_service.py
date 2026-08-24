"""Apply INSTAD YAML rules (bornes + coherence) when configured."""

from __future__ import annotations

from typing import Any

import pandas as pd

from app.rules.loader import InstadRuleset, load_instad_rules
from app.services.anomaly_service import DetectedAnomaly


class YamlRulesService:
    def __init__(self, rules: InstadRuleset | None = None, max_detail_rows: int = 8):
        self.rules = rules or load_instad_rules()
        self.max_detail_rows = max_detail_rows

    def detect_all(self, df: pd.DataFrame) -> list[DetectedAnomaly]:
        if not self.rules.loaded:
            return []
        results: list[DetectedAnomaly] = []
        results.extend(self._apply_bornes(df))
        results.extend(self._apply_coherence(df))
        if results or self.rules.ready:
            results.append(
                DetectedAnomaly(
                    category="rules_summary",
                    severity="to_verify",
                    explanation=(
                        f"Règles YAML chargées depuis {self.rules.source_path or '—'} "
                        f"(enquête={self.rules.enquete.get('code', '?')}, "
                        f"prêtes={'oui' if self.rules.ready else 'non — exemple'})."
                    ),
                    proposed_action="verify",
                    method="yaml_rules",
                    extra={
                        "rules_ready": self.rules.ready,
                        "source_path": self.rules.source_path,
                        "findings": sum(1 for a in results if a.category != "rules_summary"),
                    },
                )
            )
        return results

    def preferred_iqr_columns(self) -> list[str] | None:
        vars_ = (self.rules.atypiques or {}).get("variables_iqr")
        return list(vars_) if vars_ else None

    def preferred_iforest_columns(self) -> list[str] | None:
        vars_ = (self.rules.atypiques or {}).get("variables_iforest")
        return list(vars_) if vars_ else None

    def excluded_columns(self) -> set[str]:
        excl = (self.rules.atypiques or {}).get("exclure") or []
        return {str(x) for x in excl}

    def _apply_bornes(self, df: pd.DataFrame) -> list[DetectedAnomaly]:
        results: list[DetectedAnomaly] = []
        for col, spec in (self.rules.bornes or {}).items():
            if col not in df.columns or not isinstance(spec, dict):
                continue
            series = pd.to_numeric(df[col], errors="coerce")
            lo = spec.get("min")
            hi = spec.get("max")
            if lo is None and hi is None:
                continue
            bad = series.notna()
            if lo is not None and hi is not None:
                bad &= (series < float(lo)) | (series > float(hi))
            elif lo is not None:
                bad &= series < float(lo)
            else:
                bad &= series > float(hi)
            if not bad.any():
                continue
            idxs = df.index[bad].tolist()
            severity = spec.get("severite", "error")
            if severity not in {"error", "to_verify"}:
                severity = "error"
            results.append(
                DetectedAnomaly(
                    category="incoherence",
                    severity=severity,  # type: ignore[arg-type]
                    column_name=str(col),
                    explanation=(
                        f"Borne manuel INSTAD sur « {col} » : {len(idxs)} valeur(s) hors "
                        f"[{lo if lo is not None else '−∞'} ; {hi if hi is not None else '+∞'}]."
                    ),
                    proposed_action="correct",
                    method="yaml_bornes",
                    extra={"invalid_count": len(idxs), "min": lo, "max": hi},
                )
            )
            for idx in idxs[: self.max_detail_rows]:
                results.append(
                    DetectedAnomaly(
                        category="incoherence",
                        severity=severity,  # type: ignore[arg-type]
                        column_name=str(col),
                        row_index=int(idx),
                        current_value=str(df.at[idx, col]),
                        explanation=f"Valeur hors borne manuel à la ligne {int(idx) + 1} (« {col} »).",
                        proposed_action="correct",
                        method="yaml_bornes",
                    )
                )
        return results

    def _apply_coherence(self, df: pd.DataFrame) -> list[DetectedAnomaly]:
        results: list[DetectedAnomaly] = []
        for rule in self.rules.coherence or []:
            if not isinstance(rule, dict):
                continue
            si = rule.get("si") or {}
            alors = rule.get("alors") or {}
            col_if = si.get("colonne")
            col_then = alors.get("colonne")
            if not col_if or not col_then or col_if not in df.columns or col_then not in df.columns:
                continue
            allowed = {self._norm(v) for v in (si.get("dans") or [])}
            series_if = df[col_if].map(self._norm)
            cond = series_if.isin(allowed) if allowed else series_if.notna()
            then_num = pd.to_numeric(df[col_then], errors="coerce")
            bad = cond & then_num.notna()
            if "max" in alors:
                bad &= then_num > float(alors["max"])
            if "min" in alors:
                bad &= then_num < float(alors["min"])
            if not bad.any():
                continue
            idxs = df.index[bad].tolist()
            msg = rule.get("message") or f"Règle {rule.get('id', 'coherence')} enfreinte."
            severity = rule.get("severite", "error")
            if severity not in {"error", "to_verify"}:
                severity = "error"
            results.append(
                DetectedAnomaly(
                    category="incoherence",
                    severity=severity,  # type: ignore[arg-type]
                    column_name=str(col_then),
                    explanation=f"{msg} ({len(idxs)} ligne(s)).",
                    proposed_action="verify",
                    method="yaml_coherence",
                    extra={"rule_id": rule.get("id"), "invalid_count": len(idxs)},
                )
            )
        return results

    @staticmethod
    def _norm(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        if isinstance(value, int):
            return str(value)
        text = str(value).strip()
        try:
            number = float(text.replace(",", "."))
            if number.is_integer():
                return str(int(number))
        except ValueError:
            pass
        return text
