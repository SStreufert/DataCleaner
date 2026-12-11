"""ColumnProfilingStep: auto-detect column types and produce a draft DataDictionary."""

import re

import numpy as np
import pandas as pd

from datacleaner.core.constants import MISSING_PLACEHOLDERS
from datacleaner.core.data_dictionary import (
    ColumnMetadata,
    ColumnProfile,
    DataDictionary,
    canonical_data_type,
)

# Constants used across profiling helpers
_NUMERIC_TYPES = ("integer", "float")
_PATTERNS: tuple[str, ...] = (
    r"^\+?\d{1,3}[-\s]?\d{3,4}[-\s]?\d{4}$",
    r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
)

__all__ = ["MISSING_PLACEHOLDERS", "ColumnProfilingStep"]


def _is_text_dtype(dtype: object) -> bool:
    kind = getattr(dtype, "kind", None)
    return kind in ("O", "S", "U", "T") or isinstance(dtype, pd.CategoricalDtype)


def _placeholder_mask(series: pd.Series) -> pd.Series:
    """Boolean mask of values that are missing placeholders (text dtypes only)."""
    if not _is_text_dtype(series.dtype):
        return pd.Series(False, index=series.index)
    stripped = series.astype(str).str.strip()
    return stripped.isin(MISSING_PLACEHOLDERS) & series.notna()


def _non_missing_mask(series: pd.Series) -> pd.Series:
    """Boolean mask of values that are neither null nor a missing placeholder."""
    return series.notna() & ~_placeholder_mask(series)


def _missing_count(series: pd.Series) -> int:
    return int(series.isna().sum()) + int(_placeholder_mask(series).sum())


def _all_integral(series: pd.Series) -> bool:
    numeric = pd.to_numeric(series, errors="coerce")
    mask = _non_missing_mask(series) & numeric.notna()
    values = numeric[mask]
    if values.empty:
        return False
    return bool(np.all(values == np.floor(values)))


def _looks_like_datetime(series: pd.Series) -> bool:
    mask = _non_missing_mask(series)
    if not mask.any():
        return False
    parsed = pd.to_datetime(series[mask], errors="coerce", format="mixed")
    valid = parsed.notna()
    return float(valid.sum()) / float(mask.sum()) >= 0.9


def _infer_object_type(series: pd.Series) -> str:
    mask = _non_missing_mask(series)
    if not mask.any():
        return "string"
    values = series[mask]
    if bool(values.map(lambda v: isinstance(v, (bool, np.bool_))).all()):
        return "boolean"
    numeric = pd.to_numeric(series, errors="coerce")
    numeric_values = numeric[mask]
    if numeric_values.notna().all():
        return "integer" if _all_integral(series) else "float"
    stripped = values.astype(str).str.strip().str.lower()
    if bool(stripped.isin({"true", "false", "t", "f", "yes", "no"}).all()):
        return "boolean"
    if _looks_like_datetime(series):
        return "datetime"
    return "string"


def _infer_canonical_type(series: pd.Series) -> str:
    dtype = series.dtype
    if _is_text_dtype(dtype):
        return _infer_object_type(series)
    try:
        canonical = canonical_data_type(dtype)
    except ValueError:
        return _infer_object_type(series)
    if canonical == "float" and _all_integral(series):
        return "integer"
    return canonical


def _observed_range(series: pd.Series) -> tuple[float | None, float | None]:
    numeric = pd.to_numeric(series, errors="coerce")
    mask = _non_missing_mask(series) & numeric.notna()
    values = numeric[mask]
    if values.empty:
        return None, None
    return float(values.min()), float(values.max())


def _compute_mean(series: pd.Series) -> float | None:
    """Compute arithmetic mean of numeric values, excluding missing placeholders."""
    numeric = pd.to_numeric(series, errors="coerce")
    mask = _non_missing_mask(series) & numeric.notna()
    values = numeric[mask]
    if values.empty:
        return None
    return float(values.mean())


def _compute_median(series: pd.Series) -> float | None:
    """Compute median of numeric values, excluding missing placeholders."""
    numeric = pd.to_numeric(series, errors="coerce")
    mask = _non_missing_mask(series) & numeric.notna()
    values = numeric[mask]
    if values.empty:
        return None
    return float(values.median())


def _compute_mode(series: pd.Series) -> float | None:
    """Compute mode of numeric values, excluding missing placeholders. Returns first mode if multiple."""
    numeric = pd.to_numeric(series, errors="coerce")
    mask = _non_missing_mask(series) & numeric.notna()
    values = numeric[mask]
    if values.empty:
        return None
    modes = values.mode()
    if modes.empty:
        return None
    return float(modes.iloc[0])


