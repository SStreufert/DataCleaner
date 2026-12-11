"""PipelineStep base class, built-in steps, and audit-trail schema."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, NotRequired, TypedDict

import pandas as pd

from datacleaner.core.constants import MISSING_PLACEHOLDERS
from datacleaner.core.data_dictionary import (
    ColumnProfile,
    Condition,
    DataDictionary,
    Transformation,
)
from datacleaner.core.execution import EngineAdapter

CleanedData = pd.DataFrame


class AuditTrailRow(TypedDict):
    """Single row in the audit trail, representing what happened to one input row at one step."""
    input_row_index: int
    step: str
    action: str
    column: str
    original_value: Any
    new_value: Any
    reason: str
    # The transformation/remediation identity that produced this change, e.g.
    # "lowercase", "convert_type", "remediate:min_value". None for non-transform
    # actions (renamed, edited, dropped, kept).
    transformation: str | None


# The audit entry's field names, in order. Single source for the schema's
# serialized shape (e.g. the audit trail's CSV export header).
AUDIT_ENTRY_FIELDS: tuple[str, ...] = (
    "input_row_index",
    "step",
    "action",
    "column",
    "original_value",
    "new_value",
    "reason",
    "transformation",
)


class AuditTrailAggregate(TypedDict):
    """Aggregated audit record: per (column, transformation) change counts + samples."""
    column: str
    transformation: str
    step: str
    action: str
    count: int
    samples: list[dict[str, Any]]
    reason: str


class AuditTrail(TypedDict):
    """Complete audit trail for a pipeline run.

    Always carries the per-cell ``entries`` (verbose mode). When the audit is
    requested non-verbosely, an ``aggregated`` summary is added alongside.
    """
    entries: list[AuditTrailRow]
    aggregated: NotRequired[list[AuditTrailAggregate]]
    # Run provenance stamped by the app when results are generated; serialized
    # as the first ("metadata") section of the exported audit trail file.
    metadata: NotRequired[Mapping[str, Any]]


def aggregate_audit_trail(
    entries: list[AuditTrailRow], max_samples: int = 5
) -> list[AuditTrailAggregate]:
    """Aggregate per-cell audit entries into per (column, transformation) summaries.

    Each returned record groups the changed cells (``action == "transformed"``) that
    share a column and transformation identity, reporting the count of changed cells
    and up to ``max_samples`` before/after sample pairs. This keeps the AuditFile
    reproducible without exploding at scale for large datasets.
    """
    groups: dict[tuple[str, str], AuditTrailAggregate] = {}
    for entry in entries:
        if entry["action"] != "transformed":
            continue
        identity = entry["transformation"] or entry["action"]
        key = (entry["column"], identity)
        group = groups.get(key)
        if group is None:
            new_group: AuditTrailAggregate = {
                "column": entry["column"],
                "transformation": identity,
                "step": entry["step"],
                "action": "transformed",
                "count": 0,
                "samples": [],
                "reason": entry["reason"],
            }
            groups[key] = new_group
            group = new_group
        group["count"] += 1
        if len(group["samples"]) < max_samples:
            group["samples"].append(
                {"original": entry["original_value"], "new": entry["new_value"]}
            )
    return list(groups.values())


def _values_differ(original: Any, converted: Any) -> bool:
    """Return True when two values differ, treating missing values as equal."""
    if pd.isna(original) and pd.isna(converted):
        return False
    try:
        return bool(original != converted)
    except (TypeError, ValueError):
        return True


def _cell_changed(original: Any, new: Any) -> bool:
    """Return True when a cell's value changed, comparing missing-aware and NA-safe.

    A change is recorded when at least one side is non-missing and the values differ.
    This avoids the ``boolean value of NA is ambiguous`` error raised by directly
    comparing a ``pd.NA`` with another value inside a boolean expression.
    """
    orig_missing = _cell_is_missing(original)
    new_missing = _cell_is_missing(new)
    if orig_missing and new_missing:
        return False
    if orig_missing or new_missing:
        return True
    try:
        return bool(original != new)
    except (TypeError, ValueError):
        return True


def _changed_mask(
    original: pd.Series, new: pd.Series, engine: EngineAdapter
) -> pd.Series:
    """Return a boolean mask of positions where ``original`` and ``new`` differ.

    Missing-aware and NA-safe: cells where both sides are missing count as
    unchanged, while any missing-vs-present pair counts as changed. Vectorized
    to avoid per-row Python iteration when only a small fraction of values
    actually changed.
    """
    orig_missing = engine.is_missing(original)
    new_missing = engine.is_missing(new)
    both_missing = orig_missing & new_missing
    xor_missing = orig_missing ^ new_missing
    try:
        diff = original != new
    except (TypeError, ValueError):
        diff = pd.Series(True, index=original.index)
    diff = diff.fillna(False)
    changed = diff | xor_missing
    changed = changed & ~both_missing
    return changed.astype(bool)


class PipelineStep(ABC):
    """Base class for a single cleaning step applied to a DataFrame."""

    name: str = "pipeline_step"

    def __init__(self) -> None:
        self.params: dict[str, Any] = {}
        self.audit_entries: list[AuditTrailRow] = []
        self.warnings: list[dict[str, Any]] = []

    @abstractmethod
    def apply(
        self, df: pd.DataFrame, dictionary: DataDictionary, engine: EngineAdapter
    ) -> pd.DataFrame:
        """Apply the step, returning a new DataFrame.

        ``engine`` is the pipeline's chosen EngineAdapter (pandas by default);
        steps use its primitives instead of any module-level global.
        """

    def _record_audit(
        self,
        input_row_index: int,
        action: str,
        column: str,
        original_value: Any,
        new_value: Any,
        reason: str,
        transformation: str | None = None,
    ) -> None:
        """Record an audit trail entry for a single row."""
        self.audit_entries.append(
            {
                "input_row_index": input_row_index,
                "step": self.name,
                "action": action,
                "column": column,
                "original_value": original_value,
                "new_value": new_value,
                "reason": reason,
                "transformation": transformation,
            }
        )


class StandardizedColumnName(PipelineStep):
    """Rename columns to their standardized names, re-keying the DataDictionary alongside."""

    name = "standardize_column_names"

    def apply(
        self, df: pd.DataFrame, dictionary: DataDictionary, engine: EngineAdapter
    ) -> pd.DataFrame:
        """Rename columns to their standardized names, resolving name collisions."""
        self.audit_entries = []
        rename_map = {}
        # First pass: collect all desired standardizations
        for column in df.columns:
            source = str(column)
            profile = dictionary.get_profile_for_column(source)
            if profile is None or not profile.standardized_name:
                continue
            standardized = profile.standardized_name
            if standardized != source:
                rename_map[source] = standardized

        # Handle conflicts: ensure all target names are unique
        if rename_map:
            used_names = set()
            final_rename_map = {}
            
            for source, target in rename_map.items():
                unique_target = target
                # If this target name has already been used, find a unique variant
                counter = 1
                while unique_target in used_names:
                    unique_target = f"{target}_{counter}"
                    counter += 1
                final_rename_map[source] = unique_target
                used_names.add(unique_target)
            rename_map = final_rename_map

        renamed = df.rename(columns=rename_map)

        # Record a single audit entry per renamed column (header-level change)
        for source, target in rename_map.items():
            self._record_audit(
                input_row_index=-1,
                action="renamed",
                column=source,
                original_value=source,
                new_value=target,
                reason="Column renamed to standardized name",
            )

        return renamed


def description_edits(
    dictionary: DataDictionary, baseline: dict[str, str] | None
) -> list[dict[str, str]]:
    """Return one record per description added or edited relative to ``baseline``.

    Each record carries ``column``, ``original`` (the baseline description) and
    ``new`` (the current description), so the net change per column is reported
    regardless of how many intermediate edits happened. A ``None`` baseline
    means no snapshot is known, so nothing is reported.
    """
    if baseline is None:
        return []
    edits: list[dict[str, str]] = []
    for name, profile in dictionary.profiles.items():
        original = baseline.get(name, "")
        new = profile.description
        if new != original:
            edits.append({"column": name, "original": original, "new": new})
    return edits


class EditDescriptions(PipelineStep):
    """Flag description additions/edits as metadata-level transformations.

    Descriptions live on the DataDictionary and never touch the data, so the
    step returns the DataFrame unchanged; it only records one header-level
    audit entry per column whose description differs from the baseline
    snapshot (captured when the dictionary was profiled or loaded). This
    mirrors ``StandardizedColumnName``: an entry with ``original_value`` and
    ``new_value`` in the audit trail, and a bare step name in the report's
    transformations list when any edit happened.
    """

    name = "edit_descriptions"

    def __init__(self, baseline: dict[str, str] | None = None) -> None:
        super().__init__()
        self.baseline = baseline

    def apply(
        self, df: pd.DataFrame, dictionary: DataDictionary, engine: EngineAdapter
    ) -> pd.DataFrame:
        """Record audit entries for added/edited descriptions; return df unchanged."""
        self.audit_entries = []
        edits = description_edits(dictionary, self.baseline)
        for edit in edits:
            self._record_audit(
                input_row_index=-1,
                action="edited",
                column=edit["column"],
                original_value=edit["original"],
                new_value=edit["new"],
                reason="Description added" if not edit["original"] else "Description edited",
            )
        self.params = {"description_edits": edits}
        return df


class TypeConversion(PipelineStep):
    """Convert each column to its profile's target DataType."""

    name = "convert_types"

    def apply(
        self, df: pd.DataFrame, dictionary: DataDictionary, engine: EngineAdapter
    ) -> pd.DataFrame:
        """Convert each profiled column to its target type, auditing changed cells."""
        self.audit_entries = []
        converted = df.copy()
        for column in converted.columns:
            profile = dictionary.get_profile_for_column(str(column))
            if profile is None or not profile.data_type:
                continue
            original_series = converted[column].copy()
            converted[column] = engine.convert_column(
                converted[column], profile.data_type
            )
            # Vectorized change detection: only record rows that actually changed.
            changed_mask = _changed_mask(original_series, converted[column], engine)
            for idx in original_series.index[changed_mask]:
                orig_val = original_series.at[idx]
                new_val = converted.at[idx, column]
                self._record_audit(
                    input_row_index=int(idx),
                    action="transformed",
                    column=column,
                    original_value=orig_val,
                    new_value=new_val,
                    reason=f"Converted to {profile.data_type}",
                    transformation="convert_type",
                )
        return converted


