"""One declarative table describing every transformation action the UI can build.

``ACTION_FORMS`` is the single vocabulary list behind the add, edit, bulk, and
describe transformation forms: one row per action holding its dropdown label,
its parameter widgets (names, kinds, defaults, conditional display), and the
build / seed / describe logic. The form paths in ``panels.py`` and the
callbacks in ``transforms_ui.py`` read from this table through the machinery
below instead of repeating a 12-branch chain each.

Widget keys keep their historical names even where they differ from the model's
parameter names (e.g. ``vr_pattern`` ↔ ``pattern``); the alias is declared
exactly once, in the ``Param.key`` field, and is exercised by the build∘seed
round-trip test in ``tests/test_transformation_forms.py``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pandas as pd
import streamlit as st

from datacleaner.core.data_dictionary import CANONICAL_TYPES, ColumnProfile
from datacleaner.core.suggestions import suggest_allowed_values
from datacleaner.core.transformations import (
    VALIDATE_POLICIES,
    VALIDATE_VALUES_POLICIES,
    Transformation,
    change_case_transformation,
    convert_type_transformation,
    drop_column_transformation,
    drop_null_transformation,
    fill_null_statistic_transformation,
    fill_null_transformation,
    regex_replace_transformation,
    round_transformation,
    set_range_transformation,
    trim_transformation,
    validate_regex_transformation,
    validate_values_transformation,
)
from datacleaner.ui.dictionary_views import _parse_mapping, _predict_conversion_nulls
from datacleaner.ui.session import current


class BuildError(Exception):
    """A transformation could not be built from its form values.

    Raised by an action's ``build`` hook with a specific, user-facing message
    (set_range's missing-bounds warning); ``build_from_params`` shows it as a
    warning and returns ``None``.
    """


# Sorted() puts "drop" first, but the safe default for validation policies is
# "flag" (keep the value, record a violation); the select rows default to it.
VALIDATE_POLICY_OPTIONS = tuple(sorted(VALIDATE_POLICIES))
VALIDATE_VALUES_POLICY_OPTIONS = tuple(sorted(VALIDATE_VALUES_POLICIES))
# UI order for the outlier policies (render_outlier_policy_select passes these
# explicitly; the select itself is blank-by-default via index=None).
OUTLIER_POLICY_OPTIONS = ("clip", "null", "value")


def _no_build(values: dict[str, Any]) -> Transformation | None:
    return None


def _no_seed(params: dict[str, Any], prefix: str, suffix: str, col: str | None) -> None:
    return


@dataclass(frozen=True)
class Param:
    """One parameter widget of an action's form.

    ``param`` is the Transformation.params key; ``key`` is the widget-key
    fragment (they may differ — the alias lives here, once). ``default`` is
    both the widget default and the value used when the widget key is absent.
    """

    param: str
    key: str
    label: str
    kind: str  # "text" | "textarea" | "select"
    options: tuple[str, ...] = ()
    default: Any = ""
    help: str | None = None
    # (param, value): render this widget only while another parameter equals value.
    show_when: tuple[str, str] | None = None
    # (col, values): captions rendered right under this widget (add form only).
    after_render: Callable[[str, dict[str, Any]], None] | None = None
    # This key is written by ``apply_initial_seed`` in the same run that renders
    # the widget (add path). Streamlit logs a state-duplication warning when a
    # widget declaring an explicit default is also API-assigned, so these render
    # without one (first option) and the seeded value wins when present. The
    # pre-table forms did the same: convert_type's target selectbox had no index.
    no_explicit_default: bool = False


@dataclass(frozen=True)
class ActionForm:
    """One action's form: label, parameter widgets, and build/seed/describe hooks.

    ``build`` receives the form values keyed by param name and returns the
    Transformation (or ``None`` for an unparseable mapping). ``seed`` writes a
    saved transformation's params back into the widget keys. ``describe`` turns
    params into the row label. The add-form-only hooks — ``initial_seed``
    (data-driven prefill) and ``add_preview`` (live previews) — receive the
    column name, its profile, and the current param values. ``render``
    replaces the generated widgets entirely (set_range's bound-disabled policy
    selects) and is shared by all three forms; ``blurb`` is the bulk-form
    caption for parameter-less actions; ``ready`` gates the save button.
    """

    action: str
    description: str
    params: tuple[Param, ...] = ()
    build: Callable[[dict[str, Any]], Transformation | None] = _no_build  # type: ignore[assignment]
    seed: Callable[[dict[str, Any], str, str, str | None], None] = _no_seed  # type: ignore[assignment]
    describe: Callable[[dict[str, Any]], str] | None = None
    initial_seed: Callable[[str, ColumnProfile], dict[str, Any]] | None = None
    add_preview: Callable[[str, ColumnProfile, dict[str, Any]], None] | None = None
    blurb: str | None = None
    render: Callable[[str, str, str | None], None] | None = None
    ready: Callable[[dict[str, Any]], bool] | None = None

    @property
    def param_map(self) -> dict[str, Param]:
        return {p.param: p for p in self.params}


# --------------------------------------------------------------------------
# Shared helpers (moved here: set_range / validate_values are their only users).
# --------------------------------------------------------------------------


def _observed_bounds(name: str) -> tuple[str, str]:
    """Return the column's observed min/max as strings, for input placeholders.

    Numeric columns use a clean numeric format (no trailing ``.0`` on integers);
    datetime columns use ISO strings (set_range parses both). Other column types
    return blanks since set_range bounds don't apply to them.
    """
    df = current().df
    if df is None or name not in df.columns:
        return "", ""
    series = df[name].dropna()
    if series.empty:
        return "", ""
    if pd.api.types.is_datetime64_any_dtype(series):
        return str(series.min().isoformat()), str(series.max().isoformat())
    numeric = pd.to_numeric(series, errors="coerce").dropna()
    if numeric.empty:
        return "", ""

    def _fmt(value: float) -> str:
        return str(int(value)) if float(value).is_integer() else str(value)

    return _fmt(numeric.min()), _fmt(numeric.max())


def _format_mapping(mapping: dict[str, Any]) -> str:
    """Serialize a map_values mapping into the text area's ``key -> value`` lines.

    Inverse of ``_parse_mapping``: None becomes ``null``, booleans become
    ``true``/``false``, numbers keep their literal text.
    """
    lines: list[str] = []
    for key, value in mapping.items():
        if value is None:
            value_text = "null"
        elif isinstance(value, bool):
            value_text = "true" if value else "false"
        else:
            value_text = str(value)
        lines.append(f"{key} -> {value_text}")
    return "\n".join(lines)


def allowed_values_prefill(col: str) -> tuple[str, dict[str, list[str]]] | None:
    """Return the validate_values prefill for a column, or None when unavailable.

    The prefill is the loaded column's distinct values, case-insensitively
    grouped by :func:`suggest_allowed_values` (most frequent variant wins as
    the canonical form; at most 50 distinct groups), newline-joined for the
    one-value-per-line text area. The merge map lists the case variants each
    canonical value absorbed, for the "Case variants grouped" caption.

    Returns None when there is no loaded DataFrame, the column is absent from
    it, or the column has no values / more than 50 distinct groups.
    """
    df = current().df
    if df is None or col not in df.columns:
        return None
    suggestion = suggest_allowed_values(df[col])
    if suggestion is None:
        return None
    allowed_values, merge_map = suggestion
    merged = {
        canonical: variants
        for canonical, variants in merge_map.items()
        if len(variants) > 1
    }
    return "\n".join(allowed_values), merged


OUTLIER_POLICY_DESCRIPTIONS = {
    "clip": "Clip value to the nearest bound",
    "null": "Set value to null (blank)",
    "value": "Replace with a custom value",
}


def format_outlier_policy_option(policy: str) -> str:
    """Format an outlier policy with a user-friendly label (policy — description)."""
    desc = OUTLIER_POLICY_DESCRIPTIONS.get(policy, policy)
    return f"{policy} — {desc}"


def render_outlier_policy_select(
    container: Any, label: str, key: str, bound: str, help_text: str
) -> str | None:
    """Render a blank-by-default outlier policy selectbox for one set_range side.

    ``bound`` is the side's current bound field value. When it is empty/whitespace
    the side is unbounded: the select is disabled, shows an "Unbounded" placeholder,
    and any previously chosen policy is reset to blank. When a bound exists the
    placeholder shows the effective default ("Clip (default)") until a policy is
    chosen. Returns the selected policy, or None when left unselected.
    """
    has_bound = bool(str(bound or "").strip())
    if not has_bound:
        st.session_state.pop(key, None)
    selected: str | None = container.selectbox(
        label,
        options=list(OUTLIER_POLICY_OPTIONS),
        key=key,
        index=None,
        placeholder="Unbounded" if not has_bound else "Clip (default)",
        disabled=not has_bound,
        format_func=format_outlier_policy_option,
        help=help_text,
    )
    return selected


# --------------------------------------------------------------------------
# Per-action hooks: build, seed, describe, add-form prefill/previews.
# --------------------------------------------------------------------------


def _build_trim(values: dict[str, Any]) -> Transformation:
    return trim_transformation()


def _build_change_case(values: dict[str, Any]) -> Transformation:
    return change_case_transformation(values["mode"])


def _build_drop_column(values: dict[str, Any]) -> Transformation:
    return drop_column_transformation()


def _build_drop_null(values: dict[str, Any]) -> Transformation:
    return drop_null_transformation()


def _build_fill_null(values: dict[str, Any]) -> Transformation:
    strategy = values["strategy"]
    if strategy == "value":
        return fill_null_transformation(values["value"])
    return fill_null_statistic_transformation(strategy)


def _build_round(values: dict[str, Any]) -> Transformation:
    return round_transformation(int(values["decimals"] or 0))


def _build_set_range(values: dict[str, Any]) -> Transformation:
    minimum = str(values.get("min") or "").strip()
    maximum = str(values.get("max") or "").strip()
    if not minimum and not maximum:
        raise BuildError(
            "Set a minimum and/or maximum before saving a set_range transformation."
        )
    min_policy = values.get("min_policy") or "clip"
    max_policy = values.get("max_policy") or "clip"
    min_value = values.get("min_value") if min_policy == "value" else None
    max_value = values.get("max_value") if max_policy == "value" else None
    return set_range_transformation(
        minimum=minimum or None,
        maximum=maximum or None,
        min_policy=min_policy,
        max_policy=max_policy,
        min_value=min_value,
        max_value=max_value,
    )


def _build_regex_replace(values: dict[str, Any]) -> Transformation:
    return regex_replace_transformation(values["pattern"], values["replacement"])


def _build_validate_regex(values: dict[str, Any]) -> Transformation:
    policy = values["on_mismatch"]
    replacement = values["replacement"] if policy == "replace" else ""
    return validate_regex_transformation(values["pattern"], policy, replacement)


def _build_validate_values(values: dict[str, Any]) -> Transformation:
    # Parse newline-separated allowed values (one value per line).
    allowed_str = str(values.get("allowed") or "")
    allowed = [v.strip() for v in allowed_str.splitlines() if v.strip()]
    policy = values["on_mismatch"]
    replacement = values["replacement"] if policy == "replace" else ""
    return validate_values_transformation(allowed, policy, replacement)


def _build_convert_type(values: dict[str, Any]) -> Transformation:
    return convert_type_transformation(values["data_type"])


def _build_map_values(values: dict[str, Any]) -> Transformation | None:
    mapping = _parse_mapping(values["mapping"])
    if mapping is None:
        return None
    return Transformation(type="map_values", params={"mapping": mapping})


def _set_range_ready(values: dict[str, Any]) -> bool:
    """set_range needs at least one bound before it can be saved."""
    has_min = bool(str(values.get("min") or "").strip())
    has_max = bool(str(values.get("max") or "").strip())
    return has_min or has_max


def _put(prefix: str, suffix: str, key: str, value: Any) -> None:
    st.session_state[f"{prefix}{key}{suffix}"] = value


def _seed_change_case(params: dict[str, Any], prefix: str, suffix: str, col: str | None) -> None:
    _put(prefix, suffix, "mode", params.get("mode", "lower"))


def _seed_fill_null(params: dict[str, Any], prefix: str, suffix: str, col: str | None) -> None:
    strategy = params.get("strategy", "value")
    _put(prefix, suffix, "strategy", strategy)
    if strategy == "value":
        _put(
            prefix,
            suffix,
            "value",
            "" if params.get("value") is None else str(params.get("value")),
        )


def _seed_round(params: dict[str, Any], prefix: str, suffix: str, col: str | None) -> None:
    _put(prefix, suffix, "decimals", str(params.get("decimals", 0)))


def _seed_set_range(params: dict[str, Any], prefix: str, suffix: str, col: str | None) -> None:
    _put(prefix, suffix, "min", "" if params.get("min") is None else str(params.get("min")))
    _put(prefix, suffix, "max", "" if params.get("max") is None else str(params.get("max")))
    if params.get("min_policy"):
        _put(prefix, suffix, "min_policy", params["min_policy"])
    if params.get("max_policy"):
        _put(prefix, suffix, "max_policy", params["max_policy"])
    if params.get("min_policy") == "value":
        _put(
            prefix,
            suffix,
            "min_value",
            "" if params.get("min_value") is None else str(params.get("min_value")),
        )
    if params.get("max_policy") == "value":
        _put(
            prefix,
            suffix,
            "max_value",
            "" if params.get("max_value") is None else str(params.get("max_value")),
        )


def _seed_regex_replace(params: dict[str, Any], prefix: str, suffix: str, col: str | None) -> None:
    _put(prefix, suffix, "pattern", params.get("pattern", ""))
    _put(prefix, suffix, "replacement", params.get("replacement", ""))


def _seed_validate_regex(params: dict[str, Any], prefix: str, suffix: str, col: str | None) -> None:
    _put(prefix, suffix, "vr_pattern", params.get("pattern", ""))
    _put(prefix, suffix, "vr_policy", params.get("on_mismatch", "flag"))
    if params.get("on_mismatch") == "replace":
        _put(prefix, suffix, "vr_replacement", params.get("replacement", ""))


def _seed_validate_values(params: dict[str, Any], prefix: str, suffix: str, col: str | None) -> None:
    allowed = params.get("allowed", [])
    if allowed:
        _put(prefix, suffix, "allowed", "\n".join(str(v) for v in allowed))
    else:
        # An empty allowed list is a silent no-op at execution; seed the
        # form from the column's data instead so editing nudges the rule
        # toward something meaningful. Never clobbers a non-empty rule.
        prefill = allowed_values_prefill(col) if col else None
        _put(prefix, suffix, "allowed", prefill[0] if prefill is not None else "")
    _put(prefix, suffix, "vv_policy", params.get("on_mismatch", "flag"))
    if params.get("on_mismatch") == "replace":
        _put(prefix, suffix, "vv_replacement", params.get("replacement", ""))


def _seed_convert_type(params: dict[str, Any], prefix: str, suffix: str, col: str | None) -> None:
    target = params.get("data_type", "")
    # Only seed known canonical types; an out-of-list value would crash the
    # selectbox render.
    if target in CANONICAL_TYPES:
        _put(prefix, suffix, "target", target)


def _seed_map_values(params: dict[str, Any], prefix: str, suffix: str, col: str | None) -> None:
    _put(prefix, suffix, "mapping", _format_mapping(params.get("mapping", {})))


def _describe_change_case(params: dict[str, Any]) -> str:
    return f"change_case({params.get('mode')})"


def _describe_fill_null(params: dict[str, Any]) -> str:
    strategy = params.get("strategy", "value")
    if strategy == "value":
        return f"fill_null(value={params.get('value')!r})"
    return f"fill_null({strategy})"


def _describe_set_range(params: dict[str, Any]) -> str:
    parts = []
    if params.get("min") is not None:
        parts.append(f"min={params['min']} ({params.get('min_policy', 'clip')})")
    if params.get("max") is not None:
        parts.append(f"max={params['max']} ({params.get('max_policy', 'clip')})")
    return f"set_range({', '.join(parts)})"


def _describe_round(params: dict[str, Any]) -> str:
    return f"round(decimals={params.get('decimals', 0)})"


def _describe_regex_replace(params: dict[str, Any]) -> str:
    return (
        f"regex_replace({params.get('pattern')!r} -> {params.get('replacement')!r})"
    )


def _describe_convert_type(params: dict[str, Any]) -> str:
    return f"convert_type({params.get('data_type')})"


def _describe_map_values(params: dict[str, Any]) -> str:
    mapping = params.get("mapping", {})
    if not mapping:
        return "map_values()"
    # Show compact representation for small mappings
    if len(mapping) <= 2:
        items = []
        for k, v in mapping.items():
            v_repr = "null" if v is None else repr(v)
            items.append(f"{k!r}: {v_repr}")
        return f"map_values({{{', '.join(items)}}})"
    return f"map_values({len(mapping)} mappings)"


def _describe_validate_regex(params: dict[str, Any]) -> str:
    pattern = params.get("pattern", "")
    on_mismatch = params.get("on_mismatch", "flag")
    if on_mismatch == "replace":
        replacement = params.get("replacement", "")
        return f"validate_regex({pattern!r}, {on_mismatch}, replacement={replacement!r})"
    return f"validate_regex({pattern!r}, {on_mismatch})"


def _describe_validate_values(params: dict[str, Any]) -> str:
    allowed = params.get("allowed", [])
    on_mismatch = params.get("on_mismatch", "flag")
    allowed_preview = ", ".join(repr(v) for v in allowed[:3])
    if len(allowed) > 3:
        allowed_preview += ", ..."
    if on_mismatch == "replace":
        replacement = params.get("replacement", "")
        return (
            f"validate_values([{allowed_preview}], {on_mismatch}, "
            f"replacement={replacement!r})"
        )
    return f"validate_values([{allowed_preview}], {on_mismatch})"


def _initial_seed_validate_values(col: str, profile: ColumnProfile) -> dict[str, Any]:
    """Prefill the allowed list from the column's data (case-grouped canonical
    values, <=50 distinct); user edits live in the widget key afterwards."""
    prefill = allowed_values_prefill(col)
    if prefill is None:
        return {}
    return {"allowed": prefill[0]}


def _initial_seed_convert_type(col: str, profile: ColumnProfile) -> dict[str, Any]:
    """Preselect the detected canonical type; only known canonical types are
    seeded — an out-of-list value would crash the selectbox render."""
    if profile.data_type in CANONICAL_TYPES:
        return {"data_type": profile.data_type}
    return {}


def _validate_values_captions(col: str, values: dict[str, Any]) -> None:
    """Captions under the Allowed-values field (add form): why no prefill
    happened, or which case variants the suggested canonical values absorbed."""
    prefill = allowed_values_prefill(col)
    if prefill is None:
        field_empty = not str(values.get("allowed") or "").strip()
        df = current().df
        if field_empty and df is not None and col in df.columns:
            st.caption(
                "Not prefilled: the column has no values, or more than "
                "50 distinct values."
            )
    elif prefill[1]:
        variants_text = "; ".join(
            f"{canonical} ← {', '.join(variants)}"
            for canonical, variants in sorted(prefill[1].items())
        )
        st.caption(f"Case variants grouped: {variants_text}")


def _preview_validate_regex(col: str, profile: ColumnProfile, values: dict[str, Any]) -> None:
    """Live pattern preview: how many of the column's values fully match."""
    pattern = str(values.get("pattern") or "")
    if not pattern:
        return
    df = current().df
    if df is None or col not in df.columns:
        return
    try:
        re.compile(pattern)
    except re.error:
        st.error("Invalid regex pattern")
        return
    series = df[col].dropna().astype(str)
    if len(series) > 0:
        matches = series.str.fullmatch(pattern)
        match_count = int(matches.sum())
        total_count = len(series)
        st.caption(
            f"Preview: {match_count}/{total_count} values match ({match_count / total_count:.1%})"
        )
        if match_count < total_count:
            # Show some non-matching examples
            non_matches = series[~matches].head(5)
            if len(non_matches) > 0:
                st.caption(f"Non-matching examples: {', '.join(non_matches.tolist())}")


