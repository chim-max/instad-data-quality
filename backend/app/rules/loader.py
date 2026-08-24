"""Load INSTAD business rules from YAML (manuel de collecte)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.core.config import REPO_ROOT


DEFAULT_EXAMPLE = REPO_ROOT / "backend" / "app" / "rules" / "instad_rules.example.yaml"
DEFAULT_ACTIVE = REPO_ROOT / "backend" / "app" / "rules" / "instad_rules.yaml"


@dataclass
class InstadRuleset:
    enquete: dict[str, Any] = field(default_factory=dict)
    domaines: dict[str, Any] = field(default_factory=dict)
    bornes: dict[str, Any] = field(default_factory=dict)
    coherence: list[dict[str, Any]] = field(default_factory=list)
    atypiques: dict[str, Any] = field(default_factory=dict)
    source_path: str | None = None
    loaded: bool = False

    @property
    def ready(self) -> bool:
        return bool(self.enquete.get("code") and self.enquete.get("code") != "A_RENSEIGNER")


def load_instad_rules(path: Path | None = None) -> InstadRuleset:
    """Load active rules if present, else example stub (not marked ready)."""
    candidate = path or DEFAULT_ACTIVE
    if not candidate.exists():
        candidate = DEFAULT_EXAMPLE
    if not candidate.exists():
        return InstadRuleset()

    data = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
    rules = InstadRuleset(
        enquete=dict(data.get("enquete") or {}),
        domaines=dict(data.get("domaines") or {}),
        bornes=dict(data.get("bornes") or {}),
        coherence=list(data.get("coherence") or []),
        atypiques=dict(data.get("atypiques") or {}),
        source_path=str(candidate),
        loaded=True,
    )
    return rules