class Duplicate(PipelineStep):
    """Drop duplicate rows based on all columns."""

    name = "drop_duplicates"

    def apply(
        self, df: pd.DataFrame, dictionary: DataDictionary, engine: EngineAdapter
    ) -> pd.DataFrame:
        """Drop exact duplicate rows, auditing each dropped input row."""
        self.audit_entries = []
        dropped_indices = df.index[df.duplicated()].tolist()

        # Record audit entries for dropped duplicates only; the audit trail is
        # also where the report reads dropped rows from, so no indices are
        # mirrored into ``params``.
        for idx in dropped_indices:
            self._record_audit(
                input_row_index=int(idx),
                action="dropped",
                column="",
                original_value=None,
                new_value=None,
                reason="Duplicate row",
            )

        return df.drop_duplicates()


def _cell_is_null(value: Any) -> bool:
    """Return True for a real null (None/NaN/NA/NaT), but not for placeholders."""
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _cell_is_missing(value: Any) -> bool:
    """Return True when a single cell value is null or a missing placeholder."""
    return _cell_is_null(value) or (
        isinstance(value, str) and value.strip() in MISSING_PLACEHOLDERS
    )


def _compare_values(operator: str, left: Any, right: Any) -> bool:
    """Apply a comparison operator between two cell values, returning False on type errors."""
    try:
        if operator == "==":
            return bool(left == right)
        if operator == "!=":
            return bool(left != right)
        if operator == "<":
            return bool(left < right)
        if operator == "<=":
            return bool(left <= right)
        if operator == ">":
            return bool(left > right)
        if operator == ">=":
            return bool(left >= right)
    except TypeError:
        return False
    return False