def _preview_validate_values(col: str, profile: ColumnProfile, values: dict[str, Any]) -> None:
    """Live preview: how many of the column's values are in the allowed list."""
    allowed_str = str(values.get("allowed") or "")
    if not allowed_str:
        return
    df = current().df
    if df is None or col not in df.columns:
        return
    allowed = [v.strip() for v in allowed_str.splitlines() if v.strip()]
    if not allowed:
        return
    series = df[col].dropna().astype(str)
    if len(series) > 0:
        matches = series.isin(allowed)
        match_count = int(matches.sum())
        total_count = len(series)
        st.caption(
            f"Preview: {match_count}/{total_count} values in allowed list "
            f"({match_count / total_count:.1%})"
        )
        if match_count < total_count:
            non_matches = series[~matches].head(5)
            if len(non_matches) > 0:
                st.caption(f"Non-matching examples: {', '.join(non_matches.tolist())}")


def _preview_convert_type(col: str, profile: ColumnProfile, values: dict[str, Any]) -> None:
    """Impact warning: show how many rows would become null on conversion."""
    target_type = values.get("data_type", "")
    current_source = profile.source_data_type or profile.metadata.data_type
    df = current().df
    if (
        target_type
        and target_type != current_source
        and df is not None
        and col in df.columns
    ):
        null_count = _predict_conversion_nulls(df[col], target_type)
        if null_count > 0:
            st.warning(
                f"Converting from {current_source or 'unknown'} to {target_type}: "
                f"~{null_count} row(s) will become null"
            )


