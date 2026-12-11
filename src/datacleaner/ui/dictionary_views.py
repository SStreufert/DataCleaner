"""Display-row builders and input parsers for DataDictionary profiles."""

from __future__ import annotations

from typing import Any

import pandas as pd

from datacleaner.core.column_profiling import _non_missing_mask
from datacleaner.core.data_dictionary import ColumnConstraints, DataDictionary
from datacleaner.core.suggestions import natural_canonical_type


def format_constraints(constraints: ColumnConstraints) -> str:
    """Render a derived ColumnConstraints summary as a human-readable string.

    Only set constraints are reported; the summary itself is computed from the
    profile's constraint-type transformations (see ``derive_constraints``).
    """
    parts: list[str] = []
    if constraints.min_value is not None and constraints.max_value is not None:
        parts.append(f"[{constraints.min_value}, {constraints.max_value}]")
    else:
        if constraints.min_value is not None:
            parts.append(f"min {constraints.min_value}")
        if constraints.max_value is not None:
            parts.append(f"max {constraints.max_value}")
    if constraints.regex is not None:
        parts.append(f"regex: {constraints.regex}")
    if constraints.allowed_values is not None:
        parts.append(f"allowed: {', '.join(constraints.allowed_values)}")
    return "; ".join(parts) if parts else "none"


def profile_rows(dictionary: DataDictionary) -> list[dict[str, str]]:
    """Render a DataDictionary as display rows for the auto-profile table."""
    rows: list[dict[str, str]] = []
    for name, profile in dictionary.profiles.items():
        rows.append(
            {
                "Column": name,
                "Title": profile.description or name,
                "Unit": profile.unit,
                "Type": profile.data_type,
                "Constraints": format_constraints(profile.constraints),
            }
        )
    return rows


def detailed_profile_rows(dictionary: DataDictionary, df: pd.DataFrame | None = None) -> dict[str, dict[str, str]]:
    """Render a DataDictionary as a transposed detailed statistics table.

    Returns a dict keyed by metric name (``Raw Type``, ``Inferred Data Type``,
    ``Min/Max``, ``Mean``, ``Median``, ``Mode``, ``Null Count``, ``Unique Values``,
    ``Pattern``), where each value maps the source column name to its formatted
    string value. This yields a DataFrame whose columns are the source data
    columns and whose rows are the listed metrics.
    """
    if not dictionary.profiles:
        return {}

    # Metric rows; inner dicts keyed by source column name.
    table: dict[str, dict[str, str]] = {
        metric: {}
        for metric in (
            "Raw Type",
            "Inferred Type",
            "Standardized Name",
            "Description",
            "Min/Max",
            "Mean",
            "Median",
            "Mode",
            "Std Dev",
            "Skewness",
            "Kurtosis",
            "Pattern",
            "Unique Values",
            "Null Count",
        )
    }

    def format_value(val: float | None) -> str:
        """Format a value for display, converting whole-number floats to int representation."""
        if val is None:
            return ""
        if isinstance(val, float) and val.is_integer():
            return str(int(val))
        return str(val)

    for name, profile in dictionary.profiles.items():
        metadata = profile.metadata

        # Determine min/max display
        if profile.data_type in ("integer", "float"):
            # Numeric types: show value range
            if metadata.min_value is not None and metadata.max_value is not None:
                value_range = f"{format_value(metadata.min_value)} / {format_value(metadata.max_value)}"
            elif metadata.min_value is not None:
                value_range = f"min {format_value(metadata.min_value)}"
            elif metadata.max_value is not None:
                value_range = f"max {format_value(metadata.max_value)}"
            else:
                value_range = ""
        elif profile.data_type == "string":
            # String columns: show min/max length of non-null values
            if df is not None and name in df.columns:
                # Compute lengths of non-null, non-placeholder strings
                series = df[name].dropna()
                # Filter out missing placeholders
                mask = _non_missing_mask(series)
                if mask.any():
                    lengths = series[mask].astype(str).str.len()
                    min_len = int(lengths.min())
                    max_len = int(lengths.max())
                    value_range = f"{min_len} / {max_len} (chars)"
                else:
                    value_range = ""
            else:
                value_range = ""
        else:
            # For other types (datetime, boolean) fall back to value range if available
            if metadata.min_value is not None and metadata.max_value is not None:
                value_range = f"{format_value(metadata.min_value)} - {format_value(metadata.max_value)}"
            elif metadata.min_value is not None:
                value_range = f"min {format_value(metadata.min_value)}"
            elif metadata.max_value is not None:
                value_range = f"max {format_value(metadata.max_value)}"
            else:
                value_range = ""

