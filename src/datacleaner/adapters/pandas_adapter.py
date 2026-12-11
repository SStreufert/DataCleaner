"""Pandas adapter for DataCleaner - the canonical cleaning engine.

Implements the EngineAdapter protocol defined in core.execution: the
CleaningPipeline hands a PandasAdapter to every step, and the functions here
are the single implementation of missing-value detection, type conversion,
and boolean parsing.
"""

import numpy as np
import pandas as pd

from datacleaner.core.constants import MISSING_PLACEHOLDERS
from datacleaner.core.execution import EngineAdapter


def is_missing(series: pd.Series) -> pd.Series:
    """Boolean mask of null values or missing placeholders in a column.
    Pandas-specific implementation of missing value detection.
    """
    is_null = series.isna()
    if series.dtype.kind not in "OUS":
        return is_null
    stripped = series.astype(str).str.strip()
    return is_null | (stripped.isin(MISSING_PLACEHOLDERS) & series.notna())


def convert_column(series: pd.Series, data_type: str) -> pd.Series:
    """Convert a column to a canonical DataType using pandas operations.

    Integer conversion truncates toward zero: fractional digits are dropped
    (``"1.5"`` -> 1, ``"-1.5"`` -> -1) and values that cannot be converted
    become null (nullable Int64).
    """
    if data_type == "integer":
        numeric = pd.to_numeric(series, errors="coerce")
        # Truncate fractional values toward zero before converting to nullable
        # Int64: "1.5" -> 1, "-1.5" -> -1, while nulls stay null.
        if numeric.isna().any():
            truncated = numeric.copy()
            mask = numeric.notna()
            truncated[mask] = numeric[mask].astype(int)
            return truncated.astype("Int64")
        return numeric.astype("int64")
    if data_type == "float":
        return pd.to_numeric(series, errors="coerce").astype("float64")
    if data_type == "string":
        return series.astype(str)
    if data_type == "datetime":
        # format="mixed" parses heterogeneous formats per element, matching the
        # profiler's detection logic (column_profiling._looks_like_datetime).
        return pd.to_datetime(series, errors="coerce", format="mixed")
    if data_type == "boolean":
        return series.map(parse_boolean).astype(bool)
    return series


def parse_boolean(value: object) -> bool:
    """Parse a value as a boolean using pandas-compatible logic.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0
    lowered = str(value).strip().lower()
    return lowered in {"true", "t", "yes", "1"}


def as_number(value: object) -> float | None:
    """Convert value to float if possible, otherwise return None.
    """
    if isinstance(value, (int, float, np.integer, np.floating)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


class PandasAdapter(EngineAdapter):
    """Concrete EngineAdapter implementation using pandas."""

    def is_missing(self, series: pd.Series) -> pd.Series:
        """Return a boolean mask of null or placeholder values in ``series``."""
        return is_missing(series)

    def convert_column(self, series: pd.Series, data_type: str) -> pd.Series:
        """Convert ``series`` to the canonical ``data_type`` via pandas operations."""
        return convert_column(series, data_type)

    def parse_boolean(self, value: object) -> bool:
        """Parse a single cell value as a boolean using pandas-compatible logic."""
        return parse_boolean(value)


__all__ = [
    "PandasAdapter",
    "as_number",
    "convert_column",
    "is_missing",
    "parse_boolean",
]