def _render_set_range(prefix: str, suffix: str, col: str | None) -> None:
    """set_range's widgets, shared by the add, edit, and bulk forms: bound
    inputs with observed-value placeholders (when a column is known), the
    bound-disabled policy selects, and the per-side replacement inputs."""
    if col:
        observed_min, observed_max = _observed_bounds(col)
    else:
        observed_min, observed_max = "", ""
    c1, c2 = st.columns(2)
    c1.text_input(
        "Min",
        key=f"{prefix}min{suffix}",
        value="",
        placeholder=f"e.g. {observed_min}" if observed_min else None,
        help="Leave blank for no lower bound (unbounded)",
    )
    c2.text_input(
        "Max",
        key=f"{prefix}max{suffix}",
        value="",
        placeholder=f"e.g. {observed_max}" if observed_max else None,
        help="Leave blank for no upper bound (unbounded)",
    )
    st.markdown("**Outlier policies**")
    p1, p2 = st.columns(2)
    min_bound = str(st.session_state.get(f"{prefix}min{suffix}", "") or "").strip()
    max_bound = str(st.session_state.get(f"{prefix}max{suffix}", "") or "").strip()
    min_policy = render_outlier_policy_select(
        p1,
        "Min policy",
        f"{prefix}min_policy{suffix}",
        min_bound,
        "How to handle values below the minimum. Leave unselected to clip.",
    )
    max_policy = render_outlier_policy_select(
        p2,
        "Max policy",
        f"{prefix}max_policy{suffix}",
        max_bound,
        "How to handle values above the maximum. Leave unselected to clip.",
    )
    if min_policy == "value":
        st.text_input("Min replacement value", key=f"{prefix}min_value{suffix}", value="")
    if max_policy == "value":
        st.text_input("Max replacement value", key=f"{prefix}max_value{suffix}", value="")


