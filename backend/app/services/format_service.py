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

# Balise ouvrante / fermante / auto-fermante (<b>, </p>, <br/>, <a href="...">) ou entité (&amp; &#39;).
HTML_TAG = re.compile(r"<\s*/?\s*[A-Za-z][A-Za-z0-9]*(?:\s[^<>]*)?/?\s*>")
HTML_ANY = r"<\s*/?\s*[A-Za-z][A-Za-z0-9]*(?:\s[^<>]*)?/?\s*>|&(?:[A-Za-z]+|#\d+|#x[0-9A-Fa-f]+);"
# Mots-clés d'une colonne de dates (même logique que la page de prétraitement Gradio).
DATE_KEYWORDS = ("date", "naissance", "dob")
ISO_LIKE = r"^\s*\d{4}-\d{1,2}-\d{1,2}"
MIN_YEAR = 1900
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
    def detect_all(self, df: pd.DataFrame, date_columns: list[str] | None = None) -> list[DetectedAnomaly]:
        """`date_columns` : imposées lors d'une re-détection sur une seule ligne (sinon auto)."""
        dates = self.date_columns(df) if date_columns is None else [c for c in date_columns if c in df.columns]
        html_found, html_checked, html_columns, html_total = self.detect_html(df, skip=set(dates))
        date_found, date_checked, date_total = self.detect_dates(df, dates)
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
                        extra={"suggested": cleaned},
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

    def detect_dates(self, df: pd.DataFrame, columns: list[str]) -> tuple[list[DetectedAnomaly], int, int]:
        """Renvoie (anomalies détaillées, cellules contrôlées, dates en défaut)."""
        results: list[DetectedAnomaly] = []
        checked = 0
        total = 0
        today = pd.Timestamp(datetime.now().date())
        for name in columns:
            raw = df[name]
            present = raw.notna() & (raw.astype(str).str.strip() != "")
            checked += int(present.sum())
            if pd.api.types.is_datetime64_any_dtype(raw):
                parsed = raw
            else:
                text = raw.astype("string")
                # ISO d'abord (rapide sur 100 000 lignes), puis formats libres jour/mois sur le reste.
                parsed = self._naive(pd.to_datetime(text, errors="coerce", format="ISO8601"))
                retry = present & parsed.isna() & ~text.str.match(ISO_LIKE, na=False)
                if retry.any():
                    parsed.loc[retry] = self._naive(
                        pd.to_datetime(text[retry], errors="coerce", dayfirst=True, format="mixed")
                    )
            parsed = self._naive(parsed)
            unreadable = present & parsed.isna()
            too_old = present & parsed.notna() & (parsed.dt.year < MIN_YEAR)
            future = present & parsed.notna() & (parsed > today)
            bad = unreadable | too_old | future
            count = int(bad.sum())
            if count == 0:
                continue
            total += count
            # Carte « colonne entière » : confirmer, rejeter ou ignorer toutes les dates signalées.
            results.append(
                DetectedAnomaly(
                    category="invalid_date",
                    severity="error",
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
                if unreadable[idx]:
                    problem, why = "illisible", "ce n’est pas une date valide (jour, mois ou format impossible)"
                elif too_old[idx]:
                    problem, why = "trop ancienne", f"année antérieure à {MIN_YEAR}"
                else:
                    problem, why = "dans le futur", f"postérieure à aujourd’hui ({today.date().isoformat()})"
                results.append(
                    DetectedAnomaly(
                        category="invalid_date",
                        severity="error",
                        column_name=name,
                        row_index=int(idx),
                        current_value=value,
                        explanation=f"Ligne {int(idx) + 1} · « {name} » = {value} : date {problem} — {why}.",
                        proposed_action="correct",
                        method="date_parse",
                        extra={"problem": problem},
                    )
                )
        return results, checked, total
