"""Phase 2 outlier detection v2 — IQR adaptatif + Isolation Forest robuste.

Améliorations par rapport à la v1 :
- IQR : choix automatique de l'échelle (log si distribution très asymétrique),
  deux niveaux (atypique / très atypique), distance en « IQR », z robuste (MAD),
  pistes de cause (code non-réponse 99/999, négatif, erreur de virgule ×10…),
  les lignes détaillées sont les PLUS extrêmes (et non les 12 premières).
- Isolation Forest : plusieurs graines (stabilité), seuil adaptatif au lieu d'un
  « 5 % toujours signalés », transformation log des variables asymétriques,
  contribution réelle de chaque variable (on remplace la valeur par la médiane et
  on mesure combien le score s'améliore), z robuste (médiane/MAD).
- Consensus : une ligne signalée par IQR ET Isolation Forest passe en priorité haute.
- Résumé enrichi : profil par variable, lignes confirmées par les deux méthodes.

Compatible avec l'ancienne API : mêmes noms de classe/méthodes, mêmes catégories
(`outlier_iqr`, `outlier_iforest`, `outlier_summary`), mêmes champs `DetectedAnomaly`.
Toutes les informations nouvelles sont dans `extra`.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from app.services.anomaly_service import DetectedAnomaly


ID_LIKE = re.compile(
    r"(^id$|identifiant|numseq|numero|code_|\buid\b|uuid|gps_|lat|lon|telephone|tel_|nom_|prenom)",
    re.IGNORECASE,
)

# Valeurs souvent utilisées comme codes « non-réponse » dans les enquêtes.
SENTINELS = {99, 999, 9999, 99999, 88, 888, 8888, -1, -9, -99, -999, -9999}
# Facteurs typiques d'erreur de virgule / d'unité.
SCALE_FACTORS = (1000, 100, 10, 0.1, 0.01, 0.001)
MAD_TO_SIGMA = 1.4826


class OutlierService:
    def __init__(
        self,
        max_detail_rows: int = 12,
        max_columns_iqr: int = 8,
        max_if_rows: int = 10_000,
        max_if_features: int = 8,
        n_estimators: int = 100,
        seeds: tuple[int, ...] = (42, 7, 123),
        score_mad_k: float = 4.0,
        max_flag_ratio: float = 0.10,
    ):
        self.max_detail_rows = max_detail_rows
        self.max_columns_iqr = max_columns_iqr
        self.max_if_rows = max_if_rows
        self.max_if_features = max_if_features
        self.n_estimators = n_estimators
        self.seeds = seeds
        self.score_mad_k = score_mad_k
        self.max_flag_ratio = max_flag_ratio

    # ------------------------------------------------------------------ #
    # Point d'entrée
    # ------------------------------------------------------------------ #
    def detect_all(
        self,
        df: pd.DataFrame,
        columns: list[str] | None = None,
        exclude: set[str] | None = None,
    ) -> list[DetectedAnomaly]:
        results: list[DetectedAnomaly] = []
        excluded = exclude or set()
        numeric_cols = columns or self._numeric_columns(df)
        numeric_cols = [c for c in numeric_cols if c not in excluded]
        continuous_cols = self._continuous_columns(df, numeric_cols)

        if not numeric_cols:
            results.append(
                DetectedAnomaly(
                    category="outlier_summary",
                    severity="to_verify",
                    explanation=(
                        "Contrôle atypiques non applicable : aucune variable numérique "
                        "exploitable (hors identifiants). IQR / Isolation Forest non lancés."
                    ),
                    proposed_action="verify",
                    method="outlier_summary",
                    extra={"outliers_active": False, "reason": "no_numeric"},
                )
            )
            return results

        iqr_cols = continuous_cols[: self.max_columns_iqr] or numeric_cols[: self.max_columns_iqr]
        iqr_rows: dict[int, list[str]] = {}
        iqr_results = self.detect_iqr(df, iqr_cols, collector=iqr_rows)
        if_results = self.detect_isolation_forest(
            df, continuous_cols or numeric_cols, iqr_rows=iqr_rows
        )
        results.extend(iqr_results)
        results.extend(if_results)

        iqr_n = sum(1 for a in iqr_results if a.row_index is None)
        if_flag = next((a for a in if_results if a.row_index is None), None)
        if_n = int(if_flag.extra.get("invalid_count", 0)) if if_flag else 0
        if_rows = set(if_flag.extra.get("all_row_indices", [])) if if_flag else set()
        both = sorted(r for r in if_rows if r in iqr_rows)
        profiles = [a.extra["profile"] for a in iqr_results if a.row_index is None]

        results.append(
            DetectedAnomaly(
                category="outlier_summary",
                severity="to_verify",
                explanation=(
                    "Contrôle atypiques exécuté. "
                    f"IQR : {iqr_n} variable(s) signalée(s) sur {len(iqr_cols)} testée(s) · "
                    f"Isolation Forest : "
                    f"{str(if_n) + ' ligne(s) atypique(s)' if if_n else 'aucune ligne atypique'} · "
                    f"{len(both)} ligne(s) confirmée(s) par les DEUX méthodes (priorité haute). "
                    "Sévérité « À vérifier » (pas une erreur certaine) — "
                    "à confirmer par un agent humain."
                ),
                proposed_action="verify",
                method="outlier_summary",
                extra={
                    "outliers_active": True,
                    "iqr_variable_count": iqr_n,
                    "iqr_columns_tested": iqr_cols,
                    "iforest_triggered": bool(if_n),
                    "iforest_row_count": if_n,
                    "rows_flagged_iqr": len(iqr_rows),
                    "rows_flagged_both": len(both),
                    "rows_flagged_both_indices": both[:50],
                    "features_considered": (continuous_cols or numeric_cols)[:12],
                    "columns_profile": profiles,
                },
            )
        )
        return results

    # ------------------------------------------------------------------ #
    # IQR adaptatif
    # ------------------------------------------------------------------ #
    def detect_iqr(
        self,
        df: pd.DataFrame,
        columns: list[str],
        collector: dict[int, list[str]] | None = None,
    ) -> list[DetectedAnomaly]:
        results: list[DetectedAnomaly] = []
        df = df.reset_index(drop=True)  # numéros de ligne positionnels, quel que soit l'index
        for col in columns:
            series = pd.to_numeric(df[col], errors="coerce")
            clean = series.dropna()
            n = len(clean)
            if n < 8:
                continue

            # Échelle : log si fortement asymétrique et strictement positive.
            skew = float(clean.skew()) if n > 2 else 0.0
            # asymétrie « de fond » : on écrête 1 %/99 % pour qu'une seule valeur
            # aberrante ne déclenche pas à elle seule l'échelle logarithmique.
            core = clean.clip(clean.quantile(0.01), clean.quantile(0.99))
            core_skew = float(core.skew()) if n > 2 else 0.0
            use_log = False
            if core_skew > 0.8 and clean.min() > 0:
                core_log_skew = float(np.log(core).skew())
                use_log = abs(core_log_skew) < 0.5 * abs(core_skew)
            work = np.log(series.where(series > 0)) if use_log else series
            work_clean = work.dropna()
            if len(work_clean) > 20_000:
                work_clean = work_clean.sample(n=20_000, random_state=42)

            q1 = float(work_clean.quantile(0.25))
            q3 = float(work_clean.quantile(0.75))
            iqr = q3 - q1
            if iqr == 0:
                continue
            low, high = q1 - 1.5 * iqr, q3 + 1.5 * iqr

            below = work.notna() & (work < low)
            above = work.notna() & (work > high)
            mask = below | above
            if not mask.any():
                continue

            # distance au seuil, en unités d'IQR (échelle de travail)
            dist = pd.Series(0.0, index=series.index)
            dist[above] = (work[above] - high) / iqr
            dist[below] = (low - work[below]) / iqr
            extreme = mask & (dist > 1.5)  # au-delà de Q ± 3·IQR

            med = float(clean.median())
            mad = float((clean - med).abs().median())
            neg_unexpected = bool(med > 0 and (clean < 0).mean() < 0.02)

            order = dist[mask].sort_values(ascending=False).index.tolist()
            n_out = len(order)
            n_low, n_high = int(below.sum()), int(above.sum())
            n_ext = int(extreme.sum())

            fence_low = float(np.exp(low)) if use_log else low
            fence_high = float(np.exp(high)) if use_log else high
            scale_txt = " (échelle logarithmique, distribution très asymétrique)" if use_log else ""

            hint_counts: dict[str, int] = {}
            row_hints: dict[int, list[str]] = {}
            for idx in order:
                h = self._hints(float(series.loc[idx]), med, neg_unexpected)
                row_hints[int(idx)] = h
                for t in h:
                    hint_counts[t] = hint_counts.get(t, 0) + 1
                if collector is not None:
                    collector.setdefault(int(idx), []).append(str(col))

            top_values = [
                {"row": int(i), "value": float(series.loc[i]), "iqr_distance": round(float(dist.loc[i]), 2)}
                for i in order[:5]
            ]
            profile = {
                "column": str(col),
                "n": int(n),
                "min": float(clean.min()),
                "q1": float(clean.quantile(0.25)),
                "median": med,
                "mean": float(clean.mean()),
                "q3": float(clean.quantile(0.75)),
                "max": float(clean.max()),
                "std": float(clean.std()) if n > 1 else 0.0,
                "skew": round(skew, 2),
                "outlier_count": n_out,
                "outlier_pct": round(100 * n_out / n, 2),
                "extreme_count": n_ext,
            }

            hint_txt = ""
            if hint_counts:
                hint_txt = " Pistes : " + " ; ".join(f"{t} ({c})" for t, c in hint_counts.items()) + "."
            results.append(
                DetectedAnomaly(
                    category="outlier_iqr",
                    severity="to_verify",
                    column_name=str(col),
                    explanation=(
                        f"Atypique univarié (IQR) sur « {col} » : {n_out} ligne(s) "
                        f"({100 * n_out / n:.1f} %) hors de [{fence_low:.2f} ; {fence_high:.2f}]"
                        f"{scale_txt} — {n_low} trop basse(s), {n_high} trop haute(s), "
                        f"dont {n_ext} très atypique(s) (> Q±3×IQR). "
                        f"Distribution : min={clean.min():.2f}, médiane={med:.2f}, "
                        f"max={clean.max():.2f}, asymétrie={skew:.1f}.{hint_txt} "
                        "Ce n'est pas une erreur certaine : valeur extrême possible ou erreur de saisie."
                    ),
                    proposed_action="verify",
                    method="iqr_1_5",
                    extra={
                        "invalid_count": n_out,
                        "pct": round(100 * n_out / n, 2),
                        "q1": float(clean.quantile(0.25)),
                        "q3": float(clean.quantile(0.75)),
                        "iqr": iqr,
                        "low": fence_low,
                        "high": fence_high,
                        "scale": "log" if use_log else "linear",
                        "low_count": n_low,
                        "high_count": n_high,
                        "extreme_count": n_ext,
                        "top_values": top_values,
                        "hints": hint_counts,
                        "profile": profile,
                        "row_indices": [int(i) for i in order[:50]],
                        "rule": (
                            "valeur < Q1-1.5*IQR ou valeur > Q3+1.5*IQR"
                            + (" (sur log(valeur))" if use_log else "")
                        ),
                    },
                )
            )

            for idx in order[: self.max_detail_rows]:
                val = float(series.loc[idx])
                is_low = bool(below.loc[idx])
                side = "basse" if is_low else "haute"
                level = "très atypique" if bool(extreme.loc[idx]) else "atypique"
                rz = (0.6745 * (val - med) / mad) if mad > 0 else None
                rz_txt = f", z robuste={rz:+.1f}" if rz is not None else ""
                ratio_txt = f", ≈{val / med:.1f}× la médiane" if med not in (0, 0.0) else ""
                h = row_hints.get(int(idx), [])
                results.append(
                    DetectedAnomaly(
                        category="outlier_iqr",
                        severity="to_verify",
                        column_name=str(col),
                        row_index=int(idx),
                        current_value=str(df.at[idx, col]),
                        explanation=(
                            f"Ligne {int(idx) + 1} · « {col} » = {df.at[idx, col]} : valeur {level} "
                            f"(extrémité {side}, {float(dist.loc[idx]):.1f}×IQR au-delà du seuil "
                            f"[{fence_low:.2f} ; {fence_high:.2f}]{rz_txt}{ratio_txt}). "
                            + (("Piste : " + " ; ".join(h) + ". ") if h else "")
                            + "À vérifier avant correction."
                        ),
                        proposed_action="verify",
                        method="iqr_1_5",
                        extra={
                            "low": fence_low,
                            "high": fence_high,
                            "side": side,
                            "level": "extreme" if bool(extreme.loc[idx]) else "mild",
                            "iqr_distance": round(float(dist.loc[idx]), 2),
                            "robust_z": None if rz is None else round(float(rz), 2),
                            "median": med,
                            "hints": h,
                        },
                    )
                )
        return results

    @staticmethod
    def _hints(val: float, median: float, neg_unexpected: bool) -> list[str]:
        hints: list[str] = []
        if val in SENTINELS:
            hints.append(f"{val:g} ressemble à un code « non-réponse »")
        if neg_unexpected and val < 0:
            hints.append("valeur négative alors que presque toutes les autres sont positives")
        if median:
            ratio = val / median
            for k in SCALE_FACTORS:
                if abs(ratio / k - 1) < 0.03:
                    hints.append(f"≈ {k:g}× la médiane : erreur de virgule ou d'unité possible")
                    break
        return hints

    # ------------------------------------------------------------------ #
    # Isolation Forest robuste
    # ------------------------------------------------------------------ #
    def detect_isolation_forest(
        self,
        df: pd.DataFrame,
        columns: list[str],
        iqr_rows: dict[int, list[str]] | None = None,
    ) -> list[DetectedAnomaly]:
        df = df.reset_index(drop=True)
        cols = [c for c in columns if c in df.columns]
        if len(cols) < 2 or len(df) < 15:
            return []

        usable = cols[: self.max_if_features]
        work = df  # TOUTES les lignes sont notées ; seul l'apprentissage est échantillonné
        sampled = len(df) > self.max_if_rows
        if sampled:
            fit_pos = np.sort(
                np.random.default_rng(42).choice(len(df), size=self.max_if_rows, replace=False)
            )
        else:
            fit_pos = np.arange(len(df))

        frame = work[usable].apply(pd.to_numeric, errors="coerce")
        usable = [c for c in usable if int(frame[c].notna().sum()) >= 10]
        if len(usable) < 2:
            return []
        frame = frame[usable]

        raw = np.array(frame.to_numpy(dtype=float), copy=True)
        # statistiques robustes sur les valeurs d'origine
        med = np.nanmedian(raw, axis=0)
        mad = np.nanmedian(np.abs(raw - med), axis=0) * MAD_TO_SIGMA
        std = np.nanstd(raw, axis=0)
        scale = np.where(mad > 1e-9, mad, np.where(std > 1e-9, std, 1.0))

        # imputation par la médiane + transformation log des colonnes asymétriques
        matrix = raw.copy()
        nan_pos = np.where(np.isnan(matrix))
        if nan_pos[0].size:
            matrix[nan_pos] = np.take(med, nan_pos[1])
        logged: list[str] = []
        for j, name in enumerate(usable):
            col = matrix[:, j]
            if col.min() >= 0 and abs(float(pd.Series(col).skew())) > 2:
                matrix[:, j] = np.log1p(col)
                logged.append(name)
        med_t = np.median(matrix, axis=0)  # médiane sur l'espace du modèle

        models = [
            IsolationForest(
                n_estimators=self.n_estimators,
                contamination="auto",
                random_state=s,
                n_jobs=1,
                max_samples=min(256, len(fit_pos)),
            ).fit(matrix[fit_pos])
            for s in self.seeds
        ]

        def avg_score(m: np.ndarray) -> np.ndarray:
            return np.mean([mod.decision_function(m) for mod in models], axis=0)

        scores = avg_score(matrix)

        # seuil adaptatif : médiane − k×MAD des scores, plafonné à max_flag_ratio
        s_med = float(np.median(scores))
        s_mad = float(np.median(np.abs(scores - s_med))) * MAD_TO_SIGMA
        thr = s_med - self.score_mad_k * s_mad if s_mad > 1e-9 else float(np.quantile(scores, 0.02))
        flagged = np.where(scores < thr)[0]
        cap = max(1, int(self.max_flag_ratio * len(scores)))
        if len(flagged) > cap:
            flagged = flagged[np.argsort(scores[flagged])[:cap]]
        if len(flagged) == 0:
            return []
        flagged = flagged[np.argsort(scores[flagged])]  # plus atypique d'abord

        index_labels = list(work.index)
        outlier_idx = [int(index_labels[i]) for i in flagged]
        both_rows = [i for i in outlier_idx if iqr_rows and i in iqr_rows]
        sample_note = (
            f" (modèle appris sur un échantillon de {len(fit_pos)} lignes ; "
            f"les {len(df)} lignes sont toutes évaluées)"
            if sampled
            else ""
        )
        log_note = f" Variables très asymétriques passées en log : {', '.join(logged)}." if logged else ""

        results = [
            DetectedAnomaly(
                category="outlier_iforest",
                severity="to_verify",
                explanation=(
                    f"Atypique multivarié (Isolation Forest) : {len(outlier_idx)} ligne(s) "
                    f"({100 * len(outlier_idx) / len(matrix):.1f} %) inhabituelle(s) au regard de la "
                    f"combinaison des colonnes {', '.join(usable)}{sample_note}. "
                    f"Seuil adaptatif sur le score (médiane − {self.score_mad_k:g}×MAD), "
                    f"{len(self.seeds)} modèles moyennés pour la stabilité. "
                    f"{len(both_rows)} ligne(s) également signalée(s) par l'IQR (priorité haute).{log_note} "
                    "Pas une erreur certaine — peut être un profil rare légitime."
                ),
                proposed_action="verify",
                method="isolation_forest",
                extra={
                    "invalid_count": len(outlier_idx),
                    "features": usable,
                    "log_transformed": logged,
                    "row_indices": outlier_idx[:50],
                    "all_row_indices": outlier_idx,
                    "confirmed_by_iqr": both_rows[:50],
                    "sampled": sampled,
                    "sample_size": int(len(fit_pos)),
                    "score_threshold": float(thr),
                    "score_median": s_med,
                    "n_models": len(self.seeds),
                    "rule": "IsolationForest, seuil adaptatif médiane−k×MAD du score, plafond 10 %",
                },
            )
        ]

        # --- contribution réelle de chaque variable (lignes détaillées) ---
        detail = flagged[: self.max_detail_rows]
        k = len(usable)
        probe = np.repeat(matrix[detail], k, axis=0)  # (len(detail)*k, k)
        for r in range(len(detail)):
            for j in range(k):
                probe[r * k + j, j] = med_t[j]
        gains = (avg_score(probe) - np.repeat(scores[detail], k)).reshape(len(detail), k)

        for r, pos in enumerate(detail):
            orig_i = int(index_labels[pos])
            g = np.clip(gains[r], 0, None)
            tot = float(g.sum())
            contrib = (g / tot * 100) if tot > 1e-12 else np.zeros(k)
            z_rob = (raw[pos] - med) / scale
            order = np.argsort(-contrib)[:3]
            drivers = [
                {
                    "column": usable[j],
                    "value": None if np.isnan(raw[pos][j]) else float(raw[pos][j]),
                    "typical": float(med[j]),
                    "robust_z": None if np.isnan(z_rob[j]) else round(float(z_rob[j]), 2),
                    "contribution_pct": round(float(contrib[j]), 1),
                    "direction": "au-dessus" if raw[pos][j] > med[j] else "en dessous",
                }
                for j in order
                if not np.isnan(raw[pos][j])
            ]
            drv_txt = ", ".join(
                f"{d['column']}={d['value']:.3g} ({d['direction']} de la normale {d['typical']:.3g}, "
                f"{d['contribution_pct']:.0f} % de l'écart)"
                for d in drivers
            )
            conf = iqr_rows.get(orig_i) if iqr_rows else None
            conf_txt = f" Confirmé aussi par l'IQR sur : {', '.join(conf)}." if conf else ""
            top_pct = 100 * float(np.sum(scores <= scores[pos])) / len(scores)
            results.append(
                DetectedAnomaly(
                    category="outlier_iforest",
                    severity="to_verify",
                    row_index=orig_i,
                    explanation=(
                        f"Ligne {orig_i + 1} atypique (Isolation Forest, score={float(scores[pos]):.3f}, "
                        f"parmi les {top_pct:.1f} % de lignes les plus isolées). "
                        f"Variables qui expliquent l'écart : {drv_txt}.{conf_txt} "
                        "Vérifier la cohérence de cette combinaison de réponses."
                    ),
                    proposed_action="verify",
                    method="isolation_forest",
                    extra={
                        "score": float(scores[pos]),
                        "score_threshold": float(thr),
                        "priority": "haute" if conf else "normale",
                        "confirmed_by_iqr": conf or [],
                        "drivers": drivers,
                        "features": usable,
                    },
                )
            )
        return results

    # ------------------------------------------------------------------ #
    # Sélection des colonnes
    # ------------------------------------------------------------------ #
    def _numeric_columns(self, df: pd.DataFrame) -> list[str]:
        cols: list[str] = []
        for col in df.columns:
            if ID_LIKE.search(str(col)):
                continue
            series = df[col]
            if pd.api.types.is_numeric_dtype(series):
                if series.notna().sum() >= 5 and series.nunique(dropna=True) >= 3:
                    cols.append(str(col))
                continue
            sample = series.dropna().head(200)
            if sample.empty:
                continue
            converted = pd.to_numeric(sample, errors="coerce")
            if converted.notna().mean() < 0.8:
                continue
            full = pd.to_numeric(series, errors="coerce")
            if full.notna().sum() >= 5 and full.nunique(dropna=True) >= 3:
                cols.append(str(col))
        return cols

    @staticmethod
    def _continuous_columns(df: pd.DataFrame, numeric_cols: list[str]) -> list[str]:
        """Prefer higher-cardinality numerics (better for IQR / IF than 1/2/3 codes)."""
        ranked: list[tuple[int, str]] = []
        for col in numeric_cols:
            series = pd.to_numeric(df[col], errors="coerce")
            nunique = int(series.nunique(dropna=True))
            if nunique < 4:
                continue
            ranked.append((nunique, col))
        ranked.sort(reverse=True)
        return [c for _, c in ranked]