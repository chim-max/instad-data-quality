"""Base types for configurable rules (Phase 2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import pandas as pd

from app.services.anomaly_service import DetectedAnomaly


@dataclass
class RuleContext:
    id_column: str | None = None


class Rule(Protocol):
    name: str

    def apply(self, df: pd.DataFrame, context: RuleContext) -> list[DetectedAnomaly]:
        ...
