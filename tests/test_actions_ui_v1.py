"""UI tests for the v1 action dropdown and parameter editors (ticket #54).

Exercises the accordion's add-action vertical (UI -> model) without a live browser,
using the AppTest harness (prior art in test_column_context_input.py).
"""

from pathlib import Path

import pandas as pd
import pytest
from pydantic import ValidationError
from streamlit.testing.v1 import AppTest

from datacleaner.core.data_dictionary import DataDictionary
from datacleaner.core.transformations import (
    Condition,
    set_range_transformation,
)
from datacleaner.ui.transformation_forms import ACTION_FORMS, build_from_params

FIXTURE = Path(__file__).parent / "fixtures" / "messy_students.csv"
APP_PATH = str(Path(__file__).parent.parent / "src" / "datacleaner" / "ui" / "streamlit_app.py")


class TestAddActionDropdownListsV1Actions:
    def _load(self, at: AppTest) -> None:
        at.run()
        assert not at.exception
        at.file_uploader[0].set_value((FIXTURE.name, FIXTURE.read_bytes(), "text/csv"))
        at.run()
        assert not at.exception

    def test_dropdown_exposes_all_eight_v1_actions(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        options = list(at.selectbox(key="add_type_Age").options)
        for action in sorted(ACTION_FORMS):
            desc = ACTION_FORMS[action].description
            formatted = f"{action} \u2014 {desc}"
            assert formatted in options, f"dropdown missing v1 action {formatted!r}"

    def test_add_change_case_with_mode(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        at.session_state["add_type_Age"] = "change_case"
        at.run()
        at.session_state["add_p_mode_Age"] = "upper"
        at.run()
        at.button(key="add_btn_Age").click()
        at.run()
        tfs = at.session_state["dictionary"].profiles["Age"].transformations
        assert len(tfs) == 1
        assert tfs[0].type == "change_case"
        assert tfs[0].params["mode"] == "upper"

    def test_add_fill_null_statistic_strategy(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        at.session_state["add_type_Age"] = "fill_null"
        at.run()
        at.session_state["add_p_strategy_Age"] = "median"
        at.run()
        at.button(key="add_btn_Age").click()
        at.run()
        tfs = at.session_state["dictionary"].profiles["Age"].transformations
        assert tfs[0].type == "fill_null"
        assert tfs[0].params["strategy"] == "median"

    def test_add_regex_replace_with_pattern(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        at.session_state["add_type_Phone"] = "regex_replace"
        at.run()
        at.session_state["add_p_pattern_Phone"] = r"\D"
        at.session_state["add_p_replacement_Phone"] = ""
        at.run()
        at.button(key="add_btn_Phone").click()
        at.run()
        tfs = at.session_state["dictionary"].profiles["Phone"].transformations
        assert tfs[0].type == "regex_replace"
        assert tfs[0].params["pattern"] == r"\D"
        assert tfs[0].params["replacement"] == ""

    def test_add_drop_column(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        at.session_state["add_type_Phone"] = "drop_column"
        at.run()
        at.button(key="add_btn_Phone").click()
        at.run()
        tfs = at.session_state["dictionary"].profiles["Phone"].transformations
        assert tfs[0].type == "drop_column"

    def test_persistence_round_trips_v1_action_with_conditions(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        from datacleaner.ui.streamlit_app import change_case_transformation

        profile = at.session_state["dictionary"].profiles["Age"]
        profile.transformations.append(
            change_case_transformation("upper", conditions=[Condition(operator="is_not_null")])
        )
        at.run()
        restored = DataDictionary.from_json(at.session_state["dictionary"].to_saved_json())
        age = restored.get_profile("Age")
        assert age.transformations[0].type == "change_case"
        assert age.transformations[0].conditions[0].operator == "is_not_null"

    def test_add_map_values_transformation(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        at.session_state["add_type_Age"] = "map_values"
        at.run()
        # Provide mapping as JSON string
        at.session_state["add_p_mapping_Age"] = '{"9": null, "999": null}'
        at.run()
        at.button(key="add_btn_Age").click()
        at.run()
        tfs = at.session_state["dictionary"].profiles["Age"].transformations
        assert len(tfs) == 1
        assert tfs[0].type == "map_values"
        assert tfs[0].params["mapping"] == {"9": None, "999": None}


class TestSetRangeBuilderGuards:
    """set_range builder guards: unbounded sides, blank policies, both-empty skip."""

    def test_returns_none_when_both_bounds_empty(self) -> None:
        result = build_from_params("set_range", {"min": "", "max": ""})
        assert result is None

    def test_treats_whitespace_bounds_as_empty(self) -> None:
        result = build_from_params("set_range", {"min": "  ", "max": None})
        assert result is None

    def test_min_only_with_blank_policies_defaults_to_clip(self) -> None:
        result = build_from_params(
            "set_range",
            {"min": "5", "max": "", "min_policy": None, "max_policy": None},
        )
        assert result is not None
        assert result.params == {"min": "5"}

    def test_min_only_stores_selected_policy(self) -> None:
        result = build_from_params(
            "set_range",
            {"min": "5", "max": "", "min_policy": "null", "max_policy": None},
        )
        assert result.params == {"min": "5", "min_policy": "null"}

    def test_max_only_with_value_policy(self) -> None:
        result = build_from_params(
            "set_range",
            {
                "min": "",
                "max": "9",
                "min_policy": None,
                "max_policy": "value",
                "max_value": "9",
            },
        )
        assert result.params == {"max": "9", "max_policy": "value", "max_value": "9"}


class TestSetRangeFactoryNormalizesPolicies:
    """set_range factory: blank policy -> clip, no bound -> no policy."""

    def test_blank_policy_falls_back_to_clip(self) -> None:
        tf = set_range_transformation(minimum=0, min_policy=None)
        assert tf.params == {"min": 0}

    def test_policy_kept_when_bound_present(self) -> None:
        tf = set_range_transformation(minimum=0, min_policy="null")
        assert tf.params == {"min": 0, "min_policy": "null"}

    def test_max_policy_dropped_when_max_absent(self) -> None:
        tf = set_range_transformation(minimum=0, max_policy="value", max_value=9)
        assert tf.params == {"min": 0}

    def test_max_only_bound(self) -> None:
        tf = set_range_transformation(maximum=100, max_policy="null")
        assert tf.params == {"max": 100, "max_policy": "null"}

    def test_both_bounds_empty_still_rejected(self) -> None:
        with pytest.raises(ValidationError):
            set_range_transformation()


class TestSetRangeUnboundedUX:
    """UI tests for set_range: blank policy defaults and disabled save buttons."""

    def _load(self, at: AppTest) -> None:
        at.run()
        assert not at.exception
        at.file_uploader[0].set_value((FIXTURE.name, FIXTURE.read_bytes(), "text/csv"))
        at.run()
        assert not at.exception

    def _select_set_range(self, at: AppTest) -> None:
        at.session_state["add_type_Age"] = "set_range"
        at.run()
        assert not at.exception

    def test_policy_selectboxes_default_to_blank(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        self._select_set_range(at)
        assert at.selectbox(key="add_p_min_policy_Age").value is None
        assert at.selectbox(key="add_p_max_policy_Age").value is None

    def test_save_disabled_until_a_bound_is_entered(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        self._select_set_range(at)
        assert at.button(key="add_btn_Age").proto.disabled is True
        at.text_input(key="add_p_min_Age").set_value("5")
        at.run()
        assert at.button(key="add_btn_Age").proto.disabled is False

    def test_save_with_min_only_uses_default_clip(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        self._select_set_range(at)
        at.text_input(key="add_p_min_Age").set_value("5")
        at.run()
        at.button(key="add_btn_Age").click()
        at.run()
        assert not at.exception
        tfs = at.session_state["dictionary"].profiles["Age"].transformations
        assert len(tfs) == 1
        assert tfs[0].type == "set_range"
        assert tfs[0].params == {"min": "5"}

    def test_selected_policy_is_stored(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        self._select_set_range(at)
        at.text_input(key="add_p_min_Age").set_value("5")
        at.run()
        at.selectbox(key="add_p_min_policy_Age").set_value("null")
        at.run()
        at.button(key="add_btn_Age").click()
        at.run()
        assert not at.exception
        tfs = at.session_state["dictionary"].profiles["Age"].transformations
        assert tfs[0].params == {"min": "5", "min_policy": "null"}

    def test_bulk_apply_disabled_until_a_bound_is_entered(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        at.session_state["bulk_action"] = "set_range"
        at.run()
        assert not at.exception
        assert at.button(key="bulk_apply_btn").proto.disabled is True
        at.text_input(key="bulk_p_min").set_value("5")
        at.run()
        assert at.button(key="bulk_apply_btn").proto.disabled is False


class TestValidateValuesPrefill:
    """validate_values forms prefill allowed values from the column's data.

    Replaces the removed "Suggest allowed values from data" button: the type
    gate is gone, so any column with <=50 distinct values is prefilled,
    case-insensitively grouped to canonical forms.
    """

    def _load(self, at: AppTest) -> None:
        at.run()
        assert not at.exception
        at.file_uploader[0].set_value((FIXTURE.name, FIXTURE.read_bytes(), "text/csv"))
        at.run()
        assert not at.exception

    def _select_validate_values(self, at: AppTest, col: str = "Status") -> None:
        at.session_state[f"add_type_{col}"] = "validate_values"
        at.run()
        assert not at.exception

    def test_add_form_prefills_allowed_values_from_data(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        self._select_validate_values(at)
        # Status holds only active/inactive in the fixture, so both are prefilled.
        assert at.text_area(key="add_p_allowed_Status").value == "active\ninactive"

    def test_prefilled_values_save_into_the_transformation(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        self._select_validate_values(at)
        at.button(key="add_btn_Status").click()
        at.run()
        assert not at.exception
        tfs = at.session_state["dictionary"].profiles["Status"].transformations
        assert len(tfs) == 1
        assert tfs[0].type == "validate_values"
        assert tfs[0].params["allowed"] == ["active", "inactive"]
        assert tfs[0].params["on_mismatch"] == "flag"

    def test_add_form_prefills_numeric_code_column(self) -> None:
        """Type no longer gates the prefill: an integer-coded column prefills too."""
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        at.session_state["df"]["Enrollment Year"] = pd.Series(
            [2022, 2020, 2022, 2023, 2021, 2020, 2022, 2019, 2022, 2021, 2022, 2021, 2020, 2022],
            dtype="int64",
        )
        self._select_validate_values(at, "Enrollment Year")
        assert at.text_area(key="add_p_allowed_Enrollment Year").value == (
            "2019\n2020\n2021\n2022\n2023"
        )

    def test_add_form_shows_case_variants_caption(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        at.session_state["df"]["Status"] = [
            "active", "active", "Active", "inactive",
        ] + ["active"] * 10
        self._select_validate_values(at)
        assert at.text_area(key="add_p_allowed_Status").value == "active\ninactive"
        captions = [c.value for c in at.caption]
        assert any("Case variants grouped" in c and "Active" in c for c in captions)

    def test_add_form_explains_when_not_prefilled_over_cap(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        base = at.session_state["df"]
        big = pd.concat([base] * 5, ignore_index=True)
        big["Status"] = [f"status-{i}" for i in range(len(big))]
        at.session_state["df"] = big
        self._select_validate_values(at)
        assert at.text_area(key="add_p_allowed_Status").value == ""
        captions = [c.value for c in at.caption]
        assert any("Not prefilled" in c for c in captions)


class TestConvertTypePrefill:
    """convert_type forms preselect the column's detected canonical type.

    Mirrors the validate_values prefill: the first render of the add form
    seeds the target-type selectbox from the profile's detected type instead
    of falling back to the first CANONICAL_TYPES entry; user edits stick.
    """

    def _load(self, at: AppTest) -> None:
        at.run()
        assert not at.exception
        at.file_uploader[0].set_value((FIXTURE.name, FIXTURE.read_bytes(), "text/csv"))
        at.run()
        assert not at.exception

    def _select_convert_type(self, at: AppTest, col: str = "Age") -> None:
        at.session_state[f"add_type_{col}"] = "convert_type"
        at.run()
        assert not at.exception

    def test_add_form_preselects_detected_type(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        self._select_convert_type(at)
        detected = at.session_state["dictionary"].profiles["Age"].data_type
        # The unseeded selectbox default is CANONICAL_TYPES[0] ("boolean");
        # Age detects as "integer", so a match proves the seed took effect.
        assert detected == "integer"
        assert at.selectbox(key="add_p_target_Age").value == detected

    def test_prefilled_target_saves_into_the_transformation(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        self._select_convert_type(at)
        detected = at.session_state["dictionary"].profiles["Age"].data_type
        at.button(key="add_btn_Age").click()
        at.run()
        assert not at.exception
        tfs = at.session_state["dictionary"].profiles["Age"].transformations
        assert len(tfs) == 1
        assert tfs[0].type == "convert_type"
        assert tfs[0].params["data_type"] == detected

    def test_user_changed_target_overrides_prefill(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load(at)
        self._select_convert_type(at)
        at.selectbox(key="add_p_target_Age").set_value("float")
        at.run()
        at.button(key="add_btn_Age").click()
        at.run()
        assert not at.exception
        tfs = at.session_state["dictionary"].profiles["Age"].transformations
        assert tfs[0].type == "convert_type"
        assert tfs[0].params["data_type"] == "float"
