"""Transformation, Condition, and ViolationRemediation domain model.

These types make value-mutating, row-preserving cleaning explicit and
configurable. A ``Transformation`` mutates a cell while preserving the row and
may be gated by one or more ``Condition`` objects combined with AND.
``ViolationRemediation`` is the policy applied when a constraint is violated:
drop the row, or transform the offending cell.
"""

from __future__ import annotations

from dataclasses import field
from typing import Any

from pydantic import field_validator, model_validator
from pydantic.dataclasses import dataclass

CONDITION_OPERATORS = frozenset(
    {
        "is_null",
        "is_not_null",
        "==",
        "!=",
        "<",
        "<=",
        ">",
        ">=",
        "in",
        "matches_regex",
    }
)

# The legacy actions ``lowercase`` / ``uppercase`` / ``extract_regex`` are
# loadable from saved dictionary files and still run in the engine, but they
# are not UI actions: the UI vocabulary is the keys of ACTION_FORMS in
# ``ui/transformation_forms.py`` (verified against this superset by a test).
TRANSFORMATION_TYPES = frozenset(
    {
        "convert_type",
        "trim",
        "change_case",
        "drop_column",
        "drop_null",
        "fill_null",
        "round",
        "set_range",
        "regex_replace",
        "lowercase",
        "uppercase",
        "extract_regex",
        "map_values",
        "validate_regex",
        "validate_values",
    }
)

# Case modes accepted by the ``change_case`` action.
CASE_MODES = frozenset({"upper", "lower", "title", "sentence"})

# Imputation strategies accepted by the ``fill_null`` action.
FILL_STRATEGIES = frozenset({"value", "mean", "median", "mode"})

# Outlier policies for set_range transformation.
OUTLIER_POLICIES = frozenset({"clip", "null", "value"})

# Validation policies for validate_regex transformation.
VALIDATE_POLICIES = frozenset({"drop", "null", "flag", "replace"})

# Validation policies for validate_values transformation (same set).
VALIDATE_VALUES_POLICIES = frozenset({"drop", "null", "flag", "replace"})

VIOLATION_REMEDIATIONS = ("drop", "transform")

_NULLARY_CONDITION_OPERATORS = frozenset({"is_null", "is_not_null"})
_LIST_CONDITION_OPERATORS = frozenset({"in"})
_VALUE_REQUIRED_CONDITION_OPERATORS = CONDITION_OPERATORS - _NULLARY_CONDITION_OPERATORS


@dataclass
class Condition:
    """A cell-level predicate that gates whether a Transformation applies."""

    operator: str
    value: Any = None

    @field_validator("operator")
    @classmethod
    def _operator_must_be_known(cls, value: str) -> str:
        if value not in CONDITION_OPERATORS:
            raise ValueError(
                f"unknown condition operator: {value!r} "
                f"(expected one of {sorted(CONDITION_OPERATORS)})"
            )
        return value

    @model_validator(mode="after")
    def _value_must_match_operator(self) -> Condition:
        if self.operator in _NULLARY_CONDITION_OPERATORS:
            if self.value is not None:
                raise ValueError(f"condition operator {self.operator!r} takes no value")
            return self
        if self.operator in _LIST_CONDITION_OPERATORS:
            if not isinstance(self.value, (list, tuple, set)):
                raise ValueError(f"condition operator {self.operator!r} requires a list value")
            return self
        if self.value is None:
            raise ValueError(f"condition operator {self.operator!r} requires a value")
        return self