def evaluate_condition(condition: Condition, value: Any) -> bool:
    """Evaluate a single cell-level Condition against a cell value."""
    operator = condition.operator
    if operator == "is_null":
        return _cell_is_missing(value)
    if operator == "is_not_null":
        return not _cell_is_missing(value)
    if operator == "matches_regex":
        return re.fullmatch(str(value).strip(), str(condition.value)) is not None
    if operator == "in":
        return value in condition.value
    return _compare_values(operator, value, condition.value)


def evaluate_conditions(conditions: list[Condition], value: Any) -> bool:
    """Evaluate a list of Conditions with AND (all must hold). An empty list passes."""
    return all(evaluate_condition(condition, value) for condition in conditions)


def _apply_set_range_cell(value: Any, params: dict[str, Any]) -> Any:
    """Apply set_range transformation to a single cell value."""
    if _cell_is_missing(value):
        return value

    min_bound = params.get("min")
    max_bound = params.get("max")
    min_policy = params.get("min_policy", "clip")
    max_policy = params.get("max_policy", "clip")
    min_value = params.get("min_value")
    max_value = params.get("max_value")

    # Try to parse as datetime first (ISO format), then as numeric
    def parse_bound(bound: Any) -> Any:
        """Parse a set_range bound as a float or Timestamp, returning it unchanged otherwise."""
        if bound is None:
            return None
        if isinstance(bound, (int, float)):
            return float(bound)
        if isinstance(bound, str):
            # Try datetime
            try:
                return pd.Timestamp(bound)
            except (ValueError, TypeError):
                pass
            # Try numeric
            try:
                return float(bound)
            except (ValueError, TypeError):
                pass
        return bound

    min_parsed = parse_bound(min_bound)
    max_parsed = parse_bound(max_bound)

    # Parse value similarly for comparison
    def parse_value(val: Any) -> Any:
        """Parse value to match bound type for comparison."""
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, str):
            # Try datetime first
            try:
                return pd.Timestamp(val)
            except (ValueError, TypeError):
                pass
            # Try numeric
            try:
                return float(val)
            except (ValueError, TypeError):
                pass
        return val

    val_parsed = parse_value(value)

    # Compare value against bounds
    def compare(val: Any, bound: Any) -> int:
        """Return -1 if val < bound, 0 if equal, 1 if val > bound."""
        try:
            if val < bound:
                return -1
            if val > bound:
                return 1
            return 0
        except TypeError:
            return 0

    # Check lower bound
    if min_parsed is not None:
        cmp = compare(val_parsed, min_parsed)
        if cmp < 0:  # value < min
            if min_policy == "clip":
                return min_parsed
            elif min_policy == "null":
                return None
            elif min_policy == "value":
                return min_value

    # Check upper bound
    if max_parsed is not None:
        cmp = compare(val_parsed, max_parsed)
        if cmp > 0:  # value > max
            if max_policy == "clip":
                return max_parsed
            elif max_policy == "null":
                return None
            elif max_policy == "value":
                return max_value

    return value


