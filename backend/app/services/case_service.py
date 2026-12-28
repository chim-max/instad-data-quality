"""Décisions par « cas » : une cellule (ligne + colonne) peut être signalée par plusieurs
détecteurs (Incohérence, Atypique IQR, hors domaine…). Une décision porte sur le cas entier.

Vocabulaire
- Cas d'une anomalie de cellule : « r:colonne ». Ses voisines = autres anomalies de la même
  cellule. Les anomalies de LIGNE (Isolation Forest, doublons, sans colonne) sont « liées » à
  toutes les cellules de leur ligne ; leur propre cas est « r:* ».
- Statuts ouverts : pending, to_reevaluate. Fermés : resolved_by_correction, value_confirmed,
  resolved_row_deleted, rejected (faux positif), approved (anciennes décisions).
  ignored : reste visible (ambre). obsolete : anomalie re-détectée sur une valeur qui a changé.
- Chaque décision mémorise la valeur sur laquelle elle porte (value_ref). Si la copie de
  travail change (ex. annulation d'une correction), la décision devient obsolète et
  l'anomalie repasse « en attente ».
- Une action utilisateur = un action_id commun à toutes les décisions/corrections produites :
  l'annulation désactive l'action entière.

Le fichier original n'est jamais lu ni modifié ici : tout passe par la copie de travail.
"""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from fastapi import HTTPException, status as http_status
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.analysis import Analysis, Anomaly, Correction, Decision
from app.schemas.analysis import DatasetProfile, ScoreBreakdown, SpssDictionary
from app.services.anomaly_service import AnomalyService, DetectedAnomaly
from app.services.coherence_service import CoherenceService
from app.services import excel_audit_service as excel_audit
from app.services.format_service import FormatService
from app.services.outlier_service import OutlierService
from app.services.profile_rules_service import ProfileRulesService
from app.services.profiling_service import ProfilingService
from app.services.scoring_service import ScoringService
from app.services.validation_service import ValidationService
from app.services.working_copy_service import _EFFECTIVE_CACHE, WorkingCopyService, cached_working_frame
from app.services.yaml_rules_service import YamlRulesService

OPEN = {"pending", "to_reevaluate"}
RESOLVED = {"resolved_by_correction", "value_confirmed", "resolved_row_deleted", "rejected", "approved"}
# Résolutions par décision humaine sans changement de valeur (comptent pour le score).
HUMAN_CLOSED = {"value_confirmed", "rejected", "approved"}
LEGACY_STATUS = {"approve": "approved", "reject": "rejected", "ignore": "ignored", "pending": "pending"}
SUMMARY_CATEGORIES = {
    "coherence_summary",
    "validity_summary",
    "rules_summary",
    "outlier_summary",
    "format_summary",
    "profile_summary",
    "excel_audit_summary",
}
# Contrôles de format : comptent dans la dimension « validité » du score.
FORMAT_CATEGORIES = {"html_tags", "invalid_date"}
ROW_LEVEL_CATEGORIES = {"outlier_iforest", "duplicate"}
# Cartes « colonne entière » / synthèses recomptées sur la copie de travail corrigée (lignes
# supprimées exclues) en relançant les mêmes détecteurs. Les atypiques ne le sont pas : leurs
# bornes dépendent de toute la distribution, leurs cartes gardent les signalements initiaux.
RECOUNTED_CATEGORIES = {
    "missing",
    "duplicate",
    "duplicate_id",
    "html_tags",
    "invalid_date",
    "format_summary",
    "invalid_domain",
    "validity_summary",
    "incoherence",
    "coherence_summary",
    "rule_violation",
    "rules_summary",
    "profile_summary",
}
# Cartes recalculées, par version de la copie de travail (analyse, fichier, journal).
_LIVE_CARDS_CACHE: dict[tuple[str, str, float, int], dict[tuple[str, str | None], DetectedAnomaly]] = {}

CATEGORY_LABELS = {
    "missing": "Valeur manquante",
    "duplicate": "Doublon",
    "duplicate_id": "Identifiant dupliqué",
    "invalid_domain": "Hors domaine",
    "incoherence": "Incohérence",
    "outlier_iqr": "Atypique (IQR)",
    "outlier_iforest": "Atypique (Isolation Forest)",
    "rule_violation": "Règle métier",
    "html_tags": "Balises HTML",
    "invalid_date": "Date invalide",
    "formula_mismatch": "Formule différente",
    "formula_typed": "Nombre saisi parmi des formules",
    "total_check": "Ligne TOTAL",
    "summary_check": "Récapitulatif",
    "excel_error": "Erreur Excel",
    "type_mismatch": "Texte à la place d'un nombre ou d'une date",
    "format_minority": "Format différent",
    "sign_unexpected": "Signe inattendu",
    "duplicate_value": "Valeur en double",
    "row_repeated": "Ligne répétée",
    "spelling_variant": "Variante d'écriture",
    "date_order": "Ordre des dates",
    "date_far": "Date loin des autres",
    "conditional_empty": "Vide conditionnel",
    "isolated_row": "Ligne isolée",
    "amount_order": "Ordre des montants",
    "impossible_date": "Date impossible",
}


def category_label(category: str) -> str:
    return CATEGORY_LABELS.get(category, category)


def canon(value: Any) -> str | None:
    """Forme canonique d'une valeur pour comparer « 41 », 41 et 41.0."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    if text == "":
        return None
    try:
        number = float(text.replace(",", "."))
        if math.isfinite(number):
            return format(number, ".15g")
    except ValueError:
        pass
    return text


def case_id_of(anomaly: Anomaly) -> str | None:
    if anomaly.row_index is None:
        return None
    return f"{anomaly.row_index}:{anomaly.column_name or '*'}"


def _extra(anomaly: Anomaly) -> dict[str, Any]:
    try:
        return json.loads(anomaly.extra_json) if anomaly.extra_json else {}
    except ValueError:
        return {}


@dataclass
class AnomalyState:
    status: str = "pending"
    via_category: str | None = None
    stale: bool = False  # une décision existait mais la valeur a changé depuis
    decision: Decision | None = None  # décision en vigueur (date, auteur, justification)


# Regroupement des statuts pour les compteurs et filtres communs aux deux pages
# (résultats et Validation) : En attente / Résolu / Rejeté / Ignoré.
STATUS_GROUP = {
    "pending": "pending",
    "to_reevaluate": "pending",
    "resolved_by_correction": "resolved",
    "value_confirmed": "resolved",
    "approved": "resolved",
    "resolved_row_deleted": "resolved",
    "rejected": "rejected",
    "ignored": "ignored",
}
# Statut d'un cas qui regroupe plusieurs anomalies : le plus « ouvert » l'emporte.
_GROUP_PRIORITY = ("pending", "ignored", "rejected", "resolved")


@dataclass
class _Batch:
    """État d'un lot de décisions (une requête) : re-détection faite une seule fois à la fin."""

    action_ids: list[str] = field(default_factory=list)
    decided: set[str] = field(default_factory=set)
    corrected_cells: dict[tuple[int, str], dict[str, Any]] = field(default_factory=dict)
    states: dict[str, AnomalyState] | None = None


