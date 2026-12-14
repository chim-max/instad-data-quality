"""« Comparaison avant / après » : première analyse (instantané) face à l'état actuel.

- AVANT : instantané enregistré à l'analyse (`Analysis.initial_summary_json`). Pour une
  analyse plus ancienne, il est reconstruit une fois à partir des données stockées (score,
  profil, cartes « colonne entière » et fichier de travail SANS corrections), enregistré, et
  marqué « approximatif ».
- APRÈS : copie de travail corrigée (journal des corrections rejoué) + décisions en vigueur.
  Score recalculé par la même fonction que le premier score (CaseService.current_score).
- Les totaux par type viennent des vrais totaux des colonnes (manquants, doublons, cellules
  invalides…) recomptés sur les données — jamais des lignes d'anomalies, plafonnées.

Le fichier original n'est jamais lu ni modifié ici.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.analysis import Analysis, Anomaly, Correction
from app.schemas.analysis import ScoreBreakdown
from app.services.case_service import (
    AnomalyState,
    CaseService,
    _extra,
    canon,
    category_label,
)
from app.services.working_copy_service import cached_working_frame

logger = logging.getLogger(__name__)

SNAPSHOT_VERSION = 1
# Contributions au score : (clé du score, libellé) dans l'ordre d'affichage.
SCORE_DIMENSIONS = [
    ("completeness", "Complétude"),
    ("uniqueness", "Unicité"),
    ("validity", "Validité"),
    ("coherence", "Cohérence"),
    ("outliers", "Valeurs atypiques"),
]
OUTLIER_NOTE = (
    "Valeurs atypiques (IQR, Isolation Forest) : non re-détectées après correction ; "
    "« Après » = signalements initiaux moins ceux déjà traités."
)


def _round(value: float | None) -> float | None:
    return None if value is None else round(float(value), 1)


class ComparisonService:
    def __init__(self, settings: Settings, db: Session):
        self.settings = settings
        self.db = db
        self.cases = CaseService(settings, db)
        self.working = self.cases.working

    # ============================================================ problèmes par type
    def _issues(
        self,
        analysis: Analysis,
        df: pd.DataFrame,
        deleted: frozenset[int],
        anomalies: list[Anomaly],
        states: dict[str, AnomalyState],
    ) -> dict[str, Any]:
        """Problèmes présents par type (vrais totaux recomptés), erreurs / à vérifier."""
        by_category: dict[str, dict[str, Any]] = {}
        errors = to_verify = 0
        for item in self.cases._remaining(analysis, df, deleted, anomalies, states):
            entry = by_category.setdefault(
                item["category"],
                {"category": item["category"], "label": item["label"], "count": 0, "severity": item["severity"]},
            )
            entry["count"] += item["count"]
            if item["severity"] == "error":
                entry["severity"] = "error"
                errors += item["count"]
            else:
                to_verify += item["count"]
        return {"by_category": by_category, "errors": errors, "to_verify": to_verify, "total": errors + to_verify}

    # ================================================================== instantané
    def build_snapshot(self, analysis: Analysis, *, approximate: bool) -> dict[str, Any]:
        """Instantané « AVANT » : fichier de travail sans aucune correction, tout en attente."""
        base = cached_working_frame(self.working.files, Path(analysis.working_path))
        anomalies = [
            a
            for a in self.cases._anomalies(analysis.id)
            if not (a.extra_json and _extra(a).get("redetected"))  # re-détections : postérieures
        ]
        states = {a.id: AnomalyState() for a in anomalies}
        issues = self._issues(analysis, base, frozenset(), anomalies, states)
        score = ScoreBreakdown.model_validate_json(analysis.score_detail_json) if analysis.score_detail_json else None
        return {
            "version": SNAPSHOT_VERSION,
            "approximate": approximate,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "score": score.model_dump() if score else None,
            "rows": int(analysis.row_count if analysis.row_count is not None else len(base)),
            "columns": int(analysis.column_count if analysis.column_count is not None else len(base.columns)),
            **issues,
        }

    def record_snapshot(self, analysis: Analysis) -> None:
        """Appelé juste après l'analyse. Un échec n'empêche jamais l'analyse (repli plus tard)."""
        try:
            analysis.initial_summary_json = json.dumps(self.build_snapshot(analysis, approximate=False), ensure_ascii=False)
            self.db.commit()
        except Exception as exc:  # noqa: BLE001
            self.db.rollback()
            logger.warning("Instantané initial non enregistré (%s) : reconstruit à la demande.", type(exc).__name__)

    def snapshot(self, analysis: Analysis) -> dict[str, Any]:
        if analysis.initial_summary_json:
            try:
                return json.loads(analysis.initial_summary_json)
            except ValueError:
                pass
        # Analyse antérieure à l'instantané : reconstruit une fois, enregistré, marqué approximatif.
        snap = self.build_snapshot(analysis, approximate=True)
        analysis.initial_summary_json = json.dumps(snap, ensure_ascii=False)
        self.db.commit()
        return snap

    # =============================================================== cellules modifiées
    def changed_cells(self, analysis: Analysis, df: pd.DataFrame, deleted: frozenset[int]) -> list[dict[str, Any]]:
        """Cellules dont la valeur diffère du fichier importé (lignes supprimées exclues)."""
        base = cached_working_frame(self.working.files, Path(analysis.working_path))
        entries = (
            self.db.query(Correction)
            .filter(
                Correction.analysis_id == analysis.id,
                Correction.active.is_(True),
                Correction.kind.in_(("cell", "fill_column", "strip_html")),
            )
            .order_by(Correction.seq.asc())
            .all()
        )
        # Dernière entrée du journal qui a touché chaque cellule (pour la justification).
        touched: dict[tuple[int, str], Correction] = {}
        for entry in entries:
            col = entry.column_name
            if not col or col not in df.columns:
                continue
            if entry.kind == "cell" and entry.row_index is not None and 0 <= entry.row_index < len(df):
                touched[(entry.row_index, col)] = entry
            elif entry.kind == "fill_column":
                filled = base[col].isna().to_numpy() & df[col].notna().to_numpy()
                for i in np.flatnonzero(filled):
                    touched[(int(i), col)] = entry
            elif entry.kind == "strip_html":
                differs = base[col].astype("string").fillna("") != df[col].astype("string").fillna("")
                for i in np.flatnonzero(differs.to_numpy(dtype=bool)):
                    touched[(int(i), col)] = entry

        statuses = self._cell_statuses(analysis)
        out: list[dict[str, Any]] = []
        for (row, col), entry in sorted(touched.items(), key=lambda kv: (kv[0][0], kv[0][1])):
            if row in deleted:
                continue
            before = base.iloc[row, base.columns.get_loc(col)]
            after = df.iloc[row, df.columns.get_loc(col)]
            if canon(before) == canon(after):
                continue
            out.append(
                {
                    "row_index": row,
                    "column": col,
                    "old_value": self._text(before),
                    "new_value": self._text(after),
                    "status": statuses.get((row, col), "resolved_by_correction"),
                    "kind": entry.kind,
                    "justification": entry.justification,
                    "changed_at": entry.created_at.isoformat() if getattr(entry, "created_at", None) else None,
                }
            )
        return out

    def _cell_statuses(self, analysis: Analysis) -> dict[tuple[int, str], str]:
        states = self.cases.states(analysis)
        result: dict[tuple[int, str], str] = {}
        for a in self.cases._anomalies(analysis.id):
            if a.row_index is None or not a.column_name:
                continue
            status = states.get(a.id, AnomalyState()).status
            if status == "resolved_by_correction" or (a.row_index, a.column_name) not in result:
                result[(a.row_index, a.column_name)] = status
        return result

    @staticmethod
    def _text(value: Any) -> str | None:
        if value is None:
            return None
        try:
            if pd.isna(value):
                return None
        except (TypeError, ValueError):
            pass
        return str(value)

    # ================================================================== comparaison
    def compare(self, analysis: Analysis, cells_offset: int = 0, cells_limit: int = 50) -> dict[str, Any]:
        before = self.snapshot(analysis)
        df, deleted = self.working.effective(analysis)
        anomalies = self.cases._anomalies(analysis.id)
        states = self.cases.states(analysis, anomalies)
        after_issues = self._issues(analysis, df, deleted, anomalies, states)

        score_after = self.cases.current_score(analysis)
        score_before = before.get("score") or {}
        rows_removed = len([i for i in deleted if 0 <= i < len(df)])
        after = {
            "score": score_after.model_dump() if score_after else None,
            "rows": int(before["rows"]) - rows_removed,
            "columns": int(len(df.columns)),
            **after_issues,
        }

        # B. Par type : union des types avant / après, même libellé que la section F.
        categories = sorted(
            set(before.get("by_category", {})) | set(after_issues["by_category"]),
            key=lambda c: category_label(c),
        )
        by_type = []
        for cat in categories:
            b = int((before.get("by_category", {}).get(cat) or {}).get("count", 0))
            a = int((after_issues["by_category"].get(cat) or {}).get("count", 0))
            by_type.append({"category": cat, "label": category_label(cat), "before": b, "after": a, "difference": a - b})

        # C. Ce qui a changé (décisions en vigueur, par cas).
        counts = self.cases.case_counts(anomalies, states)
        cells = self.changed_cells(analysis, df, deleted)

        dims_before = {k: _round(score_before.get(k)) for k, _ in SCORE_DIMENSIONS}
        dims_after = {k: _round((after["score"] or {}).get(k)) for k, _ in SCORE_DIMENSIONS}
        return {
            "analysis_id": analysis.id,
            "original_filename": analysis.original_filename,
            "sha256": analysis.sha256,
            "snapshot_approximate": bool(before.get("approximate")),
            "live": counts["pending"] > 0,
            "outlier_note": OUTLIER_NOTE,
            "summary": {
                "before": {
                    "score": _round(score_before.get("total")),
                    "rows": before["rows"],
                    "columns": before["columns"],
                    "total": before["total"],
                    "errors": before["errors"],
                    "to_verify": before["to_verify"],
                    "remaining": before["total"],
                },
                "after": {
                    "score": _round((after["score"] or {}).get("total")),
                    "rows": after["rows"],
                    "columns": after["columns"],
                    "total": after["total"],
                    "errors": after["errors"],
                    "to_verify": after["to_verify"],
                    "remaining": after["total"],
                },
            },
            "score_dimensions": [
                {"key": k, "label": label, "before": dims_before[k], "after": dims_after[k]}
                for k, label in SCORE_DIMENSIONS
            ],
            "by_type": by_type,
            "changes": {
                "cases": counts,
                "cells_corrected": len(cells),
                "rows_removed": rows_removed,
                "duplicates_removed": rows_removed if self._dropped_duplicates(analysis) else 0,
            },
            "changed_cells": {
                "total": len(cells),
                "offset": cells_offset,
                "limit": cells_limit,
                "items": cells[cells_offset : cells_offset + cells_limit],
            },
        }

    def _dropped_duplicates(self, analysis: Analysis) -> bool:
        return (
            self.db.query(Correction.seq)
            .filter(
                Correction.analysis_id == analysis.id,
                Correction.active.is_(True),
                Correction.kind == "drop_rows",
            )
            .first()
            is not None
        )