# Format null/missing count
        missing_count = metadata.missing_count if metadata.missing_count is not None else 0
        null_ratio = metadata.null_ratio
        if null_ratio is not None and missing_count != 0:
            null_info = f"{missing_count} ({null_ratio:.1%})"
        else:
            null_info = str(missing_count)

        # Format distinct count
        distinct_count = metadata.distinct_count if metadata.distinct_count is not None else 0

        # Format pattern
        pattern = metadata.pattern if metadata.pattern is not None else ""

        # Distribution stats (std/skew/kurt) are computed from the live
        # dataframe rather than persisted in profiling metadata; numeric
        # columns only. Masking matches the profiler: exclude missing
        # placeholders, then coerce to numeric.
        std_dev = skewness = kurtosis = None
        if df is not None and name in df.columns and profile.data_type in ("integer", "float"):
            numeric = pd.to_numeric(df[name], errors="coerce")
            values = numeric[_non_missing_mask(df[name]) & numeric.notna()]
            std_dev = _series_stat(values, "std", 2)
            skewness = _series_stat(values, "skew", 3)
            kurtosis = _series_stat(values, "kurt", 4)

        # Raw type: the canonical type the source dtype naturally holds
        # (object -> string, int64 -> integer, ...). Blank when no raw dtype
        # was recorded (e.g. dictionaries saved before source_data_type).
        raw_type = (
            natural_canonical_type(profile.source_data_type)
            if profile.source_data_type
            else ""
        )
        inferred_type = profile.data_type

        table["Raw Type"][name] = raw_type
        table["Inferred Type"][name] = inferred_type
        table["Standardized Name"][name] = profile.standardized_name or ""
        table["Description"][name] = profile.description or ""
        table["Min/Max"][name] = value_range
        table["Mean"][name] = _format_stat(metadata.mean_value)
        table["Median"][name] = _format_stat(metadata.median_value)
        table["Mode"][name] = _format_stat(metadata.mode_value)
        table["Std Dev"][name] = _format_stat(std_dev)
        table["Skewness"][name] = _format_stat(skewness)
        table["Kurtosis"][name] = _format_stat(kurtosis)
        table["Pattern"][name] = pattern
        table["Unique Values"][name] = str(distinct_count)
        table["Null Count"][name] = null_info

    return table


def coerced_columns(table: dict[str, dict[str, str]]) -> list[str]:
    """Return source columns whose raw type differs from the inferred type.

    These are the columns an enabled auto-coercion would convert (the same
    comparison :func:`needs_coercion` uses to populate transformations).
    Columns with no recorded raw type are never listed.
    """
    raw_row = table.get("Raw Type", {})
    inferred_row = table.get("Inferred Type", {})
    return [
        name
        for name, raw_type in raw_row.items()
        if raw_type and raw_type != inferred_row.get(name, "")
    ]


def _parse_optional_float(value: object) -> float | None:
    """Parse an editable Min/Max cell into a float, or None when blank."""
    if value is None:
        return None
    text = str(value).strip()
    if text == "":
        return None
    return float(text)


def _parse_boolean(value: object) -> bool:
    """Parse a checkbox cell into a boolean."""
    if value is None:
        return False
    text = str(value).strip().lower()
    return text in ("true", "yes", "1", "on", "\u2713", "✓")


def _parse_allowed_values(value: object) -> list[str] | None:
    """Parse a comma-separated Allowed Values cell into a list, or None when blank."""
    if value is None:
        return None
    text = str(value).strip()
    if text == "":
        return None
    parts = [part.strip() for part in text.split(",") if part.strip()]
    return parts or None


