"""Application d'un profil de règles métier (voir app/rules/profiles.py et rules/profils/*.yaml).

- Règles inter-colonnes → catégorie « rule_violation » (section F « Règles métier ») :
  une carte « colonne entière » par règle enfreinte + quelques cartes de cellule.
- Contrôles de format → catégorie « invalid_domain » (section F « Hors domaine (codes) »).
- Une synthèse « profile_summary » mémorise le profil appliqué (nom, mode auto / choisi) :
  elle sert au rapport, au score et au recomptage sur la copie de travail corrigée.

Aucune correction automatique : tout est proposé « à vérifier » ou « à corriger » par un humain.
"""

from __future__ import annotations

import ipaddress
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

import pandas as pd

from app.core.upload_security import _FORMULA
from app.rules.profiles import ActiveProfile, RulesProfile, get_profile
from app.services.anomaly_service import DetectedAnomaly

SUMMARY_CATEGORY = "profile_summary"
RULE_CATEGORY = "rule_violation"
VALUE_CATEGORY = "invalid_domain"


@dataclass
class RuleResult:
    """Résultat d'une règle sur le fichier : lignes en défaut, ou raison pour laquelle elle est ignorée."""

    rule: dict[str, Any]
    kind: str  # « regle » (inter-colonnes) ou « valeur » (format)
    column: str | None  # colonne de la carte (celle qui est signalée)
    rows: list[int] = field(default_factory=list)
    checked: int = 0  # cellules contrôlées (formats)
    skipped: str | None = None
    columns: list[str] = field(default_factory=list)  # colonnes lues par la règle


def _blank(value: Any) -> bool:
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return isinstance(value, str) and value.strip() == ""


def _text(value: Any) -> str:
    """Forme lisible d'une valeur : 443.0 → « 443 »."""
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return str(int(value))
    return str(value).strip()


