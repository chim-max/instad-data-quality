"""Validation rules service — Phase 2 stub (Pandera / business rules)."""

from __future__ import annotations

import pandas as pd

from app.services.anomaly_service import DetectedAnomaly


class ValidationService:
    """Placeholder for type/format/domain validation (Phase 2)."""

    def validate(self, df: pd.DataFrame) -> list[DetectedAnomaly]:
        _ = df
        return []