@dataclass(frozen=True)
class CellOutcome:
    """What applying one Transformation to one cell produced.

    A Transformation's per-cell semantics are exactly three things: a value
    (possibly unchanged, possibly null), or a dropped row. ``violation`` carries
    the audit reason when a constraint was breached, ``drop`` the reason when
    the row must go. A ``drop`` policy sets both: it records the violation it
    is enforcing, then removes the row.
    """

    value: Any
    violation: str | None = None
    drop: str | None = None


@dataclass(frozen=True)
class _PendingDrop:
    """A row the dispatcher removed, held until ``apply`` drops rows once."""

    index: int
    column: str
    value: Any
    reason: str
    transformation: str


def _dispatch_validate(kind: str, params: dict[str, Any], value: Any) -> CellOutcome:
    """Resolve one ``validate_*`` cell: missing values pass, the rest are checked."""
    if _cell_is_missing(value):
        return CellOutcome(value)
    policy = params.get("on_mismatch", "flag")
    if kind == "validate_regex":
        pattern = str(params.get("pattern", ""))
        if re.fullmatch(pattern, str(value)):
            return CellOutcome(value)
        reason = f"validate_regex violation (pattern={pattern!r}, policy={policy})"
    else:
        allowed = params.get("allowed", [])
        if str(value).strip() in allowed:
            return CellOutcome(value)
        preview = ", ".join(repr(v) for v in allowed[:3])
        if len(allowed) > 3:
            preview += ", ..."
        reason = f"validate_values violation (allowed=[{preview}], policy={policy})"
    if policy == "null":
        return CellOutcome(None, violation=reason)
    if policy == "replace":
        return CellOutcome(params.get("replacement", ""), violation=reason)
    if policy == "drop":
        return CellOutcome(value, violation=reason, drop=reason)
    # "flag" — keep the value, record the breach.
    return CellOutcome(value, violation=reason)


