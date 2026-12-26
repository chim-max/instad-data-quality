"""Phase 2 report generation — JSON + HTML printable (no microdata dump by default)."""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.analysis import Analysis, Anomaly, Decision
from app.services.comparison_service import workbook_sheet


class ReportService:
    def __init__(self, settings: Settings, db: Session):
        self.settings = settings
        self.db = db

    def generate(self, analysis_id: str, fmt: str = "json") -> Path:
        analysis = self.db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not analysis:
            raise HTTPException(status_code=404, detail="Analyse introuvable.")

        anomalies = (
            self.db.query(Anomaly)
            .filter(Anomaly.analysis_id == analysis_id)
            .order_by(Anomaly.created_at.asc())
            .all()
        )
        decisions = (
            self.db.query(Decision)
            .filter(Decision.analysis_id == analysis_id)
            .order_by(Decision.created_at.asc())
            .all()
        )

        # Aggregate only — avoid dumping every cell value into the report
        by_category: dict[str, int] = {}
        for a in anomalies:
            by_category[a.category] = by_category.get(a.category, 0) + 1

        # Profil de règles métier appliqué (ex. « Cybersécurité ») — absent sinon.
        rules_profile = None
        prof = next((a for a in anomalies if a.category == "profile_summary" and a.extra_json), None)
        if prof is not None:
            extra = json.loads(prof.extra_json)
            rules_profile = {
                "id": extra.get("profile"),
                "label": extra.get("profile_label"),
                "mode": extra.get("mode"),
                "rules_applied": extra.get("rules_applied"),
                "rules_broken": extra.get("rules_broken"),
                "rules": [
                    {"id": r.get("id"), "label": r.get("label"), "count": r.get("count"), "skipped": r.get("skipped")}
                    for r in extra.get("rules") or []
                ],
            }

        payload = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "app": self.settings.app_name,
            "version": self.settings.app_version,
            "analysis": {
                "id": analysis.id,
                "original_filename": analysis.original_filename,
                "sha256": analysis.sha256,
                "row_count": analysis.row_count,
                "column_count": analysis.column_count,
                "quality_score": analysis.quality_score,
                "created_at": analysis.created_at.isoformat() if analysis.created_at else None,
            },
            "rules_profile": rules_profile,
            # « Structure du fichier à vérifier » : le score n'est alors pas un niveau de qualité.
            "structure_check": self._structure_check(analysis),
            "score_detail": json.loads(analysis.score_detail_json) if analysis.score_detail_json else None,
            "anomaly_totals": {
                "total": len(anomalies),
                "errors": sum(1 for a in anomalies if a.severity == "error"),
                "to_verify": sum(1 for a in anomalies if a.severity == "to_verify"),
                "by_category": by_category,
            },
            "decisions": [
                {
                    "id": d.id,
                    "anomaly_id": d.anomaly_id,
                    "decision": d.decision,
                    "comment": d.comment,
                    "decided_by": d.decided_by,
                    "created_at": d.created_at.isoformat() if d.created_at else None,
                }
                for d in decisions
            ],
            "notes": [
                "Rapport d'aide à la décision — prototype INSTAD Data Quality AI.",
                "Le fichier original n'est jamais modifié.",
                "Les microdonnées individuelles ne sont pas incluses dans ce rapport.",
            ],
        }
        # Classeur multi-feuilles seulement : le rapport d'un fichier seul reste identique.
        sheet = workbook_sheet(analysis)
        if sheet:
            payload["analysis"]["workbook_id"] = analysis.workbook_id
            payload["analysis"]["sheet_name"] = sheet

        self.settings.exports_dir.mkdir(parents=True, exist_ok=True)
        if fmt == "html":
            path = self.settings.exports_dir / f"{analysis_id}__rapport.html"
            path.write_text(self._to_html(payload), encoding="utf-8")
            return path

        path = self.settings.exports_dir / f"{analysis_id}__rapport.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    @staticmethod
    def _structure_check(analysis: Analysis) -> dict:
        from app.services.structure_service import assess_structure

        columns: list[str] = []
        if analysis.profile_json:
            try:
                columns = [c["name"] for c in json.loads(analysis.profile_json).get("columns", [])]
            except (ValueError, KeyError, TypeError):
                columns = []
        structure = json.loads(analysis.structure_json) if analysis.structure_json else None
        return assess_structure(structure, columns)

    @staticmethod
    def _to_html(payload: dict) -> str:
        # Toute valeur venant des données ou de l'utilisateur (nom de fichier, catégories,
        # auteurs des décisions) est échappée : aucun HTML/JavaScript injecté ne s'exécute.
        def e(value) -> str:
            return html.escape("" if value is None else str(value), quote=True)

        a = payload["analysis"]
        totals = payload["anomaly_totals"]
        sheet_line = f"<br/>\n<strong>Feuille :</strong> {e(a['sheet_name'])}" if a.get("sheet_name") else ""
        rp = payload.get("rules_profile")
        profile_line = ""
        check = payload.get("structure_check") or {}
        structure_note = ""
        if check.get("doubtful"):
            reasons = "".join(f"<li>{e(r)}</li>" for r in check.get("reasons") or [])
            structure_note = (
                ' — <strong style="color:#9a5b00">Structure du fichier à vérifier</strong> '
                "(aucun niveau de qualité annoncé)<ul>" + reasons + "</ul>"
            )
        profile_section = ""
        if rp:
            how = "choisi à l'import" if rp.get("mode") == "choisi" else "détecté d'après les colonnes"
            profile_line = f"<br/>\n<strong>Profil de règles :</strong> {e(rp.get('label'))} ({e(how)})"
            rows = "".join(
                f"<tr><td>{e(r.get('label'))}</td>"
                f"<td>{e('ignorée — ' + r['skipped'] if r.get('skipped') else r.get('count'))}</td></tr>"
                for r in rp.get("rules") or []
            )
            profile_section = (
                f"<h2>Profil de règles — {e(rp.get('label'))}</h2>"
                f"<p>{e(rp.get('rules_broken'))} règle(s) métier enfreinte(s) sur {e(rp.get('rules_applied'))} appliquée(s).</p>"
                "<table><thead><tr><th>Règle / contrôle</th><th>Lignes concernées</th></tr></thead>"
                f"<tbody>{rows}</tbody></table>"
            )
        cats = "".join(
            f"<tr><td>{e(k)}</td><td>{e(v)}</td></tr>" for k, v in totals["by_category"].items()
        )
        decisions = "".join(
            f"<tr><td>{e(d['decision'])}</td><td>{e(d.get('anomaly_id'))}</td>"
            f"<td>{e(d.get('decided_by'))}</td></tr>"
            for d in payload["decisions"]
        ) or "<tr><td colspan='3'>Aucune décision enregistrée</td></tr>"
        # Pas de script ni d'attribut onclick : la page reste compatible avec une CSP stricte.
        return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"/>