# --------------------------------------------------------------------------
# THE table: one row per UI action. Adding an action starts here.
# --------------------------------------------------------------------------

ACTION_FORMS: dict[str, ActionForm] = {
    "trim": ActionForm(
        action="trim",
        description="[STRING] Remove leading/trailing whitespace",
        build=_build_trim,
        seed=_no_seed,
    ),
    "change_case": ActionForm(
        action="change_case",
        description="[STRING] Change text case",
        params=(
            Param(
                param="mode",
                key="mode",
                label="Case mode",
                kind="select",
                options=("lower", "upper", "title", "sentence"),
                default="lower",
            ),
        ),
        build=_build_change_case,
        seed=_seed_change_case,
        describe=_describe_change_case,
    ),
    "drop_column": ActionForm(
        action="drop_column",
        description="Remove the entire column from output",
        build=_build_drop_column,
        seed=_no_seed,
        blurb="Removes the entire column from the cleaned output.",
    ),
    "drop_null": ActionForm(
        action="drop_null",
        description="Remove the row from output if this column is empty",
        build=_build_drop_null,
        seed=_no_seed,
        blurb="Removes rows where this column is empty from the cleaned output.",
    ),
    "fill_null": ActionForm(
        action="fill_null",
        description="Fill missing values (with value/mean/median/mode)",
        params=(
            Param(
                param="strategy",
                key="strategy",
                label="Strategy",
                kind="select",
                options=("value", "mean", "median", "mode"),
                default="value",
            ),
            Param(
                param="value",
                key="value",
                label="Fill value",
                kind="text",
                default="",
                show_when=("strategy", "value"),
            ),
        ),
        build=_build_fill_null,
        seed=_seed_fill_null,
        describe=_describe_fill_null,
    ),
    "round": ActionForm(
        action="round",
        description="[NUMERIC] Round up values to specified decimals",
        params=(
            Param(param="decimals", key="decimals", label="Decimals", kind="text", default="0"),
        ),
        build=_build_round,
        seed=_seed_round,
        describe=_describe_round,
    ),
    "set_range": ActionForm(
        action="set_range",
        description="Set acceptable range with configurable outlier handling (clip/null/custom value)",
        params=(
            Param(
                param="min",
                key="min",
                label="Min",
                kind="text",
                default="",
                help="Leave blank for no lower bound (unbounded)",
            ),
            Param(
                param="max",
                key="max",
                label="Max",
                kind="text",
                default="",
                help="Leave blank for no upper bound (unbounded)",
            ),
            Param(
                param="min_policy",
                key="min_policy",
                label="Min policy",
                kind="select",
                options=OUTLIER_POLICY_OPTIONS,
                default="clip",
                help="How to handle values below the minimum. Leave unselected to clip.",
            ),
            Param(
                param="max_policy",
                key="max_policy",
                label="Max policy",
                kind="select",
                options=OUTLIER_POLICY_OPTIONS,
                default="clip",
                help="How to handle values above the maximum. Leave unselected to clip.",
            ),
            Param(
                param="min_value",
                key="min_value",
                label="Min replacement value",
                kind="text",
                default="",
            ),
            Param(
                param="max_value",
                key="max_value",
                label="Max replacement value",
                kind="text",
                default="",
            ),
        ),
        build=_build_set_range,
        seed=_seed_set_range,
        describe=_describe_set_range,
        render=_render_set_range,
        ready=_set_range_ready,
    ),
    "regex_replace": ActionForm(
        action="regex_replace",
        description="Find and replace using regular expressions",
        params=(
            Param(param="pattern", key="pattern", label="Pattern (regex)", kind="text", default=""),
            Param(param="replacement", key="replacement", label="Replacement", kind="text", default=""),
        ),
        build=_build_regex_replace,
        seed=_seed_regex_replace,
        describe=_describe_regex_replace,
    ),
    "validate_regex": ActionForm(
        action="validate_regex",
        description="Validate values against a regex pattern (flag/null/replace/drop on mismatch)",
        params=(
            Param(
                param="pattern",
                key="vr_pattern",
                label="Pattern (regex)",
                kind="text",
                default="",
            ),
            Param(
                param="on_mismatch",
                key="vr_policy",
                label="On mismatch",
                kind="select",
                options=VALIDATE_POLICY_OPTIONS,
                default="flag",
                help="How to handle values that don't match the pattern",
            ),
            Param(
                param="replacement",
                key="vr_replacement",
                label="Replacement",
                kind="text",
                default="",
                show_when=("on_mismatch", "replace"),
            ),
        ),
        build=_build_validate_regex,
        seed=_seed_validate_regex,
        describe=_describe_validate_regex,
        add_preview=_preview_validate_regex,
    ),
    "validate_values": ActionForm(
        action="validate_values",
        description="Validate values against an allowed list (flag/null/replace/drop on mismatch)",
        params=(
            Param(
                param="allowed",
                key="allowed",
                label="Allowed values (one per line)",
                kind="textarea",
                default="",
                help="One allowed value per line",
                after_render=_validate_values_captions,
            ),
            Param(
                param="on_mismatch",
                key="vv_policy",
                label="On mismatch",
                kind="select",
                options=VALIDATE_VALUES_POLICY_OPTIONS,
                default="flag",
                help="How to handle values not in the allowed list",
            ),
            Param(
                param="replacement",
                key="vv_replacement",
                label="Replacement",
                kind="text",
                default="",
                show_when=("on_mismatch", "replace"),
            ),
        ),
        build=_build_validate_values,
        seed=_seed_validate_values,
        describe=_describe_validate_values,
        initial_seed=_initial_seed_validate_values,
        add_preview=_preview_validate_values,
    ),
    "convert_type": ActionForm(
        action="convert_type",
        description="Convert column to another data type",
        params=(
            Param(
                param="data_type",
                key="target",
                label="Target type",
                kind="select",
                options=tuple(CANONICAL_TYPES),
                default="string",
                # apply_initial_seed writes this key in the same run (add path),
                # so the widget must not declare an explicit default; when the
                # seed does not fire the select falls back to CANONICAL_TYPES[0],
                # the pre-table behavior. "string" stays the build/read fallback.
                no_explicit_default=True,
            ),
        ),
        build=_build_convert_type,
        seed=_seed_convert_type,
        describe=_describe_convert_type,
        initial_seed=_initial_seed_convert_type,
        add_preview=_preview_convert_type,
    ),
    "map_values": ActionForm(
        action="map_values",
        description="Map specific values to replacement values (e.g., replace sentinel values)",
        params=(
            Param(
                param="mapping",
                key="mapping",
                label="Mapping (JSON or key -> value per line)",
                kind="textarea",
                default="",
                help=(
                    'Enter as JSON: {"9": null, "999": null} or as lines: "9 -> null"\n'
                    "Use null for None/NaN values"
                ),
            ),
        ),
        build=_build_map_values,
        seed=_seed_map_values,
        describe=_describe_map_values,
    ),
}