def _dispatch_cell(transform: Transformation, value: Any) -> CellOutcome:
    """Apply one Transformation to one cell — the single home of cell semantics.

    Every cell-local rule lives here, so a rule is defined exactly once no
    matter how the column is walked. Column-scoped work (``convert_type``,
    ``fill_null``'s mean/median/mode) needs the whole column and is resolved
    by ``TransformationStep`` before this is reached.
    """
    kind = transform.type
    params = transform.params

    if kind == "drop_null":
        if _cell_is_missing(value):
            return CellOutcome(value, drop="Missing value")
        return CellOutcome(value)

    if kind in ("validate_regex", "validate_values"):
        return _dispatch_validate(kind, params, value)

    if kind == "fill_null":
        # Only the constant strategy is cell-local; a statistic needs the column.
        if params.get("strategy", "value") == "value" and _cell_is_missing(value):
            return CellOutcome(params.get("value"))
        return CellOutcome(value)

    if kind == "map_values":
        # Sentinels are what map_values exists to rewrite, so it is the one rule
        # that runs on missing placeholders. Real nulls are never stringified,
        # so they can never match a mapping key.
        if _cell_is_null(value):
            return CellOutcome(value)
        mapping = params.get("mapping", {})
        key = str(value).strip()
        return CellOutcome(mapping.get(key, value))

    # Every other rule leaves missing cells alone: nulls and placeholders are
    # not text to be trimmed, cased or re-extracted.
    if _cell_is_missing(value):
        return CellOutcome(value)

    if kind == "trim":
        return CellOutcome(str(value).strip())
    if kind == "lowercase":
        return CellOutcome(str(value).lower())
    if kind == "uppercase":
        return CellOutcome(str(value).upper())
    if kind == "change_case":
        text = str(value)
        mode = params.get("mode", "lower")
        if mode == "upper":
            return CellOutcome(text.upper())
        if mode == "title":
            return CellOutcome(text.title())
        if mode == "sentence":
            return CellOutcome(text.capitalize())
        if mode == "lower":
            return CellOutcome(text.lower())
        return CellOutcome(text)
    if kind == "round":
        return CellOutcome(round(float(value), int(params.get("decimals", 0))))
    if kind == "clip":
        numeric = float(value)
        low = params.get("min")
        high = params.get("max")
        if low is not None:
            numeric = max(float(low), numeric)
        if high is not None:
            numeric = min(float(high), numeric)
        return CellOutcome(numeric)
    if kind == "set_range":
        return CellOutcome(_apply_set_range_cell(value, params))
    if kind == "regex_replace":
        return CellOutcome(re.sub(str(params["pattern"]), str(params.get("replacement", "")), str(value)))
    if kind == "extract_regex":
        match = re.search(str(params["pattern"]), str(value))
        if not match:
            return CellOutcome(value)
        return CellOutcome(match.group(1) if match.groups() else match.group(0))
    return CellOutcome(value)


def _compute_fill_statistic(
    series: pd.Series, strategy: str, engine: EngineAdapter
) -> Any:
    """Compute the imputation value for ``fill_null`` over the current column.

    Returns ``None`` when no non-missing value can support the statistic (e.g.
    an all-missing column or a non-numeric column for mean/median), signalling
    the caller to keep original values and emit a warning instead.
    """
    present = series[~engine.is_missing(series)]
    if present.empty:
        return None
    if strategy == "mode":
        mode_values = present.mode()
        if mode_values.empty:
            return None
        return mode_values.iloc[0]
    numeric = pd.to_numeric(present, errors="coerce")
    if numeric.isna().all():
        return None
    if strategy == "mean":
        result = float(numeric.mean())
        return int(result) if series.dtype.kind in ("i", "u") and result == int(result) else result
    if strategy == "median":
        result = float(numeric.median())
        return int(result) if series.dtype.kind in ("i", "u") and result == int(result) else result
    return None


