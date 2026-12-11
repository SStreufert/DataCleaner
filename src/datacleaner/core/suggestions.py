"""Pure functions for auto-generating transformations based on profiling.

This module provides the core logic for Plan A (auto type coercion) and the
explicit "suggest allowed values from data" helper. All functions are pure
and UI-free.
"""

from collections import Counter

import pandas as pd

from datacleaner.core.column_profiling import _non_missing_mask
from datacleaner.core.data_dictionary import (
    ColumnProfile,
    DataDictionary,
    canonical_data_type,
)
from datacleaner.core.transformations import (
    convert_type_transformation,
)


def natural_canonical_type(source_data_type: str) -> str:
    """Return the canonical type that the source dtype naturally holds.

    This maps the original pandas/numpy dtype to its natural canonical type:
    - object/string types → "string"
    - int64/int32/int16/int8/uint64/etc → "integer"
    - float64/float32 → "float"
    - datetime64/timestamp → "datetime"
    - bool → "boolean"

    This differs from the detected type (which may be more specific based on
    value inspection) in that it represents what the source dtype *can* hold
    without any conversion.
    """
    if not source_data_type:
        return "string"
    
    try:
        return canonical_data_type(source_data_type)
    except ValueError:
        # If we can't parse it, default to string
        return "string"


def needs_coercion(profile: ColumnProfile) -> bool:
    """Return True if the profile's detected type differs from the source dtype's natural type.

    This determines whether a coercion transformation should be added.
    Coercion is needed when:
    - profile.data_type is set (non-empty)
    - AND profile.data_type differs from natural_canonical_type(profile.source_data_type)

    Generates transformations for: object→datetime, object→integer,
    object→float, object→boolean, float64→integer (all-integral promotion).
    Skips: object→string, datetime64→datetime, int64→integer,
    float32→float, etc. (no-op casts).
    """
    if not profile.data_type:
        return False
    
    natural_type = natural_canonical_type(profile.source_data_type)
    detected_type = profile.data_type
    
    # No coercion needed if detected type matches natural type
    return detected_type != natural_type


def populate_coercion_transformations(dictionary: DataDictionary) -> int:
    """Populate auto_coercion convert_type transformations for profiles needing coercion.

    For each profile where needs_coercion is True:
    1. Drop any existing origin="auto_coercion" transformations
    2. Append a new convert_type transformation with origin="auto_coercion" at the end
       (after user and auto_constraint transformations, so it runs last)
    3. Mark dictionary.configured = True

    Returns the count of transformations populated.
    Idempotent: calling multiple times replaces prior auto transformations without duplication.
    """
    count = 0
    for profile in dictionary.profiles.values():
        if needs_coercion(profile):
            # Remove existing auto_coercion transformations
            profile.transformations = [
                tf for tf in profile.transformations
                if tf.origin != "auto_coercion"
            ]
            # Append new auto_coercion transformation at the end (runs last)
            auto_tf = convert_type_transformation(profile.data_type)
            auto_tf.origin = "auto_coercion"
            profile.transformations.append(auto_tf)
            dictionary.configured = True
            count += 1
    return count


def remove_coercion_transformations(dictionary: DataDictionary) -> int:
    """Remove all origin="auto_coercion" transformations from the dictionary.

    Leaves user-created transformations (origin="" or any other origin) untouched.
    Returns the count of transformations removed.
    """
    count = 0
    for profile in dictionary.profiles.values():
        original_len = len(profile.transformations)
        profile.transformations = [
            tf for tf in profile.transformations
            if tf.origin != "auto_coercion"
        ]
        count += original_len - len(profile.transformations)
    return count


# =============================================================================
# Explicit allowed-values suggestion
# =============================================================================

_MAX_SUGGESTED_VALUES = 50


def suggest_allowed_values(
    series: pd.Series,
) -> tuple[list[str], dict[str, list[str]]] | None:
    """Propose an explicit allowed-values rule for a string column.

    Groups the non-missing values case-insensitively (after stripping
    whitespace) and picks one canonical form per group: the most frequent
    variant, ties broken alphabetically. This turns case noise such as
    ``widget`` / ``Widget`` / ``WIDGET`` into a single allowed value.

    Returns ``(canonical_values, merge_map)`` where ``merge_map`` maps each
    canonical value to every raw variant it absorbs (itself included), or
    ``None`` when the column is unsuitable (no values, or more than
    ``_MAX_SUGGESTED_VALUES`` distinct groups).
    """
    mask = _non_missing_mask(series)
    values = series[mask]
    if values.empty:
        return None
    stripped = values.astype(str).str.strip()
    stripped = stripped[stripped != ""]
    if stripped.empty:
        return None

    groups: dict[str, Counter[str]] = {}
    for raw in stripped:
        key = raw.lower()
        groups.setdefault(key, Counter())[raw] += 1

    if not (1 <= len(groups) <= _MAX_SUGGESTED_VALUES):
        return None

    canonical_values: list[str] = []
    merge_map: dict[str, list[str]] = {}
    for key in sorted(groups):
        counter = groups[key]
        # Most frequent variant wins; ties break alphabetically for determinism.
        canonical = min(counter, key=lambda value: (-counter[value], value))
        canonical_values.append(canonical)
        merge_map[canonical] = sorted(counter)
    return canonical_values, merge_map