# --------------------------------------------------------------------------
# Machinery: the one implementation each form path reads the table through.
# --------------------------------------------------------------------------


def action_options() -> list[str]:
    """The UI action vocabulary, alphabetically sorted for the dropdowns."""
    return sorted(ACTION_FORMS)


def format_action_option(action: str | None) -> str:
    """Format the action with a descriptive label (action — description)."""
    if not action:
        return ""
    row = ACTION_FORMS.get(action)
    desc = row.description if row is not None else action
    return f"{action} — {desc}"


def apply_initial_seed(
    action: str, prefix: str, suffix: str, col: str, profile: ColumnProfile
) -> None:
    """Add-form prefill: write the row's ``initial_seed`` values into any
    widget key that is not set yet (user edits live in the key afterwards)."""
    row = ACTION_FORMS.get(action)
    if row is None or row.initial_seed is None:
        return
    param_map = row.param_map
    for param, value in row.initial_seed(col, profile).items():
        p = param_map[param]
        key = f"{prefix}{p.key}{suffix}"
        if key not in st.session_state:
            st.session_state[key] = value


def render_params(
    action: str, prefix: str, suffix: str = "", col: str | None = None,
    captions: bool = False, explicit_defaults: bool = True,
) -> None:
    """Render the action's parameter widgets for any form path.

    ``prefix``/``suffix`` carry the form-path key scheme (add = ``add_p_{key}_{col}``,
    edit = ``edit_p_{key}_{col}_{index}``, bulk = ``bulk_p_{key}``); ``col`` feeds
    the observed-bound placeholders (None in the bulk form). ``captions`` enables
    the per-parameter ``after_render`` hooks — an add-form-only affordance.
    ``explicit_defaults=False`` (edit path) renders widgets without defaults:
    ``seed_params`` has just written every key via the Session State API, so a
    declared default would only trip Streamlit's state-duplication policy.
    """
    row = ACTION_FORMS.get(action)
    if row is None:
        return
    if row.render is not None:
        row.render(prefix, suffix, col)
        return
    for p in row.params:
        if p.show_when is not None:
            other, expected = p.show_when
            other_p = row.param_map[other]
            current_value = st.session_state.get(
                f"{prefix}{other_p.key}{suffix}", other_p.default
            )
            if current_value != expected:
                continue
        key = f"{prefix}{p.key}{suffix}"
        if p.kind == "text":
            st.text_input(
                p.label,
                key=key,
                value=p.default if explicit_defaults else "",
                help=p.help,
            )
        elif p.kind == "textarea":
            st.text_area(p.label, key=key, help=p.help)
        elif p.kind == "select":
            options = list(p.options)
            # index=0 renders as "no explicit default" for Streamlit's
            # state-duplication policy, so an API-assigned key never warns;
            # the session value still wins over the widget default.
            if p.no_explicit_default or not explicit_defaults:
                index = 0
            else:
                index = options.index(p.default)
            st.selectbox(
                p.label,
                options=options,
                index=index,
                key=key,
                help=p.help,
            )
        if p.after_render is not None and captions and col is not None:
            values = {q.param: st.session_state.get(f"{prefix}{q.key}{suffix}", q.default)
                      for q in row.params}
            p.after_render(col, values)