def _restore_dtype(transformed: pd.Series, dtype: Any) -> pd.Series | None:
    """Cast transformed values back to the original column ``dtype``.

    Categorical dtypes whose categories no longer contain the transformed
    values are rebuilt with the union of the old and new categories: casting
    out-of-category values against the original dtype is deprecated
    (Pandas4Warning, raises in pandas 4) and on pandas 3 it silently produced
    all-NaN columns. Returns ``None`` when the values cannot be represented in
    ``dtype`` at all, letting the caller fall back to the transformed values.
    """
    target = dtype
    try:
        if isinstance(dtype, pd.CategoricalDtype):
            new_categories = pd.Categorical(transformed).categories
            if not new_categories.difference(dtype.categories).empty:
                target = pd.CategoricalDtype(
                    dtype.categories.union(new_categories), ordered=dtype.ordered
                )
        return transformed.astype(target)
    except (ValueError, TypeError):
        return None


class TransformationStep(PipelineStep):
    """Apply each column's ordered transformations cell-by-cell, honoring Conditions."""

    name = "apply_transformations"

    def __init__(self) -> None:
        super().__init__()
        # Rows a cell-level rule decided to remove, keyed by input row index
        # and flushed once at the end of ``apply``.
        self._pending_drops: dict[int, _PendingDrop] = {}

    def record(
        self,
        row_index: int,
        action: str,
        column: str,
        original_value: Any,
        new_value: Any,
        reason: str,
        transformation: str | None = None,
    ) -> None:
        """AuditRecorder protocol implementation."""
        self._record_audit(
            input_row_index=row_index,
            action=action,
            column=column,
            original_value=original_value,
            new_value=new_value,
            reason=reason,
            transformation=transformation,
        )

    def warn(
        self,
        column: str,
        row_index: int,
        transformation: str,
        original_value: Any,
        reason: str,
    ) -> None:
        """AuditRecorder protocol implementation."""
        self.warnings.append(
            {
                "column": column,
                "row_index": row_index,
                "transformation": transformation,
                "original_value": original_value,
                "reason": reason,
            }
        )

    def apply(
        self, df: pd.DataFrame, dictionary: DataDictionary, engine: EngineAdapter
    ) -> pd.DataFrame:
        """Transform every profiled column, then drop the collected rows once.

        One pass walks each column's transformations in authored order and
        dispatches every cell through ``_dispatch_cell``, recording its audit
        entry and collecting any drop decision. Only once every column has
        been fully transformed are the collected rows removed, in a single
        drop, so a rule never sees a half-transformed frame.
        """
        self.audit_entries = []
        self.warnings = []
        self.params = {}
        self._pending_drops = {}
        result = df.copy()

        # Audit entries are keyed by the dictionary's source column name. When
        # the StandardizedColumnName step ran first, the DataFrame columns
        # carry standardized names, so map them back: every audit consumer
        # (impact stats, unified matrix, per-column panels, report warnings)
        # keys on source names, like the renamed/edited entries already do.
        source_names: dict[str, str] = {}
        for column in result.columns:
            profile = dictionary.get_profile_for_column(str(column))
            if profile is not None:
                source_names[str(column)] = profile.source_name

        # Columns that author drop_null, collected from the configuration.
        drop_null_columns: list[str] = []

        for column in list(result.columns):
            profile = dictionary.get_profile_for_column(str(column))
            if profile is None:
                continue
            drop_tf = next(
                (t for t in profile.transformations if t.type == "drop_column"), None
            )
            if drop_tf is not None:
                column_dropped = True
                if drop_tf.conditions:
                    # A gated drop_column only drops when every cell satisfies its
                    # AND-combined conditions; otherwise the column is kept untouched.
                    column_dropped = all(
                        evaluate_conditions(drop_tf.conditions, value)
                        for value in result[column]
                    )
                if column_dropped:
                    self._record_audit(
                        input_row_index=-1,
                        action="transformed",
                        column=source_names.get(column, column),
                        original_value="(present)",
                        new_value=None,
                        reason="Column dropped",
                        transformation="drop_column",
                    )
                    result = result.drop(columns=[column])
                    continue
            series = result[column]
            has_convert_transform = any(
                t.type == "convert_type" for t in profile.transformations
            )
            # Preserve the legacy implicit conversion: convert columns whose profile
            # declares a data_type but have no explicit convert_type transformation.
            if profile.data_type and not has_convert_transform:
                series = engine.convert_column(series, profile.data_type)
            if not profile.transformations:
                result[column] = series
                continue
            if any(t.type == "drop_null" for t in profile.transformations):
                drop_null_columns.append(str(column))
            for transform in profile.transformations:
                series = self._apply_series_transform(
                    series, transform, source_names.get(column, column), profile, engine
                )
            result[column] = series
        
        if drop_null_columns:
            # Config-derived, not data-derived: Report.generate renders this
            # step as "drop_missing_values" whenever drop_null is authored.
            self.params["drop_null_columns"] = drop_null_columns

        # Drop the collected rows once, after every column has been fully
        # transformed, so no rule ever sees a half-transformed frame.
        if self._pending_drops:
            for pending in self._pending_drops.values():
                self._record_audit(
                    input_row_index=pending.index,
                    action="dropped",
                    column=pending.column,
                    original_value=pending.value,
                    new_value=None,
                    reason=pending.reason,
                    transformation=pending.transformation,
                )
            drop_labels = result.index[result.index.isin(list(self._pending_drops))].tolist()
            result = result.drop(index=drop_labels)

        return result

    def _apply_series_transform(
        self,
        series: pd.Series,
        transform: Transformation,
        column: str,
        profile: ColumnProfile,
        engine: EngineAdapter,
        *,
        preserve_dtype: bool = False,
    ) -> pd.Series:
        """Apply one Transformation to a column: dispatch cells, record audit, collect drops.

        Column-scoped rules (``convert_type``, ``fill_null``'s mean/median/mode)
        are resolved here because they need the whole column; every cell-local
        rule is dispatched through ``_dispatch_cell``, so a rule's semantics
        exist exactly once no matter how the column is walked. Each cell's
        audit entry is recorded from its ``CellOutcome``, and any drop decision
        is collected on the step for a single drop at the end of ``apply``.
        """
        if transform.type == "convert_type":
            data_type = transform.params["data_type"]
            converted = engine.convert_column(series, data_type)
            for idx, value in series.items():
                new_value = converted.at[idx]
                if _values_differ(value, new_value):
                    self._record_audit(
                        input_row_index=int(idx),  # type: ignore[call-overload]
                        action="transformed",
                        column=column,
                        original_value=value,
                        new_value=new_value,
                        reason=f"Converted to {data_type}",
                        transformation="convert_type",
                    )
            return converted

        if transform.type == "fill_null":
            strategy = transform.params.get("strategy", "value")
            if strategy in ("mean", "median", "mode"):
                statistic = _compute_fill_statistic(series, strategy, engine)
                if statistic is None:
                    self.warnings.append(
                        {
                            "column": column,
                            "row_index": -1,
                            "transformation": "fill_null",
                            "original_value": None,
                            "reason": f"fill_null strategy {strategy!r} has no computable value",
                        }
                    )
                    return series
                return self._apply_fill_statistic(
                    series, transform, column, strategy, statistic, engine
                )

        # String-like transformations and the cell-wise set_range keep the
        # column's existing dtype instead of widening to object; everything
        # else falls back to the original dtype only when it still fits.
        dtype_preserving_transforms = {
            "change_case", "lowercase", "uppercase", "trim", "regex_replace",
            "extract_regex", "map_values", "fill_null"
        }
        dtype_restorable_unsafe = {"set_range"}
        if preserve_dtype is False:  # Only override if not explicitly set
            preserve_dtype = (
                transform.type in dtype_preserving_transforms and
                transform.type != "fill_null" or  # fill_null handled separately
                (transform.type == "fill_null" and transform.params.get("strategy", "value") == "value")
            )

        new_values: list[object] = []
        changed = False
        for idx, value in series.items():
            if transform.conditions and not evaluate_conditions(transform.conditions, value):
                new_values.append(value)
                continue
            try:
                outcome = _dispatch_cell(transform, value)
            except Exception as exc:  # noqa: BLE001 - keep original value, record a warning
                new_values.append(value)
                self.warnings.append(
                    {
                        "column": column,
                        "row_index": int(idx),  # type: ignore[call-overload]
                        "transformation": transform.type,
                        "original_value": value,
                        "reason": str(exc),
                    }
                )
                continue
            if outcome.drop is not None:
                row_index = int(idx)  # type: ignore[call-overload]
                # First reason wins: the row is removed once, by the rule that
                # reached it first. The actual drop happens in ``apply``.
                self._pending_drops.setdefault(
                    row_index,
                    _PendingDrop(
                        index=row_index,
                        column=column,
                        value=value,
                        reason=outcome.drop,
                        transformation=transform.type,
                    ),
                )
            value_changed = _cell_changed(value, outcome.value)
            if outcome.violation is not None:
                # The rule recorded the breach, whether or not it also moved
                # the value (flag and drop keep it, null and replace replace it).
                self._record_audit(
                    input_row_index=int(idx),  # type: ignore[call-overload]
                    action="transformed",
                    column=column,
                    original_value=value,
                    new_value=outcome.value,
                    reason=outcome.violation,
                    transformation=transform.type,
                )
            elif value_changed:
                self._record_audit(
                    input_row_index=int(idx),  # type: ignore[call-overload]
                    action="transformed",
                    column=column,
                    original_value=value,
                    new_value=outcome.value,
                    reason=f"Applied {transform.type}",
                    transformation=transform.type,
                )
            changed = changed or value_changed
            new_values.append(outcome.value)

        if not changed:
            # Nothing moved: hand back the original column so its dtype survives.
            return series
        if preserve_dtype or transform.type in dtype_restorable_unsafe:
            restored = _restore_dtype(pd.Series(new_values, index=series.index), series.dtype)
            if restored is not None:
                return restored
        return pd.Series(new_values, index=series.index, dtype=object)

    def _apply_fill_statistic(
        self,
        series: pd.Series,
        transform: Transformation,
        column: str,
        strategy: str,
        statistic: Any,
        engine: EngineAdapter,
    ) -> pd.Series:
        """Fill missing cells in ``series`` with ``statistic`` and audit each change.

        The resolved statistic is recorded against every changed cell so the
        imputation is reproducible and transparent in the audit trail. The
        column's declared type is never rewritten here: a fractional mean on an
        integer column is audited as a promotion, but the dictionary is the
        user's to edit.
        """
        # Vectorized version - handle missing values in bulk
        # Create mask of missing values
        missing_mask = engine.is_missing(series)
        if not missing_mask.any():
            return series
            
        # Fill missing values with statistic, handling dtype promotion for integer columns
        filled = series.copy()
        # Check if we need to promote integer dtype to accommodate float statistic
        if series.dtype.kind in ("i", "u") and isinstance(statistic, float) and statistic != int(statistic):
            # Record type conversion for audit trail
            self._record_audit(
                input_row_index=-1,
                action="transformed",
                column=column,
                original_value=None,
                new_value=None,
                reason=f"Column type promoted from {series.dtype} to float64 due to fractional {strategy}",
                transformation="convert_type",
            )
            # Convert series to float64 to accept the float statistic
            filled = filled.astype("float64")
        
        filled[missing_mask] = statistic
        
        # Record audit for each filled position (only if there are conditions or we want to track all changes)
        if not transform.conditions:
            # No conditions - record all filled positions
            filled_indices = series.index[missing_mask]
            for idx in filled_indices:
                self._record_audit(
                    input_row_index=int(idx),
                    action="transformed",
                    column=column,
                    original_value=series.at[idx],
                    new_value=statistic,
                    reason=f"Applied fill_null (strategy={strategy}, value={statistic!r})",
                    transformation="fill_null",
                )
        else:
            # Has conditions - need to check each missing value against conditions
            filled_indices = series.index[missing_mask]
            for idx in filled_indices:
                value = series.at[idx]
                if transform.conditions and evaluate_conditions(transform.conditions, value):
                    self._record_audit(
                        input_row_index=int(idx),
                        action="transformed",
                        column=column,
                        original_value=value,
                        new_value=statistic,
                        reason=f"Applied fill_null (strategy={strategy}, value={statistic!r})",
                        transformation="fill_null",
                    )
            
        
            
        return filled


# Audit-trail schema
class AuditTrailEntry(TypedDict):
    """Single entry in the audit trail, representing a pipeline step execution."""
    step: str
    params: dict[str, Any]


__all__ = [
    "AuditTrail",
    "AuditTrailAggregate",
    "AuditTrailEntry",
    "AuditTrailRow",
    "CleanedData",
    "Condition",
    "Duplicate",
    "PipelineStep",
    "StandardizedColumnName",
    "Transformation",
    "TransformationStep",
    "TypeConversion",
    "_cell_is_missing",
    "_compare_values",
    "_dispatch_cell",
    "aggregate_audit_trail",
    "evaluate_condition",
    "evaluate_conditions",
]
