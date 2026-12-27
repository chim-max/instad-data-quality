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
from app.core.upload_security import neutralize_formulas
from app.models.analysis import Analysis, Anomaly, Correction
from app.schemas.analysis import ScoreBreakdown
from app.services.case_service import (
    AnomalyState,
    CaseService,
    _extra,
    canon,
    category_label,
)
from app.services.anomaly_service import DetectedAnomaly
from app.services.scoring_service import ScoringService
from app.services.working_copy_service import cached_working_frame


def workbook_sheet(analysis: Analysis) -> str | None:
    """Nom de la feuille pour une analyse issue d'un classeur multi-feuilles ; None pour un fichier seul."""
    if not analysis.workbook_id or not analysis.structure_json:
        return None
    try:
        return json.loads(analysis.structure_json).get("sheet_name")
    except ValueError:
        return None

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


# Libellés des statuts (identiques à ceux affichés dans l'application).
STATUS_TEXT = {
    "resolved_by_correction": "Corrigé",
    "value_confirmed": "Valeur confirmée",
    "approved": "Approuvé",
    "rejected": "Rejeté (faux positif)",
    "ignored": "Ignoré",
    "pending": "En attente",
    "to_reevaluate": "À réévaluer",
    "resolved_row_deleted": "Ligne supprimée",
}


def _round(value: float | None) -> float | None:
    return None if value is None else round(float(value), 1)


def _round2(value: float | None) -> float | None:
    """Contributions au score : 2 décimales, comme le calcul (le total garde 1 décimale)."""
    return None if value is None else round(float(value), 2)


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
    @staticmethod
    def _structure_check(analysis: Analysis) -> dict[str, Any]:
        """Même avertissement que la section C : structure du fichier douteuse."""
        from app.services.structure_service import assess_structure

        columns: list[str] = []
        if analysis.profile_json:
            try:
                columns = [c["name"] for c in json.loads(analysis.profile_json).get("columns", [])]
            except (ValueError, KeyError, TypeError):
                columns = []
        structure = json.loads(analysis.structure_json) if analysis.structure_json else None
        return assess_structure(structure, columns)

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

        dims_before = {k: _round2(score_before.get(k)) for k, _ in SCORE_DIMENSIONS}
        dims_after = {k: _round2((after["score"] or {}).get(k)) for k, _ in SCORE_DIMENSIONS}
        weights = (after["score"] or {}).get("weights") or score_before.get("weights") or {}
        # Cellules invalides de la dimension validité (initial : cartes de synthèse enregistrées).
        initial_cells = self._initial_validity_cells(anomalies)
        validity_before = score_before.get("validity_cells") or initial_cells
        validity_after = (after["score"] or {}).get("validity_cells") or initial_cells
        sheet = workbook_sheet(analysis)
        return {
            "analysis_id": analysis.id,
            "original_filename": analysis.original_filename,
            # Classeur multi-feuilles seulement : un fichier seul garde exactement les mêmes champs.
            **({"workbook_id": analysis.workbook_id, "sheet_name": sheet} if sheet else {}),
            "structure_check": self._structure_check(analysis),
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
                {
                    "key": k,
                    "label": label,
                    "weight": weights.get(k),
                    "before": dims_before[k],
                    "after": dims_after[k],
                }
                for k, label in SCORE_DIMENSIONS
            ],
            "validity_cells": {"before": validity_before, "after": validity_after},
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

    @staticmethod
    def _initial_validity_cells(anomalies: list[Anomaly]) -> dict[str, int] | None:
        """Cellules contrôlées / invalides du premier score, lues sur les cartes de synthèse enregistrées."""
        cards = [
            DetectedAnomaly(
                category=a.category,
                severity=a.severity,  # type: ignore[arg-type]
                explanation=a.explanation,
                column_name=a.column_name,
                extra=json.loads(a.extra_json) if a.extra_json else {},
            )
            for a in anomalies
            if a.row_index is None and a.category in {"validity_summary", "format_summary", "excel_audit_summary"}
        ]
        invalid, checked, parts = ScoringService.validity_counts(cards)
        return {"invalid": invalid, "checked": checked} if parts else None

    # ============================================================ rapport (CSV)
    def report_csv(self, analysis: Analysis) -> bytes:
        """Rapport de comparaison, sections A à C, en CSV (UTF-8 avec BOM pour Excel).

        Toutes les cellules passent par neutralize_formulas : une valeur de l'utilisateur
        commençant par = + - @ ne s'exécute jamais à l'ouverture dans un tableur.
        """
        data = self.compare(analysis, cells_offset=0, cells_limit=10**9)
        before, after = data["summary"]["before"], data["summary"]["after"]
        rows: list[list[Any]] = [
            ["Rapport de comparaison avant / après — Data Trust"],
            ["Fichier", data["original_filename"]],
            *([["Feuille", data["sheet_name"]]] if data.get("sheet_name") else []),
            ["SHA-256 de l'original", data["sha256"]],
            ["Généré le", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")],
            ["État", "Vue en cours : des cas restent à traiter" if data["live"] else "Tous les cas sont traités"],
            ["Avant", "Instantané approximatif (analyse antérieure)" if data["snapshot_approximate"] else "Instantané de la première analyse"],
            ["Note", data["outlier_note"]],
            [],
            ["A. Résumé", "Avant", "Après", "Différence"],
        ]
        labels = [
            ("score", "Score de qualité (/100)"),
            ("rows", "Lignes"),
            ("columns", "Colonnes"),
            ("total", "Problèmes détectés"),
            ("errors", "Erreurs certaines"),
            ("to_verify", "À vérifier"),
            ("remaining", "Problèmes restants"),
        ]
        for key, label in labels:
            b, a = before.get(key), after.get(key)
            diff = round(a - b, 1) if isinstance(a, (int, float)) and isinstance(b, (int, float)) else ""
            rows.append([label, b, a, diff])
        for dim in data["score_dimensions"]:
            b, a = dim["before"], dim["after"]
            diff = round(a - b, 2) if a is not None and b is not None else ""
            rows.append([f"Score — {dim['label']}", b, a, diff])
        rows += [[], ["B. Par type d'anomalie", "Avant", "Après", "Différence"]]
        rows += [[t["label"], t["before"], t["after"], t["difference"]] for t in data["by_type"]]
        cases = data["changes"]["cases"]
        rows += [
            [],
            ["C. Ce qui a changé", "Nombre"],
            ["Cas résolus / corrigés", cases["resolved"]],
            ["Valeurs modifiées", data["changes"]["cells_corrected"]],
            ["Cas rejetés", cases["rejected"]],
            ["Cas ignorés", cases["ignored"]],
            ["Cas en attente", cases["pending"]],
            ["Doublons supprimés", data["changes"]["duplicates_removed"]],
            ["Lignes retirées", data["changes"]["rows_removed"]],
            [],
            ["Cellules modifiées", "Ligne", "Colonne", "Ancienne valeur", "Nouvelle valeur", "Statut", "Justification"],
        ]
        for item in data["changed_cells"]["items"]:
            rows.append(
                [
                    "",
                    item["row_index"] + 1,
                    item["column"],
                    item["old_value"] if item["old_value"] is not None else "(vide)",
                    item["new_value"] if item["new_value"] is not None else "(vide)",
                    STATUS_TEXT.get(item["status"], item["status"]),
                    item["justification"] or "",
                ]
            )
        width = max(len(r) for r in rows)
        frame = pd.DataFrame([[*(("" if v is None else str(v)) for v in r), *[""] * (width - len(r))] for r in rows])
        return neutralize_formulas(frame).to_csv(index=False, header=False).encode("utf-8-sig")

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
