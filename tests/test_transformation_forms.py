"""Tests for the ACTION_FORMS table and its machinery.

The table is the single vocabulary list behind the add/edit/bulk/describe
transformation forms. These tests run without a Streamlit runtime (a plain
dict stands in for ``st.session_state``) and pin, in one place:

- the dropdown vocabulary (12 UI actions, all valid model types);
- the build∘seed round trip for every action — the guard that makes the
  once-declared widget-key ↔ param-name aliases safe;
- the cross-references inside the table (show_when targets, select options);
- the frozen describe output for every action;
- save-button gating and the derived clear-list.
"""

from __future__ import annotations

from typing import Any

import pytest
import streamlit as st

from datacleaner.core.transformations import (
    TRANSFORMATION_TYPES,
    Condition,
    Transformation,
    change_case_transformation,
    convert_type_transformation,
    drop_column_transformation,
    drop_null_transformation,
    fill_null_statistic_transformation,
    fill_null_transformation,
    map_values_transformation,
    regex_replace_transformation,
    round_transformation,
    set_range_transformation,
    trim_transformation,
    validate_regex_transformation,
    validate_values_transformation,
)
from datacleaner.ui.transformation_forms import (
    ACTION_FORMS,
    BuildError,
    action_options,
    build_from_params,
    clear_param_keys,
    describe_transformation,
    format_action_option,
    read_params,
    ready_to_save,
    seed_params,
)

# The 12 actions the UI can build — the pin that used to live on
# V1_TRANSFORMATION_TYPES / TRANSFORMATION_DESCRIPTIONS.
UI_ACTIONS = {
    "trim",
    "change_case",
    "drop_column",
    "drop_null",
    "fill_null",
    "round",
    "set_range",
    "regex_replace",
    "validate_regex",
    "validate_values",
    "convert_type",
    "map_values",
}


class TestTableIsTheVocabulary:
    def test_covers_exactly_the_ui_actions(self) -> None:
        assert set(ACTION_FORMS) == UI_ACTIONS

    def test_every_row_is_a_valid_model_type(self) -> None:
        # The three legacy types (lowercase/uppercase/extract_regex) stay
        # loadable from saved files but deliberately have no table row.
        assert set(ACTION_FORMS) <= TRANSFORMATION_TYPES

    def test_action_options_sorted(self) -> None:
        assert action_options() == sorted(UI_ACTIONS)

    def test_format_action_option(self) -> None:
        assert format_action_option(None) == ""
        assert format_action_option("trim") == "trim \u2014 [STRING] Remove leading/trailing whitespace"
        # Not reachable from the dropdowns (options come from the table), but
        # the ported fallback labels an unknown action with itself.
        assert format_action_option("unknown") == "unknown \u2014 unknown"

    def test_select_rows_have_options_with_valid_defaults(self) -> None:
        for row in ACTION_FORMS.values():
            for p in row.params:
                if p.kind == "select":
                    assert p.options, f"{row.action}.{p.param}: select without options"
                    assert p.default in p.options

    def test_show_when_targets_exist(self) -> None:
        for row in ACTION_FORMS.values():
            for p in row.params:
                if p.show_when is not None:
                    assert p.show_when[0] in row.param_map


def _round_trip(
    monkeypatch: pytest.MonkeyPatch, tf: Transformation
) -> Transformation | None:
    monkeypatch.setattr(st, "session_state", {})
    seed_params(tf.type, tf.params, "t_", "_x", col="Age")
    values = read_params(tf.type, "t_", "_x")
    return build_from_params(tf.type, values)


ROUND_TRIP_CASES = [
    trim_transformation(),
    change_case_transformation("upper"),
    drop_column_transformation(),
    drop_null_transformation(),
    fill_null_transformation("unknown"),
    fill_null_statistic_transformation("median"),
    round_transformation(2),
    set_range_transformation(minimum="3"),
    set_range_transformation(
        minimum="3", maximum="9", min_policy="null", max_policy="value", max_value="10"
    ),
    regex_replace_transformation(r"\D+", "X"),
    validate_regex_transformation(r"^\d+$", "flag"),
    validate_regex_transformation(r"^\d+$", "replace", "0"),
    validate_values_transformation(["active", "withdrawn"], "replace", "unknown"),
    validate_values_transformation([], "flag"),
    convert_type_transformation("integer"),
    map_values_transformation({"9": None, "999": "missing"}),
]