<title>Rapport — {e(a['original_filename'])}{' — ' + e(a['sheet_name']) if a.get('sheet_name') else ''}</title>
<style>
body{{font-family:Segoe UI,sans-serif;margin:2rem;color:#334155}}
h1{{color:#072a66}} table{{border-collapse:collapse;width:100%;margin:1rem 0}}
th,td{{border:1px solid #dbe3f0;padding:.5rem;text-align:left}}
th{{background:#e8eef8}} .meta{{color:#64748b}}
@media print{{.hint{{display:none}}}}
</style></head><body>
<p class="meta hint">Imprimer / PDF : Ctrl+P (⌘P sur Mac).</p>
<h1>Rapport d’anomalies — INSTAD Data Quality AI</h1>
<p class="meta">{e(payload['generated_at'])} · v{e(payload['version'])}</p>
<p><strong>Fichier :</strong> {e(a['original_filename'])}{sheet_line}<br/>
<strong>Score :</strong> {e(a['quality_score'])} / 100{structure_note}<br/>
<strong>SHA-256 :</strong> <code>{e(a['sha256'])}</code><br/>
<strong>Dimensions :</strong> {e(a['row_count'])} × {e(a['column_count'])}{profile_line}</p>
{profile_section}
<h2>Anomalies</h2>
<p>Total {e(totals['total'])} · Erreurs {e(totals['errors'])} · À vérifier {e(totals['to_verify'])}</p>
<table><thead><tr><th>Catégorie</th><th>Nombre</th></tr></thead><tbody>{cats}</tbody></table>
<h2>Décisions humaines</h2>
<table><thead><tr><th>Décision</th><th>Anomalie</th><th>Par</th></tr></thead><tbody>{decisions}</tbody></table>
<p class="meta">Original non modifié · Pas de microdonnées dans ce rapport.</p>
</body></html>"""