def _suggest_pattern(series: pd.Series) -> str | None:
    mask = _non_missing_mask(series)
    if not mask.any():
        return None
    values = series[mask].astype(str).str.strip()
    for pattern in _PATTERNS:
        if bool(values.str.fullmatch(pattern).all()):
            return pattern
    return None


def _suggest_standardized_name(name: str) -> str:
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
    s = re.sub(r"[^0-9A-Za-z]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_").lower()
    return s or name.strip().lower()


def _suggest_description(name: str) -> str:
    parts = [p for p in re.split(r"[^0-9A-Za-z]+|(?<=[a-z0-9])(?=[A-Z])", name.strip()) if p]
    if not parts:
        return name.strip()
    words = [p if (p.isupper() and len(p) > 1) else p[:1].upper() + p[1:].lower() for p in parts]
    return " ".join(words)


def _analyze_value_types(series: pd.Series) -> dict[str, int]:
    """Analyze the actual types of values in a series, returning counts per type.
    
    Returns a dictionary with keys: 'integer', 'float', 'boolean', 'datetime', 'string', 'object'
    representing the count of values that match each type.
    """
    mask = _non_missing_mask(series)
    if not mask.any():
        return {"integer": 0, "float": 0, "boolean": 0, "datetime": 0, "string": 0, "object": 0}
    
    values = series[mask]
    type_counts = {"integer": 0, "float": 0, "boolean": 0, "datetime": 0, "string": 0, "object": 0}
    
    for value in values:
        # Check for boolean first (since bool is subclass of int in Python)
        if isinstance(value, (bool, np.bool_)):
            type_counts["boolean"] += 1
        elif isinstance(value, (int, np.integer)):
            type_counts["integer"] += 1
        elif isinstance(value, (float, np.floating)):
            type_counts["float"] += 1
        else:
            # Try to parse as datetime
            try:
                pd.Timestamp(value)
                type_counts["datetime"] += 1
            except (ValueError, TypeError):
                # Treat as string or object
                if isinstance(value, str):
                    type_counts["string"] += 1
                else:
                    type_counts["object"] += 1
    return type_counts


class ColumnProfilingStep:
    """Auto-detect column types and produce a draft DataDictionary."""

    def profile(self, df: pd.DataFrame) -> DataDictionary:
        """Profile the input DataFrame and return a DataDictionary with inferred profiles."""
        dictionary = DataDictionary(configured=False)
        for col_name in df.columns:
            series = df[col_name]
            # Missing detection
            is_null = series.isna()
            placeholder_mask = _placeholder_mask(series)
            missing_mask = is_null | placeholder_mask
            non_missing_mask = ~missing_mask

            # Infer data type
            # Use series with missing values removed? Use original series for type inference.
            inferred_type = _infer_canonical_type(series)
            # For object columns that are all numeric after cleaning, _infer_canonical_type may already give correct.
            # Ensure we treat empty series as string.
            if series.empty:
                inferred_type = "string"

            # Constraints are derived from transformations; profiling never
            # seeds them (statistics like the observed range and detected
            # pattern go to metadata only).

            # Compute metadata
            metadata = ColumnMetadata()
            metadata.data_type = inferred_type
            # Distinct count of non-missing values (string comparison after stripping?)
            non_missing_vals = series[non_missing_mask]
            if inferred_type == "string":
                # Compare stripped strings for distinctness
                stripped = non_missing_vals.astype(str).str.strip()
                distinct_count = stripped.nunique()
            else:
                distinct_count = non_missing_vals.nunique()
            metadata.distinct_count = int(distinct_count) if not pd.isna(distinct_count) else 0
            missing_count = int(missing_mask.sum())
            metadata.missing_count = missing_count
            metadata.null_ratio = missing_count / len(series) if len(series) > 0 else 0.0
            # Observed range is a statistic, not a constraint
            if inferred_type in ("integer", "float"):
                metadata.min_value, metadata.max_value = _observed_range(series)
            # Mean, median, mode for numeric
            if inferred_type in ("integer", "float"):
                metadata.mean_value = _compute_mean(series)
                metadata.median_value = _compute_median(series)
                metadata.mode_value = _compute_mode(series)
            # Pattern for strings (regex suggestion)
            if inferred_type == "string":
                metadata.pattern = _suggest_pattern(series)
            # Type distribution (for string columns, show what types of values are actually present)
            if inferred_type == "string":
                metadata.type_distribution = _analyze_value_types(series)
            # Unit left empty
            # Source data type (original pandas dtype as string)
            source_dtype = str(series.dtype)
            # Build profile
            profile = ColumnProfile(
                source_name=str(col_name),
                standardized_name="",  # empty as per tests
                description="",        # empty as per tests
                unit="",
                data_type=inferred_type,
                source_data_type=source_dtype,
                metadata=metadata,
                transformations=[],   # no transformations yet
            )
            dictionary.add_profile(profile)
        return dictionary