class ProfileRulesService:
    def __init__(self, max_detail_rows: int = 8, max_row_indices: int = 100):
        self.max_detail_rows = max_detail_rows
        self.max_row_indices = max_row_indices

    # ------------------------------------------------------------------ profil mémorisé
    @staticmethod
    def stored_profile(anomalies: Iterable[Any]) -> ActiveProfile | None:
        """Profil appliqué à l'analyse, lu dans sa synthèse « profile_summary » (None si aucun)."""
        for a in anomalies:
            if getattr(a, "category", None) != SUMMARY_CATEGORY:
                continue
            raw = getattr(a, "extra_json", None)
            extra = getattr(a, "extra", None) or (json.loads(raw) if raw else {})
            profile = get_profile(extra.get("profile"))
            if profile is None:
                return None
            mode = "choisi" if extra.get("mode") == "choisi" else "auto"
            return ActiveProfile(profile, mode, list(extra.get("matched_columns") or []))
        return None

    # ------------------------------------------------------------------ valeurs manquantes
    @staticmethod
    def missing_exempt(df: pd.DataFrame, active: ActiveProfile | None) -> dict[str, pd.Series]:
        """Cellules vides légitimes selon le profil : {colonne: masque (True = vide non signalé)}.

        Section « manquants » du YAML : `facultatives` (jamais signalées) et `requises_si`
        (signalées seulement quand la condition est remplie). Sans profil : rien d'exempté.
        """
        if active is None:
            return {}
        spec = active.profile.missing_rules
        lookup = {str(c).strip().lower(): c for c in df.columns}
        exempt: dict[str, pd.Series] = {}
        for name in spec.get("facultatives") or []:
            col = lookup.get(str(name).lower())
            if col is not None:
                exempt[str(col)] = pd.Series(True, index=df.index)
        for item in spec.get("requises_si") or []:
            if not isinstance(item, dict):
                continue
            col = lookup.get(str(item.get("colonne") or "").lower())
            si = item.get("si") or {}
            cond_col = lookup.get(str(si.get("colonne") or "").lower())
            if col is None or cond_col is None:
                continue  # colonne absente : contrôle habituel
            allowed = {str(v).strip().upper() for v in (si.get("dans") or [])}
            required = df[cond_col].map(lambda v: not _blank(v) and _text(v).upper() in allowed).astype(bool)
            exempt[str(col)] = ~required
        return exempt

    def completeness_profile(
        self, profile: Any, df: pd.DataFrame, active: ActiveProfile | None, extra_exempt: dict | None = None
    ) -> Any:
        """Copie du profil de données pour le score de complétude : les cellules vides légitimes
        du profil de règles n'y comptent plus comme manquantes (le profil affiché est inchangé).

        `extra_exempt` : autres cellules vides légitimes (Excel : formules sans résultat enregistré)."""
        from app.services.excel_audit_service import merge_exempt

        exempt = merge_exempt(self.missing_exempt(df, active), extra_exempt or {})
        if not exempt:
            return profile
        missing = dict(profile.missing_by_column)
        for col, mask in exempt.items():
            if col in missing:
                legit = int((df[col].isna() & mask.reindex(df.index, fill_value=False).astype(bool)).sum())
                missing[col] = max(0, missing[col] - legit)
        return profile.model_copy(update={"missing_by_column": missing})

    def score(
        self,
        scoring: Any,
        profile: Any,
        df: pd.DataFrame,
        active: ActiveProfile | None,
        detected: list,
        extra_exempt: dict | None = None,
    ) -> Any:
        """Score sur 100, complétude sans les cellules vides légitimes du profil (indiqué dans la note)."""
        adjusted = self.completeness_profile(profile, df, active, extra_exempt)
        result = scoring.compute(adjusted, detected)
        if extra_exempt:
            only_profile = self.completeness_profile(profile, df, active)
            uncached = sum(only_profile.missing_by_column.values()) - sum(adjusted.missing_by_column.values())
            if uncached > 0:
                result.notes["completeness"] += f" Formules sans résultat enregistré exclues : {uncached}."
        else:
            only_profile = adjusted
        excluded = sum(profile.missing_by_column.values()) - sum(only_profile.missing_by_column.values())
        if active is not None and excluded > 0:
            result.notes["completeness"] += (
                f" Cellules vides légitimes du profil « {active.profile.label} » exclues : {excluded}."
            )
        return result

    # ------------------------------------------------------------------ évaluation
    def evaluate(self, df: pd.DataFrame, profile: RulesProfile) -> list[RuleResult]:
        lookup = {str(c).strip().lower(): str(c) for c in df.columns}
        results = [self._cross_rule(df, rule, lookup) for rule in profile.rules]
        results += self._value_rules(df, profile.value_rules)
        return results

    def _cross_rule(self, df: pd.DataFrame, rule: dict[str, Any], lookup: dict[str, str]) -> RuleResult:
        kind = str(rule.get("type") or "")
        si = rule.get("si") or {}
        wanted = [rule.get("colonne"), rule.get("reference"), si.get("colonne"), rule.get("signaler")]
        names = [str(w) for w in wanted if w]
        missing = [n for n in names if n.lower() not in lookup]
        flag = lookup.get(str(rule.get("signaler") or rule.get("colonne") or "").lower())
        result = RuleResult(rule, "regle", flag, columns=[lookup.get(n.lower(), n) for n in names])
        if missing:
            result.skipped = "colonne(s) absente(s) : " + ", ".join(missing)
            return result

        col = df[lookup[str(rule["colonne"]).lower()]]
        cond = pd.Series(True, index=df.index)
        if si.get("colonne"):
            allowed = {str(v).strip().upper() for v in (si.get("dans") or [])}
            cond_series = df[lookup[str(si["colonne"]).lower()]]
            cond = cond_series.map(lambda v: not _blank(v) and _text(v).upper() in allowed).astype(bool)

        if kind == "date_avant":
            ref = df[lookup[str(rule["reference"]).lower()]]
            left, right = self._dates(col), self._dates(ref)
            bad = cond & left.notna() & right.notna() & (left < right)
        elif kind == "requis_si":
            bad = cond & col.map(_blank).astype(bool)
        elif kind == "vide_si":
            empty = {str(v) for v in (rule.get("vides") or [])}
            bad = cond & col.map(lambda v: not _blank(v) and _text(v) not in empty).astype(bool)
        elif kind == "nombre_si":
            num = pd.to_numeric(col, errors="coerce")
            bad = cond & num.notna()
            if rule.get("inferieur_a") is not None:
                bad &= num < float(rule["inferieur_a"])
            if rule.get("superieur_a") is not None:
                bad &= num > float(rule["superieur_a"])
        elif kind == "ip_hors_reseaux":
            networks = [ipaddress.ip_network(str(n)) for n in (rule.get("reseaux") or [])]
            bad = cond & col.map(lambda v: self._outside(v, networks)).astype(bool)
        else:
            result.skipped = f"type de règle inconnu : {kind}"
            return result
        result.rows = [int(i) for i in df.index[bad.fillna(False).astype(bool)]]
        return result

    def _value_rules(self, df: pd.DataFrame, rules: Iterable[dict[str, Any]]) -> list[RuleResult]:
        results: list[RuleResult] = []
        used: set[str] = set()  # une colonne = un seul contrôle de format (le premier qui correspond)
        for rule in rules:
            pattern = re.compile(str(rule.get("colonnes") or "$^"), re.IGNORECASE)
            check = self._value_check(rule)
            if check is None:
                continue
            for name in df.columns:
                col = str(name)
                if col in used or not pattern.search(col):
                    continue
                used.add(col)
                series = df[name]
                filled = ~series.map(_blank).astype(bool)
                valid = series.map(lambda v: _blank(v) or check(v)).astype(bool)
                result = RuleResult(rule, "valeur", col, columns=[col], checked=int(filled.sum()))
                result.rows = [int(i) for i in df.index[filled & ~valid]]
                results.append(result)
        return results

    @staticmethod
    def _value_check(rule: dict[str, Any]):
        kind = str(rule.get("type") or "")
        lo, hi = rule.get("min"), rule.get("max")

        def in_range(x: float) -> bool:
            return (lo is None or x >= float(lo)) and (hi is None or x <= float(hi))

        if kind == "ip":
            def ip(v: Any) -> bool:
                try:
                    ipaddress.ip_address(_text(v))
                    return True
                except ValueError:
                    return False
            return ip
        if kind in {"entier", "nombre"}:
            def number(v: Any) -> bool:
                try:
                    x = float(_text(v).replace(",", "."))
                except ValueError:
                    return False
                if not math.isfinite(x) or (kind == "entier" and not x.is_integer()):
                    return False
                return in_range(x)
            return number
        if kind == "motif":
            regex = re.compile(str(rule.get("motif") or ""))
            return lambda v: regex.fullmatch(_text(v)) is not None
        if kind == "liste":
            allowed = {str(x) for x in (rule.get("valeurs") or [])}
            if rule.get("exact"):  # espaces en début / fin refusés ("LOW " ≠ "LOW")
                return lambda v: (v if isinstance(v, str) else _text(v)) in allowed
            return lambda v: _text(v) in allowed
        if kind == "formule":
            # Même motif que la neutralisation à l'export : =, +, -, @, tabulation… en tête
            # (un nombre négatif seul n'est pas une formule, ni un « - » seul, valeur bouche-trou).
            return lambda v: not isinstance(v, str) or len(v.strip()) < 2 or _FORMULA.match(v) is None
        return None

    @staticmethod
    def _dates(series: pd.Series) -> pd.Series:
        text = series.map(lambda v: None if _blank(v) else _text(v))
        return pd.to_datetime(text, errors="coerce", utc=True, format="mixed")

    @staticmethod
    def _outside(value: Any, networks: list[Any]) -> bool:
        if _blank(value):
            return False
        try:
            ip = ipaddress.ip_address(_text(value))
        except ValueError:
            return False  # adresse invalide : signalée par le contrôle de format
        same = [n for n in networks if n.version == ip.version]
        return bool(same) and not any(ip in n for n in same)

    # ------------------------------------------------------------------ anomalies
    def detect_all(self, df: pd.DataFrame, active: ActiveProfile | None) -> list[DetectedAnomaly]:
        if active is None:
            return []
        profile = active.profile
        method_base = f"profil_{profile.id}"
        results: list[DetectedAnomaly] = []
        per_rule: list[dict[str, Any]] = []
        broken = checked = invalid = 0

        for res in self.evaluate(df, profile):
            rule = res.rule
            label = str(rule.get("libelle") or rule.get("id"))
            per_rule.append(
                {
                    "id": rule.get("id"),
                    "label": label,
                    "kind": res.kind,
                    "column": res.column,
                    "count": len(res.rows),
                    "skipped": res.skipped,
                }
            )
            if res.kind == "valeur":
                # Bornes du domaine (affichage seulement : « la plupart sont entre A et B »).
                for key in ("min", "max"):
                    if isinstance(rule.get(key), (int, float)):
                        per_rule[-1][key] = rule[key]
                checked += res.checked
                invalid += len(res.rows)
            if res.skipped or not res.rows or res.column is None:
                continue
            if res.kind == "regle":
                broken += 1
            results.extend(self._cards(df, profile, res, label, method_base))

        mode_text = (
            f"activé automatiquement ({len(active.matched)}/{len(profile.activation_columns)} colonnes reconnues)"
            if active.mode == "auto"
            else "choisi à l'import"
        )
        n_rules = sum(1 for r in per_rule if r["kind"] == "regle" and not r["skipped"])
        results.append(
            DetectedAnomaly(
                category=SUMMARY_CATEGORY,
                severity="to_verify",
                explanation=(
                    f"Profil de règles « {profile.label} » {mode_text} : "
                    f"{broken} règle(s) métier enfreinte(s) sur {n_rules} appliquée(s) ; "
                    f"{invalid} cellule(s) de format invalide sur {checked} contrôlée(s)."
                ),
                proposed_action="verify",
                method=f"{method_base}_synthese",
                extra={
                    "profile": profile.id,
                    "profile_label": profile.label,
                    "mode": active.mode,
                    "matched_columns": active.matched,
                    # Colonnes du profil réellement trouvées / attendues (statut honnête des dimensions).
                    "profile_columns": len(profile.activation_columns),
                    "min_columns": profile.min_columns,
                    "rules_applied": n_rules,
                    "rules_broken": broken,
                    "checked_cells": checked,
                    "invalid_cells": invalid,
                    "findings": sum(int(r["count"]) for r in per_rule),
                    "rules": per_rule,
                },
            )
        )
        return results

    def _cards(
        self, df: pd.DataFrame, profile: RulesProfile, res: RuleResult, label: str, method_base: str
    ) -> list[DetectedAnomaly]:
        rule = res.rule
        column = str(res.column)
        rows = res.rows
        if res.kind == "regle":
            category = RULE_CATEGORY
            severity = rule.get("severite", "error")
            action = "verify"
            message = str(rule.get("message") or label)
            method = f"{method_base}_regle"
        else:
            category = VALUE_CATEGORY
            severity = "error"
            action = "correct"
            message = f"Format attendu : {label}."
            method = f"{method_base}_format"
        if severity not in {"error", "to_verify"}:
            severity = "error"
        examples = [_text(df.at[i, column]) for i in rows[:5]]
        extra = {
            "profile": profile.id,
            "profile_label": profile.label,
            "rule_id": rule.get("id"),
            "rule_label": label,
            "rule_message": message,
            "rule_columns": res.columns,
            "invalid_count": len(rows),
            "row_indices": rows[: self.max_row_indices],
            "examples": examples,
        }
        if res.kind == "valeur":
            extra["checked_cells"] = res.checked
        cards = [
            DetectedAnomaly(
                category=category,
                severity=severity,  # type: ignore[arg-type]
                column_name=column,
                explanation=(
                    f"Profil « {profile.label} » — {label} : {len(rows)} ligne(s) concernée(s)"
                    + (f" (ex. {', '.join(examples)})" if res.kind == "valeur" and examples else "")
                    + f". {message}"
                ),
                proposed_action=action,  # type: ignore[arg-type]
                method=method,
                extra=extra,
            )
        ]
        for idx in rows[: self.max_detail_rows]:
            context = ", ".join(
                f"{c} = {'(vide)' if _blank(df.at[idx, c]) else _text(df.at[idx, c])}" for c in res.columns
            )
            cards.append(
                DetectedAnomaly(
                    category=category,
                    severity=severity,  # type: ignore[arg-type]
                    column_name=column,
                    row_index=int(idx),
                    current_value=None if _blank(df.at[idx, column]) else _text(df.at[idx, column]),
                    explanation=f"Ligne {int(idx) + 1} — {label} ({context}).",
                    proposed_action=action,  # type: ignore[arg-type]
                    method=method,
                    extra={
                        "profile": profile.id,
                        "profile_label": profile.label,
                        "rule_id": rule.get("id"),
                        "rule_label": label,
                        "rule_message": message,
                    },
                )
            )
        return cards
