"""Profils de règles métier (un fichier YAML par profil dans `rules/profils/`).

Un profil regroupe des règles inter-colonnes (« Règles métier ») et des contrôles de format
propres à un type de fichier (ex. journaux de sécurité). Il s'active automatiquement d'après les
colonnes du fichier, ou sur choix de l'utilisateur à l'import. Sans profil activé, rien ne change.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Literal

import yaml

PROFILES_DIR = Path(__file__).resolve().parent / "profils"

# Valeurs spéciales du choix utilisateur.
AUTO = "auto"
NONE = "aucun"

Mode = Literal["auto", "choisi"]

# Mots vides retirés des noms de colonnes (« Date de clôture » → « date cloture »).
_STOP = {"de", "du", "des", "la", "le", "les", "d", "l", "a", "au", "aux", "en", "et", "of", "the"}
# Une colonne correspond à un synonyme si elle en contient tous les mots, plus au plus 2 autres.
MAX_EXTRA_WORDS = 2


def name_tokens(name: object) -> tuple[str, ...]:
    """Mots d'un nom de colonne : sans accents, minuscules, ponctuation retirée, mots vides et pluriel (s, x)
    retirés. « DATES_DE_CLÔTURES » et « Date de cloture » donnent tous deux (« date », « cloture »).
    Confusion courante -é / -er : « Montant facturer » = « Montant facturé » (même règle des deux côtés)."""
    raw = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower()
    words = [w for w in re.split(r"[^a-z0-9]+", raw) if w and w not in _STOP]
    words = [w[:-1] if len(w) > 3 and w[-1] in "sx" else w for w in words]
    return tuple(w[:-1] if len(w) >= 5 and w.endswith("er") else w for w in words)


def value_key(value: object) -> str:
    """Valeur comparée sans accents, casse ni espaces en trop (« Clôturé » = « cloture »)."""
    raw = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", raw).strip()


def match_concepts(concepts: dict[str, tuple[str, ...]], columns: Iterable[object]) -> dict[str, str]:
    """{concept: colonne} : chaque concept prend la colonne la plus proche d'un de ses synonymes (égalité,
    puis le moins de mots en plus) ; une colonne ne sert qu'à un concept."""
    cols = [(str(c), set(name_tokens(c)), len(name_tokens(c))) for c in columns]
    scored: list[tuple[int, int, int, str, str]] = []
    for k, (concept, synonyms) in enumerate(concepts.items()):
        for j, (col, words, n) in enumerate(cols):
            best = None
            for syn in synonyms:
                need = set(name_tokens(syn))
                if need and need <= words and n - len(need) <= MAX_EXTRA_WORDS:
                    extra = n - len(need)
                    best = extra if best is None else min(best, extra)
            if best is not None:
                scored.append((best, k, j, concept, col))
    out: dict[str, str] = {}
    used: set[str] = set()
    for _extra, _k, _j, concept, col in sorted(scored):
        if concept not in out and col not in used:
            out[concept] = col
            used.add(col)
    return out


@dataclass(frozen=True)
class RulesProfile:
    id: str
    label: str
    description: str = ""
    activation_columns: tuple[str, ...] = ()
    min_columns: int = 1
    rules: tuple[dict[str, Any], ...] = ()
    value_rules: tuple[dict[str, Any], ...] = ()
    # Section « manquants » : colonnes facultatives / requises sous condition.
    missing_rules: dict[str, Any] = field(default_factory=dict, hash=False, compare=False)
    source_path: str | None = None
    # Profils « à concepts » : {concept: synonymes} ; règles « quand / alors » sur les concepts.
    concepts: dict[str, tuple[str, ...]] = field(default_factory=dict, hash=False, compare=False)
    concept_rules: tuple[dict[str, Any], ...] = ()

    def concept_map(self, columns: Iterable[object]) -> dict[str, str]:
        return match_concepts(self.concepts, columns) if self.concepts else {}

    def matched_columns(self, columns: Iterable[object]) -> list[str]:
        if self.concepts:
            return list(self.concept_map(columns).values())
        present = {str(c).strip().lower(): str(c) for c in columns}
        return [present[c.lower()] for c in self.activation_columns if c.lower() in present]

    def matches(self, columns: Iterable[object]) -> bool:
        return bool(self.activation_columns) and len(self.matched_columns(columns)) >= self.min_columns


@dataclass(frozen=True)
class ActiveProfile:
    profile: RulesProfile
    mode: Mode
    matched: list[str] = field(default_factory=list)


def _load(path: Path) -> RulesProfile:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    activation = data.get("activation") or {}
    raw_cols = activation.get("colonnes") or []
    concepts: dict[str, tuple[str, ...]] = {}
    if isinstance(raw_cols, dict):  # profil à concepts : {concept: [synonymes]}
        concepts = {str(k): tuple(str(s) for s in (v or [k])) for k, v in raw_cols.items()}
        cols = tuple(concepts)
    else:
        cols = tuple(str(c) for c in raw_cols)
    return RulesProfile(
        id=str(data.get("id") or path.stem),
        label=str(data.get("libelle") or data.get("id") or path.stem),
        description=str(data.get("description") or ""),
        activation_columns=cols,
        min_columns=int(activation.get("min_colonnes") or len(cols) or 1),
        rules=tuple(r for r in (data.get("regles") or []) if isinstance(r, dict)),
        value_rules=tuple(r for r in (data.get("valeurs") or []) if isinstance(r, dict)),
        missing_rules=dict(data.get("manquants") or {}),
        source_path=str(path),
        concepts=concepts,
        concept_rules=tuple(r for r in (data.get("regles_concepts") or []) if isinstance(r, dict)),
    )


@lru_cache(maxsize=1)
def _all_profiles(directory: str) -> tuple[RulesProfile, ...]:
    base = Path(directory)
    if not base.is_dir():
        return ()
    return tuple(_load(p) for p in sorted(base.glob("*.yaml")))


def list_profiles(directory: Path = PROFILES_DIR) -> list[RulesProfile]:
    return list(_all_profiles(str(directory)))


def get_profile(profile_id: str | None, directory: Path = PROFILES_DIR) -> RulesProfile | None:
    if not profile_id:
        return None
    return next((p for p in list_profiles(directory) if p.id == profile_id), None)


def is_valid_choice(choice: str | None) -> bool:
    return choice in (None, "", AUTO, NONE) or get_profile(choice) is not None


def resolve_profile(columns: Iterable[object], choice: str | None = None) -> ActiveProfile | None:
    """Profil à appliquer : choix explicite, « aucun », ou détection d'après les colonnes."""
    columns = list(columns)
    if choice == NONE:
        return None
    if choice and choice != AUTO:
        profile = get_profile(choice)
        if profile is None:
            raise ValueError(f"Profil de règles inconnu : {choice}")
        return ActiveProfile(profile, "choisi", profile.matched_columns(columns))
    candidates = [(len(p.matched_columns(columns)), p) for p in list_profiles() if p.matches(columns)]
    if not candidates:
        return None
    _, best = max(candidates, key=lambda item: item[0])
    return ActiveProfile(best, "auto", best.matched_columns(columns))
