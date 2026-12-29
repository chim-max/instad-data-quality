"""Contrôles de format demandés par le mentor : balises HTML dans le texte, dates invalides.

Une anomalie par cellule (ligne + colonne) : elles suivent donc le même circuit de décision
que les autres (valider / rejeter / ignorer, correction en ligne, actions groupées).
Un résumé « format_summary » (sans ligne ni colonne) alimente la dimension « validité » du score.

Rien n'est modifié ici : on signale seulement, avec une valeur suggérée quand c'est possible.
"""

from __future__ import annotations

import html
import re
from datetime import datetime

import pandas as pd

from app.services.anomaly_service import DetectedAnomaly
from app.services.date_suggest_service import suggest_date
from app.services.suggestion_service import make_suggestion

# Balise ouvrante / fermante / auto-fermante (<b>, </p>, <br/>, <a href="...">) ou entité (&amp; &#39;).
HTML_TAG = re.compile(r"<\s*/?\s*[A-Za-z][A-Za-z0-9]*(?:\s[^<>]*)?/?\s*>")
HTML_ANY = r"<\s*/?\s*[A-Za-z][A-Za-z0-9]*(?:\s[^<>]*)?/?\s*>|&(?:[A-Za-z]+|#\d+|#x[0-9A-Fa-f]+);"
# Mots-clés d'une colonne de dates (même logique que la page de prétraitement Gradio).
DATE_KEYWORDS = ("date", "naissance", "dob")
ISO_LIKE = r"^\s*\d{4}-\d{1,2}-\d{1,2}"
MIN_YEAR = 1900
# Excel : une date future est « à vérifier », sauf dans une colonne d'échéance (date prévue par nature).
DUE_RE = re.compile(r"[ée]ch[ée]ance|\bdue\b|expir|pr[ée]vu|pr[ée]vision|planifi|deadline", re.IGNORECASE)
# Nombre maximal d'anomalies détaillées par colonne (performance UI et base).
MAX_DETAIL_PER_COLUMN = 200


def strip_html(value: str) -> str:
    """Texte sans balises ni entités HTML, espaces normalisés."""
    text = html.unescape(HTML_TAG.sub(" ", value))
    return re.sub(r"\s+", " ", text).strip()


def _is_text(series: pd.Series) -> bool:
    return pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)