@dataclass
class Transformation:
    """A row-preserving value mutation applied to a column.

    ``conditions`` gates the transformation: it applies only when *every*
    condition evaluates true against the current cell value (AND-only
    combination in v1). An empty list means the transformation always applies.
    
    ``origin`` tracks the provenance of this transformation:
    - "" (default): user-created transformation
    - "auto_coercion": automatically populated from type detection (Plan A)
    - "auto_constraint": automatically populated from constraint validation (Plan B)
    """

    type: str
    params: dict[str, Any] = field(default_factory=dict)
    conditions: list[Condition] = field(default_factory=list)
    origin: str = ""

    @field_validator("type")
    @classmethod
    def _type_must_be_known(cls, value: str) -> str:
        if value not in TRANSFORMATION_TYPES:
            raise ValueError(
                f"unknown transformation type: {value!r} "
                f"(expected one of {sorted(TRANSFORMATION_TYPES)})"
            )
        return value

    @model_validator(mode="after")
    def _params_must_match_type(self) -> Transformation:
        if self.type == "convert_type":
            if "data_type" not in self.params:
                raise ValueError("convert_type requires a 'data_type' param")
            from datacleaner.core.data_dictionary import canonical_data_type

            self.params["data_type"] = canonical_data_type(self.params["data_type"])
        elif self.type == "change_case":
            mode = self.params.get("mode")
            if mode not in CASE_MODES:
                raise ValueError(
                    f"change_case requires a 'mode' in {sorted(CASE_MODES)} (got {mode!r})"
                )
        elif self.type == "regex_replace":
            if "pattern" not in self.params:
                raise ValueError("regex_replace requires a 'pattern' param")
            self.params.setdefault("replacement", "")
        elif self.type == "fill_null":
            strategy = self.params.get("strategy", "value")
            if strategy not in FILL_STRATEGIES:
                raise ValueError(
                    f"fill_null requires a 'strategy' in {sorted(FILL_STRATEGIES)} "
                    f"(got {strategy!r})"
                )
            self.params["strategy"] = strategy
            if strategy == "value" and "value" not in self.params:
                raise ValueError("fill_null strategy 'value' requires a 'value' param")
        elif self.type == "round":
            decimals = self.params.get("decimals", 0)
            if not isinstance(decimals, int):
                raise ValueError("round requires an integer 'decimals' param")
            self.params["decimals"] = decimals
        elif self.type == "map_values":
            mapping = self.params.get("mapping")
            if not isinstance(mapping, dict):
                raise ValueError("map_values requires a dict 'mapping' param")
        elif self.type == "extract_regex":
            if "pattern" not in self.params:
                raise ValueError("extract_regex requires a 'pattern' param")
        elif self.type == "set_range":
            if "min" not in self.params and "max" not in self.params:
                raise ValueError("set_range requires at least one of 'min' or 'max'")
            min_policy = self.params.get("min_policy", "clip")
            max_policy = self.params.get("max_policy", "clip")
            if min_policy not in OUTLIER_POLICIES:
                raise ValueError(f"set_range min_policy must be one of {sorted(OUTLIER_POLICIES)}")
            if max_policy not in OUTLIER_POLICIES:
                raise ValueError(f"set_range max_policy must be one of {sorted(OUTLIER_POLICIES)}")
            if min_policy == "value" and "min_value" not in self.params:
                raise ValueError("set_range min_policy 'value' requires a 'min_value' param")
            if max_policy == "value" and "max_value" not in self.params:
                raise ValueError("set_range max_policy 'value' requires a 'max_value' param")
        elif self.type == "validate_regex":
            if "pattern" not in self.params:
                raise ValueError("validate_regex requires a 'pattern' param")
            policy = self.params.get("on_mismatch", "flag")
            if policy not in VALIDATE_POLICIES:
                raise ValueError(f"validate_regex on_mismatch must be one of {sorted(VALIDATE_POLICIES)}")
            if policy == "replace" and "replacement" not in self.params:
                raise ValueError("validate_regex on_mismatch 'replace' requires a 'replacement' param")
        elif self.type == "validate_values":
            if "allowed" not in self.params:
                raise ValueError("validate_values requires an 'allowed' param (list of strings)")
            allowed = self.params.get("allowed")
            if not isinstance(allowed, list) or not all(isinstance(v, str) for v in allowed):
                raise ValueError("validate_values 'allowed' must be a list of strings")
            policy = self.params.get("on_mismatch", "flag")
            if policy not in VALIDATE_VALUES_POLICIES:
                raise ValueError(f"validate_values on_mismatch must be one of {sorted(VALIDATE_VALUES_POLICIES)}")
            if policy == "replace" and "replacement" not in self.params:
                raise ValueError("validate_values on_mismatch 'replace' requires a 'replacement' param")
        return self


