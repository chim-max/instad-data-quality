"""
INSTAD Data Quality AI - Prétraitement + analyse dans un seul écran (Gradio).
Monté dans le backend FastAPI sur /preprocessing (voir app/main.py).
"""
import html
import io
import os
import re
import tempfile
import time
from datetime import datetime
from pathlib import Path

import gradio as gr
import httpx
import numpy as np
import pandas as pd

from app.core.config import get_settings
from app.core.upload_security import UploadRejected, neutralize_formulas, validate_upload

BLANK = r"^\s*$"
BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")
SEVERITY_FR = {"error": "Erreur", "to_verify": "À vérifier"}
ACTION_FR = {"correct": "Corriger", "verify": "Vérifier", "ignore": "Ignorer"}
SCORE_LABELS = {
    "completeness": "Complétude",
    "uniqueness": "Unicité",
    "validity": "Validité",
    "coherence": "Cohérence",
    "outliers": "Atypiques",
    "total": "Score total",
}


def _size(df: pd.DataFrame) -> str:
    return f"{df.shape[0]} lignes x {df.shape[1]} colonnes"


def _need_df(df):
    if df is None:
        raise gr.Error("Chargez d'abord un fichier.")


# 1. Charger le fichier + afficher la taille
def load_file(path):
    if path is None:
        raise gr.Error("Aucun fichier sélectionné.")
    settings = get_settings()
    ext = os.path.splitext(path)[1].lower()
    if ext not in (".csv", ".xlsx", ".xls"):
        raise gr.Error("Format non supporté (CSV ou Excel uniquement).")
    if os.path.getsize(path) > settings.max_upload_bytes:
        raise gr.Error(f"Fichier trop volumineux (maximum {settings.max_upload_mb} Mo).")
    data = Path(path).read_bytes()
    # Même contrôle que l'API, AVANT que pandas n'ouvre le fichier : octets d'en-tête,
    # macros / bombe zip / zip slip pour .xlsx, exécutable déguisé en .csv…
    try:
        validated = validate_upload(os.path.basename(path), data, max_bytes=settings.max_upload_bytes)
    except UploadRejected as exc:
        raise gr.Error(exc.message) from None
    try:
        if ext in (".xlsx", ".xls"):
            df = pd.read_excel(io.BytesIO(data))
        else:
            try:
                df = pd.read_csv(io.BytesIO(data), sep=None, engine="python", encoding="utf-8")
            except UnicodeDecodeError:
                df = pd.read_csv(io.BytesIO(data), sep=None, engine="python", encoding="latin-1")
    except Exception:  # noqa: BLE001 — message générique, sans détail technique
        raise gr.Error("Fichier illisible : contenu corrompu ou format non reconnu.") from None
    if df.shape[1] > settings.max_columns:
        raise gr.Error(f"Trop de colonnes : {settings.max_columns} au maximum.")
    if df.shape[0] > settings.max_rows:
        raise gr.Error(f"Trop de lignes : {settings.max_rows} au maximum.")
    return df, validated.display_name, f"Fichier chargé : {_size(df)}", df.head(20)


def show_size(df):
    _need_df(df)
    return f"Taille actuelle : {_size(df)}", df.head(20)


# 2. Afficher les doublons
def show_duplicates(df):
    _need_df(df)
    dup = df[df.duplicated(keep=False)]
    n_extra = int(df.duplicated().sum())
    return f"{n_extra} ligne(s) en double ({len(dup)} lignes concernées).", dup


# 3. Supprimer les doublons + comparer la taille avant / après
def remove_duplicates(df):
    _need_df(df)
    before = df.shape[0]
    new = df.drop_duplicates().reset_index(drop=True)
    msg = (
        f"Avant : {before} lignes | Après : {new.shape[0]} lignes | "
        f"Supprimées : {before - new.shape[0]}"
    )
    return new, msg, new.head(20)


# 4. Afficher les valeurs manquantes / vides
def show_missing(df):
    _need_df(df)
    clean = df.replace(BLANK, np.nan, regex=True)
    miss = clean.isna().sum()
    table = pd.DataFrame(
        {
            "Colonne": miss.index,
            "Manquantes / vides": miss.values,
            "%": (miss.values / max(len(df), 1) * 100).round(2),
        }
    )
    rows = int(clean.isna().any(axis=1).sum())
    return f"{rows} ligne(s) contiennent au moins une valeur manquante.", table