class FormatService:
    def __init__(self, max_detail: int = MAX_DETAIL_PER_COLUMN):
        self.max_detail = max_detail

    # ------------------------------------------------------------------ colonnes
    @staticmethod
    def date_columns(df: pd.DataFrame) -> list[str]:
        """Colonnes de dates : type date, nom évocateur, ou ≥ 80 % de valeurs « AAAA-MM-JJ »."""
        found: list[str] = []
        for col in df.columns:
            series = df[col]
            if pd.api.types.is_datetime64_any_dtype(series):
                found.append(str(col))
                continue
            if not _is_text(series):
                continue  # une colonne numérique n'est pas lue comme une date (codes SPSS, montants…)
            if any(k in str(col).lower() for k in DATE_KEYWORDS):
                found.append(str(col))
                continue
            sample = series.dropna().astype(str).head(500)
            if len(sample) >= 5 and sample.str.match(ISO_LIKE).mean() >= 0.8:
                found.append(str(col))
        return found

    # ------------------------------------------------------------------ détection
    def detect_all(
        self, df: pd.DataFrame, date_columns: list[str] | None = None, future_check: bool = False
    ) -> list[DetectedAnomaly]:
        """`date_columns` : imposées lors d'une re-détection sur une seule ligne (sinon auto).

        `future_check` (classeurs Excel) : date future « à vérifier », non signalée dans une colonne d'échéance."""
        dates = self.date_columns(df) if date_columns is None else [c for c in date_columns if c in df.columns]
        html_found, html_checked, html_columns, html_total = self.detect_html(df, skip=set(dates))
        found_latest: list[tuple[pd.Timestamp, str]] = []
        date_found, date_checked, date_total = self.detect_dates(df, dates, future_check, found_latest)
        best = max(found_latest, key=lambda t: t[0]) if found_latest else None
        latest = (best[0].date().isoformat(), best[1]) if best else None
        invalid = html_total + date_total
        details = html_found + date_found
        summary = DetectedAnomaly(
            category="format_summary",
            severity="to_verify",
            explanation=(
                f"Contrôle de format : {html_total} cellule(s) avec balises HTML, "
                f"{date_total} date(s) invalide(s) ou aberrante(s) "
                f"sur {html_checked + date_checked} cellule(s) contrôlée(s)."
            ),
            proposed_action="verify",
            method="format_checks",
            extra={
                "checked_cells": html_checked + date_checked,
                "invalid_cells": invalid,
                "html_cells": html_total,
                "date_cells": date_total,
                "html_columns": html_columns,
                "date_columns": dates,
                **({"future_check": True} if future_check else {}),
                **({"latest_date": latest[0], "latest_column": latest[1]} if latest else {}),
            },
        )
        return [summary, *details]

    def detect_html(
        self, df: pd.DataFrame, skip: set[str]
    ) -> tuple[list[DetectedAnomaly], int, list[str], int]:
        """Renvoie (anomalies détaillées, cellules contrôlées, colonnes touchées, cellules en défaut)."""
        results: list[DetectedAnomaly] = []
        checked = 0
        total = 0
        columns: list[str] = []
        for col in df.columns:
            name = str(col)
            series = df[col]
            if name in skip or not _is_text(series):
                continue
            values = series.dropna().astype(str)
            checked += len(values)
            mask = values.str.contains(HTML_ANY, regex=True)
            hits = values[mask]
            if hits.empty:
                continue
            columns.append(name)
            total += len(hits)
            # Carte « colonne entière » : Valider = nettoyer les balises de toute la colonne.
            results.append(
                DetectedAnomaly(
                    category="html_tags",
                    severity="error",
                    column_name=name,
                    explanation=(
                        f"La colonne « {name} » contient du code HTML dans {len(hits)} cellule(s) "
                        f"({len(hits) / max(len(values), 1) * 100:.1f} % des textes). "
                        "Valider la colonne entière retire les balises de toutes ses cellules."
                    ),
                    proposed_action="correct",
                    method="html_regex",
                    extra={"invalid_count": len(hits), "examples": hits.head(5).tolist()},
                )
            )
            for idx, raw in hits.head(self.max_detail).items():
                cleaned = strip_html(raw)
                results.append(
                    DetectedAnomaly(
                        category="html_tags",
                        severity="error",
                        column_name=name,
                        row_index=int(idx),
                        current_value=raw,
                        explanation=(
                            f"Ligne {int(idx) + 1} · « {name} » contient du code HTML ({raw[:60]}). "
                            f"Valeur nettoyée proposée : « {cleaned} »."
                        ),
                        proposed_action="correct",
                        method="html_regex",
                        extra={"suggestion": make_suggestion(cleaned, "texte sans les balises HTML", "texte_nettoye")}
                        if cleaned
                        else {},
                    )
                )
        return results, checked, columns, total

    @staticmethod
    def _naive(parsed: pd.Series) -> pd.Series:
        """Dates avec fuseau (ex. « 2026-03-01T10:00:00Z ») → heure UTC sans fuseau.

        Sans cela, la comparaison avec « aujourd'hui » (sans fuseau) lève une TypeError et
        l'analyse entière échoue (journaux horodatés en ISO 8601 avec « Z » ou « +03:00 »).
        """
        if isinstance(parsed.dtype, pd.DatetimeTZDtype):
            return parsed.dt.tz_convert("UTC").dt.tz_localize(None)
        return parsed

    def _parse(self, raw: pd.Series, present: pd.Series) -> pd.Series:
        if pd.api.types.is_datetime64_any_dtype(raw):
            return self._naive(raw)
        text = raw.astype("string")
        # ISO d'abord (rapide sur 100 000 lignes), puis formats libres jour/mois sur le reste.
        parsed = self._naive(pd.to_datetime(text, errors="coerce", format="ISO8601"))
        retry = present & parsed.isna() & ~text.str.match(ISO_LIKE, na=False)
        if retry.any():
            parsed.loc[retry] = self._naive(pd.to_datetime(text[retry], errors="coerce", dayfirst=True, format="mixed"))
        return self._naive(parsed)

    def detect_dates(
        self,
        df: pd.DataFrame,
        columns: list[str],
        future_check: bool = False,
        latest: list | None = None,
    ) -> tuple[list[DetectedAnomaly], int, int]:
        """Renvoie (anomalies détaillées, cellules contrôlées, dates en défaut).

        `latest` reçoit (date la plus récente, colonne) de chaque colonne (actualité) ; dates futures et
        avant 1900 ignorées."""
        results: list[DetectedAnomaly] = []
        checked = 0
        total = 0
        today = pd.Timestamp(datetime.now().date())
        for name in columns:
            raw = df[name]
            present = raw.notna() & (raw.astype(str).str.strip() != "")
            checked += int(present.sum())
            parsed = self._parse(raw, present)
            unreadable = present & parsed.isna()
            too_old = present & parsed.notna() & (parsed.dt.year < MIN_YEAR)
            future = present & parsed.notna() & (parsed > today)
            usable = parsed[present & parsed.notna() & ~future & ~too_old]
            if latest is not None and len(usable):
                latest.append((usable.max(), name))
            if future_check and DUE_RE.search(str(name)):
                future = future & False  # échéance, expiration, date prévue : une date future est normale
            bad = unreadable | too_old | future
            count = int(bad.sum())
            if count == 0:
                continue
            total += count
            # Carte « colonne entière » : confirmer, rejeter ou ignorer toutes les dates signalées.
            only_future = future_check and int(unreadable.sum()) + int(too_old.sum()) == 0
            results.append(
                DetectedAnomaly(
                    category="invalid_date",
                    severity="to_verify" if only_future else "error",
                    column_name=name,
                    explanation=(
                        f"La colonne « {name} » contient {count} date(s) invalide(s) : "
                        f"{int(unreadable.sum())} illisible(s), {int(too_old.sum())} avant {MIN_YEAR}, "
                        f"{int(future.sum())} dans le futur."
                    ),
                    proposed_action="correct",
                    method="date_parse",
                    extra={
                        "invalid_count": count,
                        "unreadable": int(unreadable.sum()),
                        "too_old": int(too_old.sum()),
                        "future": int(future.sum()),
                    },
                )
            )
            for idx in raw.index[bad.to_numpy()][: self.max_detail]:
                value = str(raw[idx])
                suggestion = None
                if unreadable[idx]:
                    problem, why = "illisible", "ce n’est pas une date valide (jour, mois ou format impossible)"
                    # Date proposée seulement si une seule lecture est possible (toujours à vérifier).
                    suggestion = suggest_date(value, allow_future=bool(future_check and DUE_RE.search(name)))
                elif too_old[idx]:
                    problem, why = "trop ancienne", f"année antérieure à {MIN_YEAR}"
                else:
                    problem, why = "dans le futur", f"postérieure à aujourd’hui ({today.date().isoformat()})"
                    if future_check:
                        why += " — à vérifier"
                certain = not (future_check and problem == "dans le futur")
                results.append(
                    DetectedAnomaly(
                        category="invalid_date",
                        severity="error" if certain else "to_verify",
                        column_name=name,
                        row_index=int(idx),
                        current_value=value,
                        explanation=f"Ligne {int(idx) + 1} · « {name} » = {value} : date {problem} — {why}."
                        + (
                            f" Suggestion à vérifier : {suggestion.display} ({suggestion.note})."
                            if suggestion
                            else ""
                        ),
                        proposed_action="correct" if certain else "verify",
                        method="date_parse",
                        extra={"problem": problem}
                        | (
                            {"suggestion": make_suggestion(suggestion.iso, suggestion.note, "lecture_date")}
                            if suggestion
                            else {}
                        ),
                    )
                )
        return results, checked, total
