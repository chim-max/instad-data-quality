"""Profils de règles métier (un fichier YAML par profil dans `rules/profils/`).

Un profil regroupe des règles inter-colonnes (« Règles métier ») et des contrôles de format
propres à un type de fichier (ex. journaux de sécurité). Il s'active automatiquement d'après les
colonnes du fichier, ou sur choix de l'utilisateur à l'import. Sans profil activé, rien ne change.
"""

from __future__ import annotations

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

    def matched_columns(self, columns: Iterable[object]) -> list[str]:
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
    cols = tuple(str(c) for c in (activation.get("colonnes") or []))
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
