"""Dataset profiling: shape, dtypes, missing counts, samples."""

from __future__ import annotations

import math

import pandas as pd

from app.core.config import Settings
from app.schemas.analysis import ColumnProfile, DatasetProfile


class ProfilingService:
    def __init__(self, settings: Settings):
        self.settings = settings

    def profile(self, df: pd.DataFrame) -> DatasetProfile:
        dup_mask = df.duplicated(keep=False)
        duplicate_row_count = int(dup_mask.sum())
        row_count = int(len(df))
        columns: list[ColumnProfile] = []
        missing_by_column: dict[str, int] = {}

        for col in df.columns:
            series = df[col]
            null_count = int(series.isna().sum())
            missing_by_column[str(col)] = null_count
            non_null = row_count - null_count
            sample_values: list[str] = []
            for value in series.dropna().head(5).tolist():
                sample_values.append(self._stringify(value))

            columns.append(
                ColumnProfile(
                    name=str(col),
                    dtype=str(series.dtype),
                    non_null=non_null,
                    null_count=null_count,
                    null_pct=round((null_count / row_count * 100) if row_count else 0.0, 2),
                    unique_count=int(series.nunique(dropna=True)),
                    sample_values=sample_values,
                )
            )

        memory = int(df.memory_usage(deep=False).sum())
        return DatasetProfile(
            row_count=row_count,
            column_count=int(df.shape[1]),
            memory_bytes_approx=memory,
            duplicate_row_count=duplicate_row_count,
            duplicate_row_pct=round((duplicate_row_count / row_count * 100) if row_count else 0.0, 2),
            columns=columns,
            missing_by_column=missing_by_column,
        )

    def preview(self, df: pd.DataFrame, limit: int | None = None) -> list[dict]:
        n = limit or self.settings.preview_rows
        head = df.head(n).copy()
        # JSON-safe: replace NaN/NaT and cast timestamps
        records: list[dict] = []
        for _, row in head.iterrows():
            item: dict = {}
            for key, value in row.items():
                item[str(key)] = self._json_safe(value)
            records.append(item)
        return records

    @staticmethod
    def _stringify(value) -> str:
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return ""
        text = str(value)
        return text if len(text) <= 80 else text[:77] + "..."

    @staticmethod
    def _json_safe(value):
        if value is None:
            return None
        if isinstance(value, float) and math.isnan(value):
            return None
        if pd.isna(value):
            return None
        if hasattr(value, "isoformat"):
            try:
                return value.isoformat()
            except Exception:  # noqa: BLE001
                return str(value)
        if isinstance(value, (int, float, str, bool)):
            return value
        return str(value)