# 5. Supprimer les lignes avec valeurs manquantes ou vides
def remove_missing(df):
    _need_df(df)
    before = df.shape[0]
    new = df.replace(BLANK, np.nan, regex=True).dropna().reset_index(drop=True)
    msg = (
        f"Avant : {before} lignes | Après : {new.shape[0]} lignes | "
        f"Supprimées : {before - new.shape[0]}"
    )
    return new, msg, new.head(20)


# 6. Nettoyer les balises HTML
def clean_html(df):
    _need_df(df)
    new = df.copy()
    changed = 0
    for col in new.select_dtypes(include="object").columns:
        original = new[col]
        cleaned = original.map(
            lambda v: html.unescape(re.sub(r"<[^>]*>", "", v)).strip()
            if isinstance(v, str)
            else v
        )
        changed += int((original.astype(str) != cleaned.astype(str)).sum())
        new[col] = cleaned
    return new, f"{changed} cellule(s) nettoyée(s).", new.head(20)


# 7. Détecter les dates aberrantes
def detect_bad_dates(df):
    _need_df(df)
    this_year = datetime.now().year
    keys = ("date", "naissance", "jour", "time")
    cols = [c for c in df.columns if any(k in str(c).lower() for k in keys)]
    if not cols:
        return "Aucune colonne de date trouvée (nom contenant 'date', 'naissance'...).", pd.DataFrame()
    problems = []
    for col in cols:
        raw = df[col]
        parsed = pd.to_datetime(raw, errors="coerce", dayfirst=True, format="mixed")
        for idx in df.index:
            if pd.isna(raw[idx]) or str(raw[idx]).strip() == "":
                continue
            if pd.isna(parsed[idx]):
                problems.append((idx, col, raw[idx], "Date illisible"))
            elif parsed[idx].year < 1900 or parsed[idx].year > this_year:
                problems.append((idx, col, raw[idx], f"Année hors limites (1900-{this_year})"))
    out = pd.DataFrame(problems, columns=["Ligne", "Colonne", "Valeur", "Problème"])
    return f"{len(out)} date(s) aberrante(s) dans {cols}.", out


# Dossier temporaire unique pour les téléchargements, purgé des fichiers trop anciens.
_DOWNLOAD_DIR = Path(tempfile.gettempdir()) / "instad_dq_downloads"


def _purge_old_downloads() -> None:
    limit = time.time() - get_settings().temp_ttl_minutes * 60
    if not _DOWNLOAD_DIR.is_dir():
        return
    for folder in _DOWNLOAD_DIR.iterdir():
        try:
            if folder.stat().st_mtime < limit:
                for f in folder.iterdir():
                    f.unlink(missing_ok=True)
                folder.rmdir()
        except OSError:
            pass  # fichier encore ouvert : il sera supprimé au prochain passage


# 8. Télécharger le fichier nettoyé
def download_clean(df, name):
    _need_df(df)
    _purge_old_downloads()
    base = os.path.splitext(os.path.basename(name or "data"))[0] or "data"
    _DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = os.path.join(tempfile.mkdtemp(dir=_DOWNLOAD_DIR), f"{base}_nettoye.csv")
    # Formules (=, +, -, @) neutralisées : le fichier s'ouvre sans danger dans un tableur.
    neutralize_formulas(df).to_csv(path, index=False, encoding="utf-8-sig")
    return path