def _normalize_conditions(
    conditions: list[Condition] | None
) -> list[Condition]:
    return list(conditions) if conditions else []


def trim_transformation(conditions: list[Condition] | None = None) -> Transformation:
    """Build a ``trim`` Transformation (strip leading/trailing whitespace)."""
    return Transformation(type="trim", params={}, conditions=_normalize_conditions(conditions))


def change_case_transformation(
    mode: str, conditions: list[Condition] | None = None
) -> Transformation:
    """Build a ``change_case`` Transformation (upper/lower/title/sentence)."""
    return Transformation(
        type="change_case", params={"mode": mode}, conditions=_normalize_conditions(conditions)
    )


def drop_column_transformation(conditions: list[Condition] | None = None) -> Transformation:
    """Build a ``drop_column`` Transformation (remove the column entirely)."""
    return Transformation(
        type="drop_column", params={}, conditions=_normalize_conditions(conditions)
    )


def drop_null_transformation(conditions: list[Condition] | None = None) -> Transformation:
    """Build a ``drop_null`` Transformation (remove rows where this column is null)."""
    return Transformation(
        type="drop_null", params={}, conditions=_normalize_conditions(conditions)
    )


def fill_null_transformation(
    value: object, conditions: list[Condition] | None = None
) -> Transformation:
    """Build a ``fill_null`` Transformation that replaces missing cells with ``value``."""
    return Transformation(
        type="fill_null",
        params={"strategy": "value", "value": value},
        conditions=_normalize_conditions(conditions),
    )


def fill_null_statistic_transformation(
    strategy: str, conditions: list[Condition] | None = None
) -> Transformation:
    """Build a ``fill_null`` Transformation imputing with mean/median/mode."""
    return Transformation(
        type="fill_null",
        params={"strategy": strategy},
        conditions=_normalize_conditions(conditions),
    )


def round_transformation(
    decimals: int = 0, conditions: list[Condition] | None = None
) -> Transformation:
    """Build a ``round`` Transformation rounding to ``decimals`` places."""
    return Transformation(
        type="round", params={"decimals": decimals}, conditions=_normalize_conditions(conditions)
    )


def regex_replace_transformation(
    pattern: str, replacement: str = "", conditions: list[Condition] | None = None
) -> Transformation:
    """Build a ``regex_replace`` Transformation (find/replace via regex)."""
    return Transformation(
        type="regex_replace",
        params={"pattern": pattern, "replacement": replacement},
        conditions=_normalize_conditions(conditions),
    )


def convert_type_transformation(
    data_type: str, conditions: list[Condition] | None = None
) -> Transformation:
    """Build a ``convert_type`` Transformation for the given canonical DataType."""
    return Transformation(
        type="convert_type",
        params={"data_type": data_type},
        conditions=list(conditions) if conditions else [],
    )


def map_values_transformation(
    mapping: dict[str, Any], conditions: list[Condition] | None = None
) -> Transformation:
    """Build a ``map_values`` Transformation for the given value mapping."""
    return Transformation(
        type="map_values",
        params={"mapping": mapping},
        conditions=list(conditions) if conditions else [],
    )