def add_preview(
    action: str, prefix: str, suffix: str, col: str, profile: ColumnProfile
) -> None:
    """Add-form live previews (validate_regex / validate_values match counts,
    convert_type null-impact warning). No-op for actions without a hook."""
    row = ACTION_FORMS.get(action)
    if row is None or row.add_preview is None:
        return
    row.add_preview(col, profile, read_params(action, prefix, suffix))


def read_params(action: str, prefix: str, suffix: str = "") -> dict[str, Any]:
    """Widget values keyed by param name — the widget-key aliases are resolved
    here, in one place."""
    row = ACTION_FORMS[action]
    values: dict[str, Any] = {}
    for p in row.params:
        values[p.param] = st.session_state.get(f"{prefix}{p.key}{suffix}", p.default)
    return values


def build_from_params(action: str, values: dict[str, Any]) -> Transformation | None:
    """Build the action's Transformation from param-keyed form values.

    Missing values fall back to the row's defaults. A ``BuildError`` raised by
    the row (set_range without bounds) is shown as its specific warning; a
    ``None`` return (map_values with unparseable mapping text) leaves the
    generic could-not-build warning to the caller.
    """
    row = ACTION_FORMS.get(action)
    if row is None:
        return None
    filled = {p.param: values.get(p.param, p.default) for p in row.params}
    try:
        return row.build(filled)
    except BuildError as exc:
        st.warning(str(exc))
        return None