def _parse_mapping(value: object) -> dict[str, Any] | None:
    """Parse mapping input as either JSON string or line-separated key -> value pairs.
    
    Accepts:
    - JSON: {"9": null, "999": null}
    - Line-separated: "9 -> null\n999 -> null"
    Returns None if parsing fails or JSON is not an object.
    """
    if value is None:
        return None
    text = str(value).strip()
    if text == "":
        return None
    
    # Try to parse as JSON first
    try:
        import json
        mapping = json.loads(text)
        # Convert JSON null to Python None - only accept dict at top level
        if isinstance(mapping, dict):
            # Recursively convert JSON null to None
            def convert_nulls(obj: Any) -> Any:
                """Recursively map JSON null (None) leaves through dicts and lists unchanged."""
                if isinstance(obj, dict):
                    return {k: convert_nulls(v) for k, v in obj.items()}
                elif isinstance(obj, list):
                    return [convert_nulls(item) for item in obj]
                elif obj is None:  # JSON null becomes Python None
                    return None
                else:
                    return obj
            result = convert_nulls(mapping)
            # Ensure result is a dict (convert_nulls preserves dict type for dict input)
            if isinstance(result, dict):
                return result
    except (json.JSONDecodeError, TypeError):
        pass
    
    # Try to parse as line-separated key -> value pairs
    mapping = {}
    lines = text.split('\n')
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if '->' not in line:
            # Invalid format
            return None
        key, val = line.split('->', 1)
        key = key.strip().strip('"\'')
        raw_val = val.strip().strip('"\'')
        
        # Handle special values
        if raw_val.lower() in ('null', 'none', 'nan'):
            parsed_val: str | None | bool | float | int = None
        elif raw_val.lower() == 'true':
            parsed_val = True
        elif raw_val.lower() == 'false':
            parsed_val = False
        else:
            # Try to convert to number
            try:
                if '.' in raw_val:
                    parsed_val = float(raw_val)
                else:
                    parsed_val = int(raw_val)
            except ValueError:
                # Keep as string if not a number
                parsed_val = raw_val
        mapping[key] = parsed_val
    
    return mapping if mapping else None


def _format_stat(val: float | None) -> str:
    """Format a statistic value for display: int if whole number, else rounded to 2 decimals."""
    if val is None:
        return ""
    if isinstance(val, float):
        if val.is_integer():
            return str(int(val))
        # Round to 2 decimal places and strip trailing zeros
        s = f"{val:.2f}"
        if '.' in s:
            s = s.rstrip('0').rstrip('.')
        return s
    return str(val)


def _series_stat(values: pd.Series, method: str, min_count: int) -> float | None:
    """Compute a pandas statistic (``std``/``skew``/``kurt``) for display.

    Returns None when there are too few values (std needs 2 for ddof=1,
    skew 3, kurt 4 — pandas returns NaN below those) or the result is NaN.
    """
    if len(values) < min_count:
        return None
    result = getattr(values, method)()
    if pd.isna(result):
        return None
    return float(result)


_BOOLEAN_TRUE = {"true", "false", "1", "0", "yes", "no", "t", "f", "y", "n"}


def _predict_conversion_nulls(series: pd.Series, target_type: str) -> int:
    """Predict how many non-null values would become null after converting to target_type.

    Uses direct pandas coercion (same logic as the Summary Stats-before table).
    Returns 0 for unsupported target types or empty series.
    """
    if series is None or len(series) == 0 or not target_type:
        return 0
    non_null = series.dropna()
    if len(non_null) == 0:
        return 0
    try:
        if target_type in ("integer", "float"):
            coerced = pd.to_numeric(non_null, errors="coerce")
            return int(coerced.isna().sum())
        if target_type == "datetime":
            coerced = pd.to_datetime(non_null, errors="coerce", format="mixed")
            return int(coerced.isna().sum())
        if target_type == "boolean":
            str_vals = non_null.astype(str).str.strip().str.lower()
            return int((~str_vals.isin(_BOOLEAN_TRUE)).sum())
        if target_type == "string":
            return 0
    except (ValueError, TypeError):
        return 0
    return 0