class CaseService:
    def __init__(self, settings: Settings, db: Session):
        self.settings = settings
        self.db = db
        self.working = WorkingCopyService(settings, db)
        self.missing = AnomalyService()
        self.validation = ValidationService()
        self.coherence = CoherenceService()
        self.formats = FormatService()
        self.yaml_rules = YamlRulesService()
        self.profile_rules = ProfileRulesService()
        self.outliers = OutlierService(
            max_if_rows=getattr(settings, "outlier_max_if_rows", 4000),
            n_estimators=getattr(settings, "outlier_n_estimators", 40),
        )
        self.profiling = ProfilingService(settings)
        self.scoring = ScoringService(settings)

    # ================================================================ lecture
    def _anomalies(self, analysis_id: str) -> list[Anomaly]:
        return self.db.query(Anomaly).filter(Anomaly.analysis_id == analysis_id).all()

    def _current_ref(self, df: pd.DataFrame, anomaly: Anomaly) -> str | None:
        """Valeur actuelle (canonique) de l'emplacement de l'anomalie dans la copie de travail."""
        row = anomaly.row_index
        if row is None or not 0 <= row < len(df):
            return None
        if anomaly.column_name:
            if anomaly.column_name not in df.columns:
                return None
            return canon(df.iloc[row, df.columns.get_loc(anomaly.column_name)])
        return self._row_signature(df, row)

    @staticmethod
    def _row_signature(df: pd.DataFrame, row: int) -> str:
        values = "|".join(str(canon(v)) for v in df.iloc[row].tolist())
        return "row:" + hashlib.sha1(values.encode("utf-8")).hexdigest()

    @staticmethod
    def _structure_dict(analysis: Analysis) -> dict[str, Any] | None:
        if not getattr(analysis, "structure_json", None):
            return None
        try:
            return json.loads(analysis.structure_json)
        except ValueError:
            return None

    def _exempt(self, analysis: Analysis, df: pd.DataFrame, active) -> dict[str, pd.Series]:
        """Cellules vides légitimes : profil de règles + formules Excel sans résultat enregistré."""
        return excel_audit.merge_exempt(
            self.profile_rules.missing_exempt(df, active), excel_audit.uncached_exempt(self._structure_dict(analysis))
        )

    def live_cards(self, analysis: Analysis) -> dict[tuple[str, str | None], DetectedAnomaly] | None:
        """Cartes « colonne entière » recalculées sur la copie de travail corrigée.

        None tant que rien n'a changé (aucune correction ni suppression) : les cartes enregistrées
        sont alors exactes. Sinon : (catégorie, colonne) → carte re-détectée, pour les catégories de
        RECOUNTED_CATEGORIES ; une carte absente signifie qu'il n'y a plus rien à signaler.
        """
        if not analysis.working_path:
            return None
        df, deleted = self.working.effective(analysis)
        base = cached_working_frame(self.working.files, Path(analysis.working_path))
        if df is base and not deleted:
            return None
        path = Path(analysis.working_path)
        key = (analysis.id, str(path), path.stat().st_mtime, self.working._version(analysis.id))
        hit = _LIVE_CARDS_CACHE.get(key)
        if hit is not None:
            return hit

        keep = np.ones(len(df), dtype=bool)
        keep[[i for i in deleted if 0 <= i < len(df)]] = False
        view = df[keep]
        anomalies = self._anomalies(analysis.id)
        fmt = next((_extra(a) for a in anomalies if a.category == "format_summary"), None)
        dictionary = None
        if analysis.dictionary_json:
            try:
                dictionary = SpssDictionary.model_validate_json(analysis.dictionary_json)
            except ValueError:
                dictionary = None
        found: list[DetectedAnomaly] = []
        active = self.profile_rules.stored_profile(anomalies)
        found += self.missing.detect_all(view, analysis.id_column, missing_exempt=self._exempt(analysis, view, active))
        if fmt is not None:  # anciennes analyses : pas de contrôle de format
            found += self.formats.detect_all(
                view, date_columns=list(fmt.get("date_columns") or []), future_check=bool(fmt.get("future_check"))
            )
        found += self.validation.validate(view, dictionary=dictionary)
        found += self.coherence.detect_all(view)
        found += self.yaml_rules.detect_all(view)
        found += self.profile_rules.detect_all(view, active)
        # Cellules déjà jugées par une règle du profil (« vide attendu ») : pas de carte générique en plus.
        found = excel_audit.drop_covered_missing(found, excel_audit.covered_by_profile(found))
        cards = {
            (det.category, det.column_name): det
            for det in found
            if det.row_index is None and det.category in RECOUNTED_CATEGORIES
        }
        if len(_LIVE_CARDS_CACHE) >= 2:
            _LIVE_CARDS_CACHE.pop(next(iter(_LIVE_CARDS_CACHE)))
        _LIVE_CARDS_CACHE[key] = cards
        return cards

    def _open_rule_rows(
        self,
        analysis: Analysis,
        extra: dict,
        anomalies: list[Anomaly],
        states: dict[str, AnomalyState],
        deleted: set[int] | list[int],
    ) -> list[int]:
        """Lignes encore en défaut pour les règles du profil, en positions d'origine.

        Recalculées sur la vue (renumérotée après suppression) ; une ligne dont la carte a été confirmée,
        rejetée ou corrigée, ou toutes les lignes d'une règle dont la carte de colonne est close, ne comptent plus.
        """
        gone = set(int(i) for i in deleted)
        total = len(self.working.effective(analysis)[0])
        origin = [i for i in range(total) if i not in gone]
        closed_rows: set[tuple[str, int]] = set()
        closed_rules: set[str] = set()
        for a in anomalies:
            if a.category != "rule_violation" or not (a.method or "").startswith("profil_"):
                continue
            if states[a.id].status not in HUMAN_CLOSED and states[a.id].status not in RESOLVED:
                continue
            rid = str(_extra(a).get("rule_id"))
            if a.row_index is None:
                closed_rules.add(rid)
            else:
                closed_rows.add((rid, int(a.row_index)))
        rows: set[int] = set()
        for rule in extra.get("rules") or []:
            rid = str(rule.get("id"))
            if rule.get("skipped") or rule.get("kind") != "regle" or rid in closed_rules:
                continue
            for r in rule.get("rows") or []:
                pos = origin[int(r)] if 0 <= int(r) < len(origin) else int(r)
                if (rid, pos) not in closed_rows:
                    rows.add(pos)
        return sorted(rows)

    def states(self, analysis: Analysis, anomalies: list[Anomaly] | None = None) -> dict[str, AnomalyState]:
        """Statut courant de chaque anomalie (dernière décision active et non obsolète)."""
        anomalies = anomalies if anomalies is not None else self._anomalies(analysis.id)
        live = self.live_cards(analysis)
        decisions = (
            self.db.query(Decision)
            .filter(
                Decision.analysis_id == analysis.id,
                Decision.anomaly_id.isnot(None),
                Decision.active.is_(True),
            )
            .order_by(Decision.created_at.asc())
            .all()
        )
        latest: dict[str, Decision] = {}
        for d in decisions:
            latest[d.anomaly_id] = d  # type: ignore[index]

        needs_frame = any(d.value_ref for d in latest.values()) or any(
            "detected_on" in _extra(a) for a in anomalies if a.extra_json
        )
        df = self.working.effective(analysis)[0] if needs_frame else None

        result: dict[str, AnomalyState] = {}
        for a in anomalies:
            if (
                live is not None
                and a.row_index is None
                and a.category in RECOUNTED_CATEGORIES
                and (a.category, a.column_name) not in live
            ):
                # Carte « colonne entière » dont le compte est tombé à 0 sur la copie corrigée.
                result[a.id] = AnomalyState(status="obsolete")
                continue
            state = AnomalyState()
            extra = _extra(a) if a.extra_json else {}
            if df is not None and "detected_on" in extra and self._current_ref(df, a) != extra["detected_on"]:
                # Détectée sur une valeur qui n'est plus celle de la copie de travail.
                result[a.id] = AnomalyState(status="obsolete")
                continue
            d = latest.get(a.id)
            if d is not None:
                stale = bool(d.value_ref) and df is not None and self._current_ref(df, a) != d.value_ref
                if stale:
                    state.stale = True
                else:
                    state.status = d.status or LEGACY_STATUS.get(d.decision, "pending")
                    state.decision = d
                    if state.status != "pending" and d.via_category and d.via_category != a.category:
                        state.via_category = d.via_category
            result[a.id] = state
        return result

    def describe(self, analysis: Analysis, anomalies: list[Anomaly]) -> dict[str, dict[str, Any]]:
        """Champs « cas » ajoutés à chaque anomalie : statut, cas, autres détecteurs."""
        everything = self._anomalies(analysis.id)
        states = self.states(analysis, everything)
        live = self.live_cards(analysis)
        by_cell: dict[tuple[int, str], list[Anomaly]] = {}
        by_row: dict[int, list[Anomaly]] = {}
        for a in everything:
            if a.row_index is None or states[a.id].status == "obsolete":
                continue
            if a.column_name:
                by_cell.setdefault((a.row_index, a.column_name), []).append(a)
            else:
                by_row.setdefault(a.row_index, []).append(a)

        def brief(items: list[Anomaly], exclude: str) -> list[dict[str, Any]]:
            return [
                {
                    "anomaly_id": s.id,
                    "category": s.category,
                    "severity": s.severity,
                    "status": states[s.id].status,
                }
                for s in items
                if s.id != exclude
            ]

        out: dict[str, dict[str, Any]] = {}
        for a in anomalies:
            st = states.get(a.id, AnomalyState())
            d = st.decision if st.status != "pending" else None
            info: dict[str, Any] = {
                "status": st.status,
                "case_id": case_id_of(a),
                "resolved_via": category_label(st.via_category) if st.via_category else None,
                "stale_decision": st.stale,
                "case_detectors": [],
                "row_detectors": [],
                # Décision en vigueur, lue en base : identique sur toutes les pages.
                "decided_at": d.created_at if d else None,
                "decided_by": d.decided_by if d else None,
                "decision_comment": d.comment if d else None,
                "decided_value": d.value_ref if d and not (d.value_ref or "").startswith("row:") else None,
            }
            fresh = live.get((a.category, a.column_name)) if live is not None and a.row_index is None else None
            if fresh is not None:
                # Texte et comptes de la carte recalculés sur la copie de travail corrigée.
                info["live_explanation"] = fresh.explanation
                info["live_extra"] = dict(fresh.extra or {})
            if a.row_index is not None:
                if a.column_name:
                    info["case_detectors"] = brief(by_cell.get((a.row_index, a.column_name), []), a.id)
                    info["row_detectors"] = brief(by_row.get(a.row_index, []), a.id)
                else:
                    info["case_detectors"] = brief(by_row.get(a.row_index, []), a.id)
            out[a.id] = info
        return out

    @staticmethod
    def case_counts(anomalies: list[Anomaly], states: dict[str, AnomalyState]) -> dict[str, int]:
        """Compteurs par CAS (cellule « ligne:colonne », ou carte « colonne entière »).

        Source unique des compteurs des deux pages : en attente / résolus / rejetés / ignorés.
        Un cas dont une anomalie est encore ouverte reste « en attente ».
        """
        groups: dict[str, set[str]] = {}
        for a in anomalies:
            if a.category in SUMMARY_CATEGORIES:
                continue  # carte de synthèse : une information, pas un cas à traiter (ni dans D, ni dans F)
            group = STATUS_GROUP.get(states.get(a.id, AnomalyState()).status)
            if group is None:  # obsolète : plus affichée
                continue
            key = case_id_of(a) or f"card:{a.id}"
            groups.setdefault(key, set()).add(group)
        counts = {name: 0 for name in _GROUP_PRIORITY}
        for found in groups.values():
            counts[next(g for g in _GROUP_PRIORITY if g in found)] += 1
        counts["total"] = len(groups)
        counts["treated"] = counts["total"] - counts["pending"]
        return counts

    # ============================================================== décisions
    def new_batch(self) -> _Batch:
        return _Batch()

    def _siblings(self, anomaly: Anomaly) -> list[Anomaly]:
        """Autres anomalies du même cas (même cellule ; ou autres anomalies de ligne)."""
        query = self.db.query(Anomaly).filter(
            Anomaly.analysis_id == anomaly.analysis_id,
            Anomaly.row_index == anomaly.row_index,
            Anomaly.id != anomaly.id,
        )
        if anomaly.column_name:
            query = query.filter(Anomaly.column_name == anomaly.column_name)
        else:
            query = query.filter(Anomaly.column_name.is_(None))
        return query.all()

    def _row_level(self, analysis_id: str, row: int) -> list[Anomaly]:
        return (
            self.db.query(Anomaly)
            .filter(
                Anomaly.analysis_id == analysis_id,
                Anomaly.row_index == row,
                Anomaly.column_name.is_(None),
            )
            .all()
        )

    def _add_decision(
        self,
        analysis: Analysis,
        anomaly: Anomaly,
        verb: str,
        status: str,
        *,
        action_id: str,
        value_ref: str | None,
        comment: str | None,
        decided_by: str,
        via: Anomaly,
        batch: _Batch,
    ) -> Decision:
        row = Decision(
            analysis_id=analysis.id,
            anomaly_id=anomaly.id,
            decision=verb,
            status=status,
            comment=comment or None,
            decided_by=decided_by,
            value_ref=value_ref,
            case_id=case_id_of(via),
            action_id=action_id,
            via_category=via.category,
        )
        self.db.add(row)
        batch.decided.add(anomaly.id)
        return row

    def clean_html_column(
        self,
        analysis: Analysis,
        card: Anomaly,
        *,
        action_id: str,
        comment: str | None,
        decided_by: str,
        batch: _Batch,
    ) -> int:
        """Carte « colonne entière » Balises HTML validée : nettoie toute la colonne.

        Une seule correction « strip_html » (rejouée sur la copie de travail) ; les anomalies
        de cellule encore ouvertes de la colonne passent « resolved_by_correction ».
        """
        states = batch.states if batch.states is not None else self.states(analysis)
        self.db.add(
            Correction(
                analysis_id=analysis.id,
                anomaly_id=card.id,
                kind="strip_html",
                column_name=card.column_name,
                decision="approve",
                justification=comment or "Balises HTML retirées de toute la colonne.",
                action_id=action_id,
            )
        )
        self.db.flush()  # la copie effective voit la colonne nettoyée
        df = self.working.effective(analysis)[0]
        cells = (
            self.db.query(Anomaly)
            .filter(
                Anomaly.analysis_id == analysis.id,
                Anomaly.category == "html_tags",
                Anomaly.column_name == card.column_name,
                Anomaly.row_index.isnot(None),
            )
            .all()
        )
        closed = 0
        for cell in cells:
            if cell.id in batch.decided or states.get(cell.id, AnomalyState()).status not in OPEN | {"ignored"}:
                continue
            self._add_decision(
                analysis,
                cell,
                "approve",
                "resolved_by_correction",
                action_id=action_id,
                value_ref=self._current_ref(df, cell),
                comment=comment,
                decided_by=decided_by,
                via=card,
                batch=batch,
            )
            closed += 1
        return closed

    def decide(
        self,
        analysis: Analysis,
        anomaly: Anomaly,
        verb: str,
        *,
        corrected_value: str | None = None,
        justification: str | None = None,
        also_apply: list[str] | None = None,
        clear_value: bool = False,
        decided_by: str = "agent_humain",
        batch: _Batch,
    ) -> int:
        """Applique une décision au cas de `anomaly`. Renvoie le nombre d'anomalies fermées.

        `clear_value` (« Mettre à vide ») : Valider en vidant la cellule ; une valeur manquante
        y sera ensuite détectée comme pour toute correction.
        Ne fait pas de commit : appeler `finish(batch)` puis valider la transaction.
        """
        if anomaly.id in batch.decided:
            return 0
        if batch.states is None:
            batch.states = self.states(analysis)
        states = batch.states
        justification = (justification or "").strip() or None
        action_id = str(uuid.uuid4())
        batch.action_ids.append(action_id)

        df = self.working.effective(analysis)[0]
        current_ref = self._current_ref(df, anomaly)
        siblings = self._siblings(anomaly) if anomaly.row_index is not None else []
        open_sibs = [s for s in siblings if states.get(s.id, AnomalyState()).status in OPEN | {"ignored"}]
        old_text = (
            None
            if anomaly.row_index is None or not anomaly.column_name
            else self.working.current_value(analysis, anomaly.row_index, anomaly.column_name)
        )
        log = Correction(
            analysis_id=analysis.id,
            anomaly_id=anomaly.id,
            kind="decision",
            row_index=anomaly.row_index,
            column_name=anomaly.column_name,
            old_value=old_text if anomaly.column_name else anomaly.current_value,
            decision=verb,
            justification=justification,
            case_id=case_id_of(anomaly),
            action_id=action_id,
        )
        closed: list[dict[str, Any]] = []

        def close(target: Anomaly, status: str, value_ref: str | None, decision_verb: str = verb) -> None:
            self._add_decision(
                analysis,
                target,
                decision_verb,
                status,
                action_id=action_id,
                value_ref=value_ref,
                comment=justification,
                decided_by=decided_by,
                via=anomaly,
                batch=batch,
            )
            closed.append({"anomaly_id": target.id, "category": target.category, "status": status})

        new_value = canon(corrected_value) if corrected_value is not None else None
        is_cell = anomaly.row_index is not None and bool(anomaly.column_name)
        if clear_value:
            if verb != "approve" or not is_cell:
                raise HTTPException(
                    status_code=http_status.HTTP_400_BAD_REQUEST,
                    detail="« Mettre à vide » ne s'applique qu'à la validation d'une cellule.",
                )
            if current_ref is None:
                raise HTTPException(status_code=http_status.HTTP_400_BAD_REQUEST, detail="La cellule est déjà vide.")
            corrected_value = ""
        changes_value = (
            verb == "approve"
            and is_cell
            and (clear_value or (new_value is not None and new_value != current_ref))
        )

        if verb == "approve" and changes_value:
            # 1) Correction de la copie de travail + fermeture de tout le cas.
            value = str(corrected_value).strip()
            log.kind = "cell"
            log.new_value = value
            self.db.add(log)
            self.db.flush()  # rend la correction visible pour la copie effective
            df_after = self.working.effective(analysis)[0]
            ref_after = self._current_ref(df_after, anomaly)
            close(anomaly, "resolved_by_correction", ref_after)
            for s in siblings:
                if s.id not in batch.decided:
                    close(s, "resolved_by_correction", ref_after)
            batch.corrected_cells[(anomaly.row_index, anomaly.column_name)] = {  # type: ignore[index]
                "action_id": action_id,
                "log": log,
                "via": anomaly,
                "decided_by": decided_by,
            }
        elif verb == "approve":
            # 2) Valeur confirmée sans changement : ferme les « à vérifier » du cas.
            errors = [a for a in [anomaly, *open_sibs] if a.severity == "error"]
            if errors and not justification:
                raise HTTPException(
                    status_code=http_status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "Justification obligatoire : cette cellule viole une règle certaine ("
                        + ", ".join(sorted({category_label(e.category) for e in errors}))
                        + "). Confirmer la valeur telle quelle doit être justifié."
                    ),
                )
            if anomaly.row_index is None:
                close(anomaly, "approved", None)
            else:
                close(anomaly, "value_confirmed", current_ref)
                for s in open_sibs:
                    if s.severity == "to_verify" and s.id not in batch.decided:
                        close(s, "value_confirmed", current_ref)
            self.db.add(log)
        elif verb == "reject":
            # 3) Faux positif : justification obligatoire, cascade choisie par l'utilisateur.
            if not justification:
                raise HTTPException(
                    status_code=http_status.HTTP_400_BAD_REQUEST,
                    detail="Une justification est obligatoire pour rejeter une anomalie (faux positif).",
                )
            chosen = (
                {s.id for s in open_sibs if s.severity == "to_verify"}
                if also_apply is None
                else set(also_apply)
            )
            close(anomaly, "rejected", current_ref)
            for s in open_sibs:
                if s.id in chosen and s.id not in batch.decided:
                    close(s, "rejected", current_ref)
            self.db.add(log)
        elif verb == "ignore":
            # 4) Ignorer : tout le cas, sans justification ; reste visible (ambre).
            close(anomaly, "ignored", current_ref)
            for s in open_sibs:
                if s.id not in batch.decided:
                    close(s, "ignored", current_ref)
            self.db.add(log)
        else:
            raise HTTPException(status_code=400, detail="Décision invalide.")

        log.closed_json = json.dumps({"closed": closed}, ensure_ascii=False)
        return len(closed)

    # ============================================================ re-détection
    def finish(self, analysis: Analysis, batch: _Batch) -> None:
        """Après les corrections d'un lot : re-détection ciblée sur les cellules corrigées.

        - nouvelles anomalies sur la valeur corrigée → ajoutées « en attente » ;
        - anomalies de ligne (Isolation Forest, doublon) des lignes corrigées → réévaluées :
          toujours signalées → « to_reevaluate », sinon → « resolved_by_correction ».
        """
        if not batch.corrected_cells:
            return
        self.db.flush()
        df, deleted = self.working.effective(analysis)
        positions = np.array([i for i in range(len(df)) if i not in deleted], dtype=int)
        view = df.iloc[positions]
        view.index = positions
        existing = self._anomalies(analysis.id)
        active = self.profile_rules.stored_profile(existing)  # cellules vides légitimes du profil
        summary = {a.category: _extra(a) for a in existing if a.row_index is None and a.column_name is None}
        dictionary = None
        if analysis.dictionary_json:
            try:
                dictionary = SpssDictionary.model_validate_json(analysis.dictionary_json)
            except ValueError:
                dictionary = None

        rows = sorted({r for r, _ in batch.corrected_cells})
        # Colonnes de dates figées à l'analyse initiale (une seule ligne ne suffit pas à les deviner).
        fmt_info = summary.get("format_summary")
        date_cols = list(fmt_info.get("date_columns") or []) if fmt_info else None
        # --- détecteurs de ligne (Isolation Forest, doublons), une seule fois pour le lot
        if_flagged: set[int] | None = None
        if_info = summary.get("outlier_iforest") or next(
            (_extra(a) for a in existing if a.category == "outlier_iforest" and a.row_index is None), None
        )
        if if_info and if_info.get("features"):
            results = self.outliers.detect_isolation_forest(view, list(if_info["features"]))
            flag = next((a for a in results if a.row_index is None), None)
            if_flagged = {int(positions[i]) for i in (flag.extra.get("all_row_indices", []) if flag else [])}
        dup_mask = view.duplicated(keep=False)
        dup_rows = {int(i) for i in view.index[dup_mask.to_numpy()]}
        iqr_cols = set((summary.get("outlier_summary") or {}).get("iqr_columns_tested") or [])

        new_rows: list[Anomaly] = []
        for (row, column), info in batch.corrected_cells.items():
            log: Correction = info["log"]
            value_text = self.working.current_value(analysis, row, column)
            ref = canon(value_text)
            found: dict[str, DetectedAnomaly] = {}
            # Détecteurs « ligne par ligne » sur la seule ligne corrigée
            one = df.iloc[[row]]
            candidates: list[DetectedAnomaly] = []
            candidates += self.missing.detect_missing(one, self._exempt(analysis, one, active))
            candidates += self.validation.validate(one, dictionary=dictionary)
            candidates += self.coherence.detect_all(one)
            candidates += self.formats.detect_all(
                one, date_columns=date_cols, future_check=bool((fmt_info or {}).get("future_check"))
            )
            candidates += self.yaml_rules.detect_all(one)
            for det in candidates:
                if det.category in SUMMARY_CATEGORIES or det.column_name != column:
                    continue
                if det.row_index not in (None, row):
                    continue
                if det.category not in found or det.row_index is not None:
                    found[det.category] = det
            # IQR : bornes calculées sur toute la colonne
            if column in iqr_cols:
                collector: dict[int, list[str]] = {}
                iqr = self.outliers.detect_iqr(view.reset_index(drop=True), [column], collector=collector)
                pos = int(np.searchsorted(positions, row))
                if pos in collector:
                    summ = next((a for a in iqr if a.row_index is None), None)
                    low = (summ.extra or {}).get("low") if summ else None
                    high = (summ.extra or {}).get("high") if summ else None
                    bounds = f" hors de [{low:.2f} ; {high:.2f}]" if low is not None and high is not None else ""
                    found["outlier_iqr"] = DetectedAnomaly(
                        category="outlier_iqr",
                        severity="to_verify",
                        column_name=column,
                        row_index=row,
                        current_value=value_text,
                        explanation=(
                            f"Ligne {row + 1} · « {column} » = {value_text} : valeur corrigée encore atypique"
                            f"{bounds} (IQR). À vérifier."
                        ),
                        proposed_action="verify",
                        method="iqr_1_5",
                        extra={"low": low, "high": high},
                    )
            new_cats: list[str] = []
            for det in found.values():
                extra = dict(det.extra or {})
                extra.update({"detected_on": ref, "redetected": True, "action_id": info["action_id"]})
                explanation = det.explanation
                if det.row_index is None:
                    explanation = f"Ligne {row + 1} · « {column} » : {explanation} (re-détection après correction)"
                new_rows.append(
                    Anomaly(
                        analysis_id=analysis.id,
                        category=det.category,
                        severity=det.severity,
                        column_name=column,
                        row_index=row,
                        current_value=value_text,
                        explanation=explanation,
                        proposed_action=det.proposed_action,
                        method=det.method,
                        extra_json=json.dumps(extra, ensure_ascii=False, default=str),
                    )
                )
                new_cats.append(det.category)
            payload = json.loads(log.closed_json or "{}")
            payload["new"] = new_cats
            log.closed_json = json.dumps(payload, ensure_ascii=False)

        # --- anomalies de ligne des lignes corrigées : réévaluation
        for row in rows:
            first = next(info for (r, _), info in batch.corrected_cells.items() if r == row)
            log = first["log"]
            reevaluated: list[dict[str, Any]] = []
            row_ref = self._row_signature(df, row)
            present = set()
            for a in self._row_level(analysis.id, row):
                present.add(a.category)
                if a.id in batch.decided:
                    continue
                still = (
                    (if_flagged is not None and row in if_flagged)
                    if a.category == "outlier_iforest"
                    else (row in dup_rows if a.category == "duplicate" else True)
                )
                status = "to_reevaluate" if still else "resolved_by_correction"
                self._add_decision(
                    analysis,
                    a,
                    "approve",
                    status,
                    action_id=first["action_id"],
                    value_ref=row_ref,
                    comment="Réévaluation après correction d'une cellule de la ligne.",
                    decided_by=first["decided_by"],
                    via=first["via"],
                    batch=batch,
                )
                reevaluated.append({"anomaly_id": a.id, "category": a.category, "status": status})
            # Nouvelle détection de ligne qui n'existait pas avant
            for category, flagged in (("outlier_iforest", if_flagged), ("duplicate", dup_rows)):
                if flagged is None or row not in flagged or category in present:
                    continue
                new_rows.append(
                    Anomaly(
                        analysis_id=analysis.id,
                        category=category,
                        severity="to_verify" if category == "outlier_iforest" else "error",
                        row_index=row,
                        explanation=(
                            f"Ligne {row + 1} : "
                            + (
                                "devenue atypique (Isolation Forest) après correction."
                                if category == "outlier_iforest"
                                else "devenue identique à une autre ligne après correction (doublon)."
                            )
                        ),
                        proposed_action="verify",
                        method="isolation_forest" if category == "outlier_iforest" else "exact_row_duplicate",
                        extra_json=json.dumps(
                            {"detected_on": row_ref, "redetected": True, "action_id": first["action_id"]}
                        ),
                    )
                )
                payload = json.loads(log.closed_json or "{}")
                payload.setdefault("new", []).append(category)
                log.closed_json = json.dumps(payload, ensure_ascii=False)
            if reevaluated:
                payload = json.loads(log.closed_json or "{}")
                payload["reevaluated"] = reevaluated
                log.closed_json = json.dumps(payload, ensure_ascii=False)
        self.db.add_all(new_rows)

    def forget_cache(self, analysis_id: str) -> None:
        """À appeler si la transaction est annulée (numéros de journal réutilisables)."""
        for key in [k for k in _EFFECTIVE_CACHE if k[0] == analysis_id]:
            _EFFECTIVE_CACHE.pop(key, None)

    # =============================================================== annulation
    def undo(self, analysis: Analysis, anomaly: Anomaly, decided_by: str = "agent_humain") -> int:
        """Annule l'action qui a produit la dernière décision de l'anomalie (sans commit)."""
        last = (
            self.db.query(Decision)
            .filter(Decision.anomaly_id == anomaly.id, Decision.active.is_(True))
            .order_by(Decision.created_at.desc())
            .first()
        )
        if last is None:
            raise HTTPException(status_code=400, detail="Aucune décision à annuler pour cette anomalie.")
        return self._undo_action(analysis, last.action_id, fallback=last, note="Décision annulée")

    def undo_actions(self, analysis: Analysis, action_ids: list[str]) -> int:
        """Annule toutes les actions d'un lot (sans commit). Ignore celles déjà annulées.

        Seules les actions de cette analyse sont prises en compte.
        """
        wanted = {a for a in action_ids if a}
        if not wanted:
            return 0
        live = {
            row.action_id
            for row in self.db.query(Decision.action_id).filter(
                Decision.analysis_id == analysis.id,
                Decision.action_id.in_(wanted),
                Decision.active.is_(True),
            )
        }
        reopened = 0
        for action_id in sorted(live):
            reopened += self._undo_action(analysis, action_id, fallback=None, note="Décision groupée annulée")
        return reopened

    def _undo_action(self, analysis: Analysis, action_id: str | None, fallback: Decision | None, note: str) -> int:
        if action_id:
            decisions = self.db.query(Decision).filter(Decision.action_id == action_id, Decision.active.is_(True)).all()
            corrections = (
                self.db.query(Correction).filter(Correction.action_id == action_id, Correction.active.is_(True)).all()
            )
        else:
            decisions = [fallback] if fallback else []
            corrections = []
        for d in decisions:
            d.active = False
        for c in corrections:
            c.active = False
        first = corrections[0] if corrections else None
        self.db.add(
            Correction(
                analysis_id=analysis.id,
                anomaly_id=fallback.anomaly_id if fallback else None,
                kind="undo",
                row_index=first.row_index if first else None,
                column_name=first.column_name if first else None,
                decision="undo",
                justification=note,
                action_id=action_id,
                closed_json=json.dumps({"reopened": [d.anomaly_id for d in decisions]}),
            )
        )
        return len(decisions)

    # ================================================================= doublons
    def drop_duplicates(self, analysis: Analysis, decided_by: str = "agent_humain") -> int:
        """Supprime (logiquement) les doublons ; ferme toutes les anomalies des lignes supprimées."""
        groups = self.working.duplicate_groups(analysis)
        to_drop = [i for group in groups for i in group[1:]]
        if not to_drop:
            raise HTTPException(status_code=http_status.HTTP_400_BAD_REQUEST, detail="Aucun doublon à supprimer.")
        action_id = str(uuid.uuid4())
        dropped = set(to_drop)
        states = self.states(analysis)
        closed: list[dict[str, Any]] = []
        for a in self._anomalies(analysis.id):
            st = states.get(a.id, AnomalyState()).status
            if st == "obsolete":
                continue
            if a.row_index is not None and a.row_index in dropped:
                status = "resolved_row_deleted"
            elif a.category == "duplicate" and st in OPEN | {"ignored"}:
                status = "resolved_by_correction"  # 1re occurrence conservée / résumé : plus de doublon
            else:
                continue
            self.db.add(
                Decision(
                    analysis_id=analysis.id,
                    anomaly_id=a.id,
                    decision="delete",
                    status=status,
                    comment="Doublons supprimés de la copie de travail (première occurrence conservée).",
                    decided_by=decided_by,
                    case_id=case_id_of(a),
                    action_id=action_id,
                    via_category="duplicate",
                )
            )
            closed.append({"anomaly_id": a.id, "category": a.category, "status": status})
        self.db.add(
            Correction(
                analysis_id=analysis.id,
                kind="drop_rows",
                decision="delete",
                new_value=f"{len(to_drop)} ligne(s) supprimée(s)",
                justification="Doublons supprimés de la copie de travail (première occurrence conservée).",
                rows_json=json.dumps({"rows": to_drop, "groups": len(groups)}),
                action_id=action_id,
                closed_json=json.dumps({"closed": closed}, ensure_ascii=False),
            )
        )
        self.db.commit()
        return len(to_drop)

    def undo_drop(self, analysis: Analysis) -> int:
        entry = (
            self.db.query(Correction)
            .filter(
                Correction.analysis_id == analysis.id,
                Correction.kind == "drop_rows",
                Correction.active.is_(True),
            )
            .order_by(Correction.seq.desc())
            .first()
        )
        if entry is None:
            raise HTTPException(status_code=400, detail="Aucune suppression de doublons à annuler.")
        restored = len(json.loads(entry.rows_json or "{}").get("rows", []))
        if entry.action_id:
            self._undo_action(analysis, entry.action_id, None, "Annulation de la suppression des doublons")
        else:
            entry.active = False
        self.db.commit()
        return restored

    # ==================================================================== score
    def current_score(self, analysis: Analysis) -> ScoreBreakdown | None:
        """Score recalculé sur la copie de travail corrigée, en tenant compte des décisions.

        - complétude / unicité : recalculées sur la copie de travail (lignes supprimées exclues) ;
        - validité / cohérence : contrôles relancés ; les anomalies confirmées ou rejetées par
          un humain ne pénalisent plus ;
        - atypiques : signalements initiaux moins ceux qui ont été traités.
        """
        initial = (
            ScoreBreakdown.model_validate_json(analysis.score_detail_json) if analysis.score_detail_json else None
        )
        has_activity = (
            self.db.query(Decision.id).filter(Decision.analysis_id == analysis.id, Decision.active.is_(True)).first()
            or self.db.query(Correction.seq)
            .filter(
                Correction.analysis_id == analysis.id,
                Correction.active.is_(True),
                Correction.kind.notin_(("decision", "undo", "reset")),
            )
            .first()
        )
        if not has_activity or initial is None:
            return initial
        view = self.working.materialize(analysis)
        profile: DatasetProfile = self.profiling.profile(view)
        dictionary = None
        if analysis.dictionary_json:
            try:
                dictionary = SpssDictionary.model_validate_json(analysis.dictionary_json)
            except ValueError:
                dictionary = None
        detected: list[DetectedAnomaly] = []
        detected += self.validation.validate(view, dictionary=dictionary)
        detected += self.coherence.detect_all(view)
        detected += self.profile_rules.detect_all(view, self.profile_rules.stored_profile(self._anomalies(analysis.id)))
        initial_fmt = next(
            (_extra(a) for a in self._anomalies(analysis.id) if a.category == "format_summary"), None
        )
        if initial_fmt is not None:  # anciennes analyses : pas de contrôle de format
            detected += self.formats.detect_all(
                view,
                date_columns=list(initial_fmt.get("date_columns") or []),
                future_check=bool(initial_fmt.get("future_check")),
            )

        anomalies = self._anomalies(analysis.id)
        states = self.states(analysis, anomalies)
        deleted = self.working.effective(analysis)[1]
        human: dict[str, int] = {}
        handled: dict[tuple[str, str | None], int] = {}
        for a in anomalies:
            if a.row_index is None:
                continue
            st = states[a.id].status
            if st in HUMAN_CLOSED:
                # Profil de règles : compté à part (sa synthèse a ses propres compteurs).
                key = f"profil:{a.category}" if (a.method or "").startswith("profil_") else a.category
                human[key] = human.get(key, 0) + 1
            # Lignes supprimées : comptées une seule fois, par deleted_outliers ci-dessous.
            if st in RESOLVED and a.row_index not in deleted:
                handled[(a.category, a.column_name)] = handled.get((a.category, a.column_name), 0) + 1
        for det in detected:
            if det.category == "coherence_summary":
                det.extra["incoherence_count"] = max(
                    0, int(det.extra.get("incoherence_count") or 0) - human.get("incoherence", 0)
                )
            if det.category == "validity_summary":
                det.extra["invalid_cells"] = max(
                    0, int(det.extra.get("invalid_cells") or 0) - human.get("invalid_domain", 0)
                )
            if det.category == "profile_summary" and det.extra.get("scoring") == "lignes":
                det.extra["rule_rows"] = self._open_rule_rows(analysis, det.extra, anomalies, states, deleted)
            if det.category == "profile_summary":
                det.extra["invalid_cells"] = max(
                    0, int(det.extra.get("invalid_cells") or 0) - human.get("profil:invalid_domain", 0)
                )
                det.extra["rules_broken"] = max(
                    0, int(det.extra.get("rules_broken") or 0) - human.get("profil:rule_violation", 0)
                )
            if det.category == "format_summary":
                det.extra["invalid_cells"] = max(
                    0,
                    int(det.extra.get("invalid_cells") or 0) - sum(human.get(c, 0) for c in FORMAT_CATEGORIES),
                )
        for a in anomalies:
            if a.row_index is not None or a.category not in {"outlier_iqr", "outlier_iforest", "outlier_summary"}:
                continue
            extra = _extra(a)
            if a.category != "outlier_summary":
                extra["invalid_count"] = max(
                    0,
                    int(extra.get("invalid_count") or 0)
                    - handled.get((a.category, a.column_name), 0)
                    - self.deleted_outliers(analysis, a, deleted),
                )
            detected.append(
                DetectedAnomaly(
                    category=a.category,
                    severity=a.severity,  # type: ignore[arg-type]
                    explanation=a.explanation,
                    column_name=a.column_name,
                    extra=extra,
                )
            )
        # Contrôles Excel : constats encore ouverts, répartis par dimension (validité, unicité, cohérence…).
        audit_card = next((a for a in anomalies if a.category == excel_audit.SUMMARY_CATEGORY), None)
        if audit_card is not None:
            extra = _extra(audit_card)
            items = []
            for a in anomalies:
                if a.category not in excel_audit.AUDIT_CATEGORIES:
                    continue
                info = _extra(a)
                if a.row_index is not None and (states[a.id].status in RESOLVED or a.row_index in deleted):
                    continue
                repeated = [p for p in (info.get("repeated_rows") or []) if p is None or int(p) not in deleted]
                items.append((info.get("kind"), a.row_index, a.column_name, repeated or None))
            # Positions des constats = positions d'origine : doublons exacts lus sur la copie complète, lignes
            # supprimées retirées (la vue `view` est renumérotée après une suppression).
            full = self.working.effective(analysis)[0]
            kept = full.drop(index=[i for i in deleted if 0 <= i < len(full)])
            exact = set(kept.index[kept.duplicated(keep=False)].tolist()) if len(kept) else set()
            extra.update(excel_audit.tally_extra(excel_audit.tally(items, len(full), exact)))
            detected.append(
                DetectedAnomaly(
                    category=audit_card.category,
                    severity="to_verify",
                    explanation=audit_card.explanation,
                    extra=extra,
                )
            )
        active = self.profile_rules.stored_profile(anomalies)
        uncached = excel_audit.uncached_exempt(self._structure_dict(analysis))
        return self.profile_rules.score(self.scoring, profile, view, active, detected, extra_exempt=uncached)


    # ============================================================ résumé / remise à zéro
    def changes_summary(self, analysis: Analysis) -> dict[str, Any]:
        """« Résumé des modifications » : Avant → Après de la copie de travail.

        Lignes supprimées, cellules corrigées (par colonne) et anomalies traitées par catégorie.
        Calculé sur la copie de travail effective ; l'original n'est jamais lu ici.
        """
        df, deleted = self.working.effective(analysis)
        base = cached_working_frame(self.working.files, Path(analysis.working_path))
        entries = (
            self.db.query(Correction)
            .filter(
                Correction.analysis_id == analysis.id,
                Correction.active.is_(True),
                Correction.kind.in_(("cell", "fill_column", "strip_html")),
            )
            .all()
        )
        changed: set[tuple[int, str]] = set()
        for entry in entries:
            col = entry.column_name
            if not col or col not in df.columns:
                continue
            if entry.kind == "cell" and entry.row_index is not None and 0 <= entry.row_index < len(df):
                changed.add((entry.row_index, col))
            elif entry.kind == "fill_column":
                filled = base[col].isna().to_numpy() & df[col].notna().to_numpy()
                changed.update((int(i), col) for i in np.flatnonzero(filled))
            elif entry.kind == "strip_html":
                differs = base[col].astype("string").fillna("") != df[col].astype("string").fillna("")
                changed.update((int(i), col) for i in np.flatnonzero(differs.to_numpy(dtype=bool)))
        by_column: dict[str, int] = {}
        cells = 0
        for row, col in changed:
            if row in deleted:
                continue
            before = canon(base.iloc[row, base.columns.get_loc(col)])
            after = canon(df.iloc[row, df.columns.get_loc(col)])
            if before != after:
                cells += 1
                by_column[col] = by_column.get(col, 0) + 1

        anomalies = self._anomalies(analysis.id)
        states = self.states(analysis, anomalies)
        groups = {
            "resolved_by_correction": "corrected",
            "resolved_row_deleted": "rows_deleted",
            "value_confirmed": "confirmed",
            "approved": "confirmed",
            "rejected": "rejected",
            "ignored": "ignored",
            "pending": "open",
            "to_reevaluate": "open",
        }
        by_category: dict[str, dict[str, Any]] = {}
        for a in anomalies:
            if a.row_index is None:
                continue
            key = groups.get(states[a.id].status)
            if key is None:  # obsolète
                continue
            item = by_category.setdefault(
                a.category,
                {
                    "category": a.category,
                    "label": category_label(a.category),
                    "corrected": 0,
                    "rows_deleted": 0,
                    "confirmed": 0,
                    "rejected": 0,
                    "ignored": 0,
                    "open": 0,
                },
            )
            item[key] += 1
        rows_before = int(analysis.row_count or len(df))
        removed = len([i for i in deleted if 0 <= i < len(df)])
        self._true_duplicate_totals(analysis, df, deleted, by_category)
        has_changes = bool(
            self.db.query(Decision.id).filter(Decision.analysis_id == analysis.id, Decision.active.is_(True)).first()
            or self.db.query(Correction.seq)
            .filter(
                Correction.analysis_id == analysis.id,
                Correction.active.is_(True),
                Correction.kind.notin_(("undo", "reset")),
            )
            .first()
        )
        remaining = self._remaining(analysis, df, deleted, anomalies, states)
        return {
            # Cas en attente / résolus / rejetés / ignorés (compteurs communs aux deux pages).
            "cases": self.case_counts(anomalies, states),
            "remaining": remaining,
            "remaining_total": sum(item["count"] for item in remaining),
            # Fichier corrigé proposé seulement quand plus rien n'est à traiter.
            "ready": not remaining,
            "rows_before": rows_before,
            "rows_after": rows_before - removed,
            "rows_removed": removed,
            "columns": int(analysis.column_count or len(df.columns)),
            "cells_corrected": cells,
            "cells_by_column": dict(sorted(by_column.items())),
            "by_category": sorted(by_category.values(), key=lambda x: x["label"]),
            "has_changes": has_changes,
        }

    def deleted_outliers(self, analysis: Analysis, card: Anomaly, deleted: frozenset[int]) -> int:
        """Atypiques d'une carte (IQR d'une colonne, Isolation Forest) situés dans des lignes supprimées.

        Mêmes règles que la détection initiale, sans la relancer :
        - Isolation Forest : la carte garde toutes ses lignes signalées (all_row_indices) ;
        - IQR : la carte ne garde que 50 lignes ; on compte donc les valeurs des lignes supprimées
          hors des bornes enregistrées (bornes déjà ramenées à l'échelle des valeurs, y compris log).
        """
        if not deleted or card.row_index is not None:
            return 0
        extra = _extra(card)
        if card.category == "outlier_iforest":
            return len({int(i) for i in extra.get("all_row_indices") or []} & set(deleted))
        if card.category != "outlier_iqr" or not card.column_name:
            return 0
        low, high = extra.get("low"), extra.get("high")
        base = cached_working_frame(self.working.files, Path(analysis.working_path))
        if low is None or high is None or card.column_name not in base.columns:
            return 0
        rows = sorted(i for i in deleted if 0 <= i < len(base))
        values = pd.to_numeric(base[card.column_name].iloc[rows], errors="coerce")
        if extra.get("scale") == "log":
            values = values.where(values > 0)  # la détection n'a porté que sur les valeurs positives
        return int((values.notna() & ((values < float(low)) | (values > float(high)))).sum())

    def _true_duplicate_totals(
        self,
        analysis: Analysis,
        df: pd.DataFrame,
        deleted: frozenset[int],
        by_category: dict[str, dict[str, Any]],
    ) -> None:
        """Ligne « Doublons » de G : vrais totaux, pas les cas de ligne (plafonnés à la détection).

        - lignes supprimées : lignes retirées par les suppressions de doublons actives ;
        - corrigées : premières occurrences conservées (un exemplaire par groupe supprimé) ;
        - en attente : lignes encore en double dans la copie de travail (à supprimer).
        Confirmées / rejetées / ignorées restent celles des décisions prises sur les cas.
        """
        item = by_category.get("duplicate")
        if item is None:
            return
        drops = (
            self.db.query(Correction)
            .filter(
                Correction.analysis_id == analysis.id,
                Correction.active.is_(True),
                Correction.kind == "drop_rows",
            )
            .all()
        )
        rows_deleted: set[int] = set()
        groups = 0
        for entry in drops:
            payload = json.loads(entry.rows_json or "{}")
            rows_deleted.update(int(i) for i in payload.get("rows", []) if 0 <= int(i) < len(df))
            groups += int(payload.get("groups") or 0)
        keep = np.ones(len(df), dtype=bool)
        keep[[i for i in deleted if 0 <= i < len(df)]] = False
        item["rows_deleted"] = len(rows_deleted)
        item["corrected"] = groups
        item["open"] = int(df[keep].duplicated(keep="first").sum())

    def _remaining(
        self,
        analysis: Analysis,
        df: pd.DataFrame,
        deleted: frozenset[int],
        anomalies: list[Anomaly],
        states: dict[str, AnomalyState],
    ) -> list[dict[str, Any]]:
        """Problèmes encore présents, par catégorie et colonne (vide = fichier prêt).

        Les cartes n'énumèrent qu'une partie des cellules (ex. 8 manquants par colonne) :
        on recompte donc sur la copie de travail actuelle. Pour chaque (catégorie, colonne) :
        - carte « colonne entière » traitée (confirmée / rejetée / ignorée / corrigée) → réglé ;
        - sinon : max(cellules encore en défaut − cellules acceptées par un humain,
          cartes de cellule encore ouvertes).
        Une cellule corrigée ou une ligne supprimée disparaît d'elle-même du recomptage.
        """
        accepted_status = HUMAN_CLOSED | {"ignored"}
        groups: dict[tuple[str, str | None], dict[str, Any]] = {}
        for a in anomalies:
            if a.category in SUMMARY_CATEGORIES:
                continue
            st = states[a.id].status
            if st == "obsolete":
                continue
            g = groups.setdefault(
                (a.category, a.column_name),
                {"card": None, "open": 0, "accepted": 0, "handled": 0, "severity": a.severity},
            )
            if a.row_index is None:
                g["card"] = a
                continue
            if a.row_index in deleted:
                continue
            if st in OPEN:
                g["open"] += 1
            elif st in accepted_status:
                g["accepted"] += 1
            if st not in OPEN:
                g["handled"] += 1
            if a.severity == "error":
                g["severity"] = "error"

        keep = np.ones(len(df), dtype=bool)
        keep[[i for i in deleted if 0 <= i < len(df)]] = False
        view = df[keep]
        recount_cache: dict[str, dict[tuple[str, str | None], int]] = {}

        def detector_counts(kind: str) -> dict[tuple[str, str | None], int]:
            """Cellules en défaut par (catégorie, colonne), selon les cartes « colonne » re-détectées."""
            if kind not in recount_cache:
                found: list[DetectedAnomaly] = []
                if kind == "format":
                    fmt = next((_extra(a) for a in anomalies if a.category == "format_summary"), None)
                    dates = list(fmt.get("date_columns") or []) if fmt else None
                    found = self.formats.detect_all(
                        view, date_columns=dates, future_check=bool((fmt or {}).get("future_check"))
                    )
                elif kind == "rules":
                    dictionary = None
                    if analysis.dictionary_json:
                        try:
                            dictionary = SpssDictionary.model_validate_json(analysis.dictionary_json)
                        except ValueError:
                            dictionary = None
                    found = (
                        self.validation.validate(view, dictionary=dictionary)
                        + self.coherence.detect_all(view)
                        + self.yaml_rules.detect_all(view)
                        + self.profile_rules.detect_all(view, self.profile_rules.stored_profile(anomalies))
                    )
                counts: dict[tuple[str, str | None], int] = {}
                for det in found:
                    if det.row_index is None and det.column_name and det.category not in SUMMARY_CATEGORIES:
                        key = (det.category, det.column_name)
                        counts[key] = counts.get(key, 0) + int((det.extra or {}).get("invalid_count") or 0)
                recount_cache[kind] = counts
            return recount_cache[kind]

        def present(category: str, column: str | None, card: Anomaly) -> int:
            if category == "missing" and column in view.columns:
                return int(view[column].isna().sum())
            if category == "duplicate":
                return int(view.duplicated(keep="first").sum())
            if category == "duplicate_id" and column in view.columns:
                series = view[column]
                return int((series.duplicated(keep=False) & series.notna()).sum())
            if category in FORMAT_CATEGORIES:
                return detector_counts("format").get((category, column), 0)
            if category in {"incoherence", "invalid_domain", "rule_violation"}:
                return detector_counts("rules").get((category, column), 0)
            # Atypiques (à vérifier) : signalements initiaux moins ceux déjà traités.
            return max(0, int(_extra(card).get("invalid_count") or 0))

        out: list[dict[str, Any]] = []
        for (category, column), g in groups.items():
            card: Anomaly | None = g["card"]
            if card is None:
                count = g["open"]
            elif states[card.id].status not in OPEN:
                count = g["open"]  # colonne entière décidée : seules d'éventuelles cartes isolées restent
            else:
                total = present(category, column, card)
                if category in {"outlier_iqr", "outlier_iforest"}:
                    total -= g["handled"] + self.deleted_outliers(analysis, card, deleted)
                else:
                    total -= g["accepted"]
                # Doublons : on compte les lignes en trop (les deux lignes d'une paire ont une carte).
                count = max(total, 0) if category == "duplicate" else max(total, g["open"], 0)
            if count > 0:
                out.append(
                    {
                        "category": category,
                        "label": category_label(category),
                        "column": column,
                        "count": int(count),
                        "severity": g["severity"],
                    }
                )
        return sorted(out, key=lambda x: (x["severity"] != "error", x["label"], x["column"] or ""))

    def reset_all(self, analysis: Analysis, decided_by: str = "agent_humain") -> dict[str, int]:
        """« Annuler toutes les corrections » : désactive toutes les décisions et corrections.

        La copie de travail redevient identique au fichier importé ; le journal garde tout
        l'historique (entrées désactivées + une entrée « reset »). L'original n'est pas touché.
        """
        decisions = (
            self.db.query(Decision).filter(Decision.analysis_id == analysis.id, Decision.active.is_(True)).all()
        )
        corrections = (
            self.db.query(Correction)
            .filter(
                Correction.analysis_id == analysis.id,
                Correction.active.is_(True),
                Correction.kind.notin_(("undo", "reset")),
            )
            .all()
        )
        for d in decisions:
            d.active = False
        for c in corrections:
            c.active = False
        self.db.add(
            Correction(
                analysis_id=analysis.id,
                kind="reset",
                decision="reset",
                justification=(
                    f"Toutes les corrections annulées ({len(decisions)} décision(s), "
                    f"{len(corrections)} entrée(s) du journal) par {decided_by}."
                ),
                action_id=str(uuid.uuid4()),
            )
        )
        self.db.flush()
        self.forget_cache(analysis.id)
        return {"decisions": len(decisions), "corrections": len(corrections)}