class TestBuildSeedRoundTrip:
    @pytest.mark.parametrize("tf", ROUND_TRIP_CASES, ids=lambda tf: tf.type)
    def test_build_of_seed_reproduces_the_transformation(
        self, monkeypatch: pytest.MonkeyPatch, tf: Transformation
    ) -> None:
        rebuilt = _round_trip(monkeypatch, tf)
        assert rebuilt == tf

    def test_build_falls_back_to_param_defaults(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(st, "session_state", {})
        built = build_from_params("change_case", {})
        assert built is not None
        assert built.params["mode"] == "lower"

    def test_set_range_without_bounds_raises_build_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(st, "session_state", {})
        with pytest.raises(BuildError):
            ACTION_FORMS["set_range"].build({"min": "", "max": ""})
        # Through the machinery, the specific warning is shown and None returned.
        assert build_from_params("set_range", {"min": "", "max": ""}) is None

    def test_map_values_with_unparseable_text_returns_none(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(st, "session_state", {})
        assert build_from_params("map_values", {"mapping": "not { valid"}) is None


def _tf(action: str, params: dict[str, Any], **kwargs: Any) -> Transformation:
    return Transformation(type=action, params=params, **kwargs)


class TestDescribeTransformation:
    @pytest.mark.parametrize(
        ("tf", "expected"),
        [
            (_tf("trim", {}), "trim"),
            (_tf("drop_column", {}), "drop_column"),
            (_tf("drop_null", {}), "drop_null"),
            (_tf("change_case", {"mode": "upper"}), "change_case(upper)"),
            (
                _tf("fill_null", {"strategy": "value", "value": "unknown"}),
                "fill_null(value='unknown')",
            ),
            (_tf("fill_null", {"strategy": "median"}), "fill_null(median)"),
            (_tf("round", {"decimals": 2}), "round(decimals=2)"),
            (
                _tf(
                    "set_range",
                    {
                        "min": "3",
                        "max": "9",
                        "min_policy": "null",
                        "max_policy": "value",
                        "max_value": "10",
                    },
                ),
                "set_range(min=3 (null), max=9 (value))",
            ),
            (
                _tf("regex_replace", {"pattern": r"\D", "replacement": ""}),
                r"regex_replace('\\D' -> '')",
            ),
            (_tf("convert_type", {"data_type": "integer"}), "convert_type(integer)"),
            (_tf("map_values", {"mapping": {}}), "map_values()"),
            (_tf("map_values", {"mapping": {"9": None}}), "map_values({'9': null})"),
            (
                _tf("map_values", {"mapping": {"9": None, "999": "missing"}}),
                "map_values({'9': null, '999': 'missing'})",
            ),
            (
                _tf("map_values", {"mapping": {"a": 1, "b": 2, "c": 3}}),
                "map_values(3 mappings)",
            ),
            (
                _tf("validate_regex", {"pattern": r"^\d+$", "on_mismatch": "flag"}),
                r"validate_regex('^\\d+$', flag)",
            ),
            (
                _tf(
                    "validate_regex",
                    {"pattern": r"^\d+$", "on_mismatch": "replace", "replacement": "0"},
                ),
                r"validate_regex('^\\d+$', replace, replacement='0')",
            ),
            (
                _tf(
                    "validate_values",
                    {"allowed": ["active"], "on_mismatch": "null"},
                ),
                "validate_values(['active'], null)",
            ),
            (
                _tf(
                    "validate_values",
                    {
                        "allowed": ["a", "b", "c", "d"],
                        "on_mismatch": "replace",
                        "replacement": "unknown",
                    },
                ),
                "validate_values(['a', 'b', 'c', ...], replace, replacement='unknown')",
            ),
            # Legacy types have no table row: described by type name alone.
            (_tf("lowercase", {}), "lowercase"),
            # A conditioned transformation says so; an auto-generated one too.
            (
                Transformation(
                    type="change_case",
                    params={"mode": "upper"},
                    conditions=[Condition(operator="is_not_null")],
                ),
                "change_case(upper) (if is_not_null)",
            ),
            (
                Transformation(
                    type="change_case", params={"mode": "upper"}, origin="auto_coercion"
                ),
                "change_case(upper) (auto)",
            ),
        ],
    )
    def test_frozen_output(self, tf: Transformation, expected: str) -> None:
        assert describe_transformation(tf) == expected


class TestReadyToSave:
    def test_set_range_needs_at_least_one_bound(self) -> None:
        assert not ready_to_save("set_range", {"min": "", "max": ""})
        assert not ready_to_save("set_range", {"min": "  ", "max": None})
        assert ready_to_save("set_range", {"min": "5"})
        assert ready_to_save("set_range", {"max": "9"})

    def test_other_actions_are_always_ready(self) -> None:
        assert ready_to_save("trim", {})
        assert ready_to_save("validate_values", {"allowed": ""})


class TestClearParamKeys:
    def test_covers_every_row_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        state: dict[str, Any] = {}
        monkeypatch.setattr(st, "session_state", state)
        keys = [
            f"edit_p_{p.key}_Col_0"
            for row in ACTION_FORMS.values()
            for p in row.params
        ]
        state.update({key: "x" for key in keys})
        state["tf_edit_Col"] = 0  # not a param key: survives the clearing
        clear_param_keys("edit_p_", "_Col_0")
        assert all(key not in state for key in keys)
        assert state["tf_edit_Col"] == 0