def seed_params(
    action: str, params: dict[str, Any], prefix: str, suffix: str = "",
    col: str | None = None,
) -> None:
    """Write a transformation's params back into its form's widget keys."""
    row = ACTION_FORMS.get(action)
    if row is None:
        return
    row.seed(params, prefix, suffix, col)


def clear_param_keys(prefix: str, suffix: str = "") -> None:
    """Pop every action's widget keys under a form-path prefix.

    Derived from the table, so it replaces the hand-maintained edit/bulk key
    lists: a new action in the table extends the clearing automatically.
    """
    for row in ACTION_FORMS.values():
        for p in row.params:
            st.session_state.pop(f"{prefix}{p.key}{suffix}", None)


def describe_transformation(tf: Transformation) -> str:
    """Render a transformation as a short human-readable label for the UI.

    Row-specific text from the table, plus the shared "(if …)" suffix for
    conditioned transformations and "(auto)" for auto-generated ones.
    """
    row = ACTION_FORMS.get(tf.type)
    if row is not None and row.describe is not None:
        desc = row.describe(tf.params)
    else:
        desc = tf.type
    if tf.conditions:
        ops = ", ".join(c.operator for c in tf.conditions)
        desc = f"{desc} (if {ops})"
    if tf.origin == "auto_coercion" or tf.origin == "auto_constraint":
        desc += " (auto)"
    return desc


def ready_to_save(action: str, values: dict[str, Any]) -> bool:
    """Save-button gating: True unless the action's ``ready`` hook objects
    (set_range needs at least one bound)."""
    row = ACTION_FORMS.get(action)
    if row is None or row.ready is None:
        return True
    filled = {p.param: values.get(p.param, p.default) for p in row.params}
    return row.ready(filled)