def set_range_transformation(
    minimum: float | str | None = None,
    maximum: float | str | None = None,
    min_policy: str | None = "clip",
    max_policy: str | None = "clip",
    min_value: Any = None,
    max_value: Any = None,
    conditions: list[Condition] | None = None,
) -> Transformation:
    """Build a ``set_range`` Transformation for cliping/setting outliers.

    Args:
        minimum: Lower bound (numeric or ISO datetime string).
        maximum: Upper bound (numeric or ISO datetime string).
        min_policy: How to handle values below minimum: "clip" | "null" | "value".
            None (blank UI selection) is treated as "clip".
        max_policy: How to handle values above maximum: "clip" | "null" | "value".
            None (blank UI selection) is treated as "clip".
        min_value: Replacement value when min_policy == "value".
        max_value: Replacement value when max_policy == "value".
        conditions: Optional list of Conditions to gate the transformation.
    """
    params: dict[str, Any] = {}
    # A blank policy (e.g. an unselected UI selectbox) falls back to "clip".
    min_policy = min_policy or "clip"
    max_policy = max_policy or "clip"
    # A side without a bound is unbounded: its policy/replacement never applies.
    if minimum is not None:
        params["min"] = minimum
    if maximum is not None:
        params["max"] = maximum
    if minimum is not None and min_policy != "clip":
        params["min_policy"] = min_policy
    if maximum is not None and max_policy != "clip":
        params["max_policy"] = max_policy
    if minimum is not None and min_policy == "value":
        params["min_value"] = min_value
    if maximum is not None and max_policy == "value":
        params["max_value"] = max_value
    return Transformation(
        type="set_range", params=params, conditions=list(conditions) if conditions else []
    )


def validate_regex_transformation(
    pattern: str,
    on_mismatch: str = "flag",
    replacement: str = "",
    conditions: list[Condition] | None = None,
) -> Transformation:
    """Build a ``validate_regex`` Transformation for validating values against a regex pattern.

    Args:
        pattern: Regular expression pattern that values must fully match.
        on_mismatch: How to handle values that don't match the pattern:
            - "flag": Keep the value but record a violation in audit trail (default).
            - "null": Replace non-matching values with None.
            - "drop": Mark the entire row for dropping.
            - "replace": Replace non-matching values with the replacement string.
        replacement: Replacement string when on_mismatch == "replace".
        conditions: Optional list of Conditions to gate the transformation.
    """
    params: dict[str, Any] = {"pattern": pattern, "on_mismatch": on_mismatch}
    if on_mismatch == "replace":
        params["replacement"] = replacement
    return Transformation(
        type="validate_regex", params=params, conditions=list(conditions) if conditions else []
    )


def validate_values_transformation(
    allowed: list[str],
    on_mismatch: str = "flag",
    replacement: str = "",
    conditions: list[Condition] | None = None,
) -> Transformation:
    """Build a ``validate_values`` Transformation for validating values against an allowed list.

    Args:
        allowed: List of allowed string values. Values not in this list are violations.
        on_mismatch: How to handle values that aren't in the allowed list:
            - "flag": Keep the value but record a violation in audit trail (default).
            - "null": Replace non-matching values with None.
            - "drop": Mark the entire row for dropping.
            - "replace": Replace non-matching values with the replacement string.
        replacement: Replacement string when on_mismatch == "replace".
        conditions: Optional list of Conditions to gate the transformation.
    """
    params: dict[str, Any] = {"allowed": allowed, "on_mismatch": on_mismatch}
    if on_mismatch == "replace":
        params["replacement"] = replacement
    return Transformation(
        type="validate_values", params=params, conditions=list(conditions) if conditions else []
    )


__all__ = [
    "CASE_MODES",
    "CONDITION_OPERATORS",
    "FILL_STRATEGIES",
    "OUTLIER_POLICIES",
    "TRANSFORMATION_TYPES",
    "VALIDATE_POLICIES",
    "VALIDATE_VALUES_POLICIES",
    "VIOLATION_REMEDIATIONS",
    "Condition",
    "Transformation",
    "change_case_transformation",
    "convert_type_transformation",
    "drop_column_transformation",
    "drop_null_transformation",
    "fill_null_statistic_transformation",
    "fill_null_transformation",
    "map_values_transformation",
    "regex_replace_transformation",
    "round_transformation",
    "set_range_transformation",
    "trim_transformation",
    "validate_regex_transformation",
    "validate_values_transformation",
]