# 9. Lancer l'analyse de qualité (moteur FastAPI) sans télécharger / re-téléverser
def run_analysis(df, name, id_column):
    _need_df(df)
    base = os.path.splitext(name or "data")[0]
    filename = f"{base}_nettoye.csv"
    csv_bytes = df.to_csv(index=False).encode("utf-8")
    url = f"{BACKEND_URL}{get_settings().api_prefix}/analyses"
    try:
        resp = httpx.post(
            url,
            files={"file": (filename, csv_bytes, "text/csv")},
            data={"id_column": (id_column or "").strip()},
            timeout=180,
        )
    except httpx.HTTPError as exc:
        raise gr.Error("Moteur d'analyse injoignable. Vérifiez que le backend est démarré.") from exc
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail")
        except ValueError:
            detail = None
        message = detail.get("message") if isinstance(detail, dict) else detail
        raise gr.Error(f"Analyse refusée (code {resp.status_code}) : {str(message or '')[:300]}")

    analysis = resp.json()["analysis"]
    score = analysis.get("score") or {}

    score_rows = [
        {"Critère": label, "Score": round(float(score[key]), 1)}
        for key, label in SCORE_LABELS.items()
        if score.get(key) is not None
    ]
    score_df = pd.DataFrame(score_rows, columns=["Critère", "Score"])

    anomaly_rows = []
    for an in analysis.get("anomalies") or []:
        row_index = an.get("row_index")
        anomaly_rows.append(
            {
                "Gravité": SEVERITY_FR.get(an.get("severity"), an.get("severity")),
                "Catégorie": an.get("category"),
                "Colonne": an.get("column_name") or "",
                "Ligne": (row_index + 1) if row_index is not None else "",
                "Valeur": an.get("current_value") or "",
                "Explication": an.get("explanation"),
                "Action proposée": ACTION_FR.get(an.get("proposed_action"), an.get("proposed_action")),
            }
        )
    anomaly_df = pd.DataFrame(
        anomaly_rows,
        columns=["Gravité", "Catégorie", "Colonne", "Ligne", "Valeur", "Explication", "Action proposée"],
    )

    total = analysis.get("quality_score")
    if total is None:
        total = score.get("total")
    total_txt = f"{float(total):.1f} / 100" if total is not None else "non calculé"
    summary = (
        "### Résultat de l'analyse de qualité\n\n"
        f"**Score de qualité : {total_txt}** · "
        f"{analysis.get('row_count', '?')} lignes × {analysis.get('column_count', '?')} colonnes\n\n"
        f"Anomalies : **{analysis.get('anomaly_count', 0)}** "
        f"({analysis.get('error_count', 0)} erreur(s), "
        f"{analysis.get('to_verify_count', 0)} à vérifier)\n\n"
        f"Analyse enregistrée sous l'identifiant `{analysis.get('id', '?')}`. "
        f"Pour décider anomalie par anomalie et télécharger le rapport : "
        f"[ouvrir le tableau de bord]({FRONTEND_URL})."
    )
    return summary, score_df, anomaly_df


# delete_cache : Gradio supprime toutes les heures ses fichiers téléversés de plus d'une heure.
with gr.Blocks(title="INSTAD Data Quality AI - Prétraitement et analyse", delete_cache=(3600, 3600)) as demo:
    gr.Markdown(
        "# INSTAD Data Quality AI\n"
        "### Étape 1 : prétraitement des données · Étape 2 : analyse de qualité"
    )
    df_state = gr.State(None)
    name_state = gr.State("data")

    file_in = gr.File(label="Déposez le fichier ici (CSV / Excel)", type="filepath")
    msg = gr.Textbox(label="Résultat", interactive=False)
    table = gr.Dataframe(label="Aperçu", interactive=False)

    b_load = gr.Button("Charger le fichier", variant="primary")
    b_dup_rm = gr.Button("Supprimer les doublons")
    b_dup = gr.Button("Afficher les doublons")
    b_size = gr.Button("Afficher la taille")
    b_miss = gr.Button("Afficher les valeurs manquantes / vides")
    b_miss_rm = gr.Button("Supprimer les lignes avec valeurs manquantes ou vides")
    b_html = gr.Button("Nettoyer les balises HTML")
    b_date = gr.Button("Détecter les dates aberrantes")
    b_down = gr.Button("Préparer le fichier nettoyé")
    file_out = gr.File(label="Télécharger le fichier nettoyé")

    gr.Markdown("---\n## Analyse de qualité (sans télécharger ni re-téléverser)")
    id_col = gr.Textbox(
        label="Colonne identifiant (facultatif, pour détecter les identifiants en double)",
        value="identifiant",
    )
    b_run = gr.Button("Lancer l'analyse de qualité", variant="primary")
    analysis_md = gr.Markdown()
    score_table = gr.Dataframe(label="Score de qualité", interactive=False)
    anomaly_table = gr.Dataframe(label="Anomalies détectées", interactive=False, wrap=True)

    b_load.click(load_file, file_in, [df_state, name_state, msg, table])
    b_size.click(show_size, df_state, [msg, table])
    b_dup.click(show_duplicates, df_state, [msg, table])
    b_dup_rm.click(remove_duplicates, df_state, [df_state, msg, table])
    b_miss.click(show_missing, df_state, [msg, table])
    b_miss_rm.click(remove_missing, df_state, [df_state, msg, table])
    b_html.click(clean_html, df_state, [df_state, msg, table])
    b_date.click(detect_bad_dates, df_state, [msg, table])
    b_down.click(download_clean, [df_state, name_state], file_out)
    b_run.click(run_analysis, [df_state, name_state, id_col], [analysis_md, score_table, anomaly_table])

if __name__ == "__main__":
    demo.launch()
