"""UI tests for editing existing transformations in the column accordion.

Covers the inline edit form (UI -> model) without a live browser, using the
AppTest harness (prior art in test_actions_ui_v1.py): the edit button, the
pre-filled parameter widgets (including the full allowed-values list), saving
in place, cancel, the set_range bound guard, and origin preservation.
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from datacleaner.core.data_dictionary import ColumnMetadata, ColumnProfile
from datacleaner.core.transformations import (
    set_range_transformation,
    validate_values_transformation,
)
from datacleaner.ui.transforms import replace_transformation

FIXTURE = Path(__file__).parent / "fixtures" / "messy_students.csv"
OTHER_FIXTURE = Path(__file__).parent / "fixtures" / "more_messy_students.csv"
APP_PATH = str(Path(__file__).parent.parent / "src" / "datacleaner" / "ui" / "streamlit_app.py")


def _load(at: AppTest) -> None:
    at.run()
    assert not at.exception
    at.file_uploader[0].set_value((FIXTURE.name, FIXTURE.read_bytes(), "text/csv"))
    at.run()
    assert not at.exception


def _seed_suggested_validate_values(at: AppTest, allowed: list[str]) -> None:
    """Append a validate_values transformation to the Status column profile."""
    profile = at.session_state["dictionary"].profiles["Status"]
    profile.transformations.append(
        validate_values_transformation(allowed=allowed, on_mismatch="flag")
    )
    at.run()
    assert not at.exception


class TestReplaceTransformation:
    """Unit tests for the replace_transformation model helper."""

    @staticmethod
    def _profile() -> ColumnProfile:
        return ColumnProfile(
            source_name="Status",
            data_type="string",
            source_data_type="object",
            transformations=[
                validate_values_transformation(allowed=["a"], on_mismatch="flag"),
                set_range_transformation(minimum=1),
            ],
            metadata=ColumnMetadata(data_type="string"),
        )

    def test_replaces_in_place_preserving_order(self) -> None:
        profile = self._profile()
        replacement = validate_values_transformation(allowed=["b"], on_mismatch="null")
        replace_transformation(profile, 0, replacement)
        assert len(profile.transformations) == 2
        assert profile.transformations[0].params["allowed"] == ["b"]
        assert profile.transformations[1].type == "set_range"

    def test_out_of_range_index_is_a_no_op(self) -> None:
        profile = self._profile()
        replacement = validate_values_transformation(allowed=["b"], on_mismatch="null")
        replace_transformation(profile, 5, replacement)
        replace_transformation(profile, -1, replacement)
        assert len(profile.transformations) == 2
        assert profile.transformations[0].params["allowed"] == ["a"]


class TestEditButtonAndForm:
    def _loaded(self) -> AppTest:
        at = AppTest.from_file(APP_PATH)
        _load(at)
        return at

    def test_edit_button_appears_for_each_transformation(self) -> None:
        at = self._loaded()
        _seed_suggested_validate_values(at, ["active", "graduated"])
        assert at.button(key="tf_edit_btn_Status_0")
        with pytest.raises(KeyError):
            at.button(key="tf_edit_btn_Status_1")

    def test_edit_form_prefills_full_allowed_list(self) -> None:
        allowed = ["active", "graduated", "withdrawn", "on leave", "unknown"]
        at = self._loaded()
        _seed_suggested_validate_values(at, allowed)
        # A second transformation so another row's controls can be checked.
        profile = at.session_state["dictionary"].profiles["Status"]
        profile.transformations.append(
            validate_values_transformation(allowed=["active"], on_mismatch="flag")
        )
        at.run()
        at.button(key="tf_edit_btn_Status_0").click()
        at.run()
        assert not at.exception
        # The entire list is visible in the edit form, untruncated.
        assert at.text_area(key="edit_p_allowed_Status_0").value == "\n".join(allowed)
        assert at.selectbox(key="edit_p_vv_policy_Status_0").value == "flag"
        # Edit mode is active: other rows' reorder/delete are disabled.
        assert at.button(key="tf_up_Status_1").disabled

    def test_cancel_discards_changes_and_leaves_edit_mode(self) -> None:
        at = self._loaded()
        _seed_suggested_validate_values(at, ["active", "graduated"])
        at.button(key="tf_edit_btn_Status_0").click()
        at.run()
        at.text_area(key="edit_p_allowed_Status_0").set_value("active\nwithdrawn")
        at.button(key="tf_edit_cancel_Status_0").click()
        at.run()
        assert not at.exception
        tfs = at.session_state["dictionary"].profiles["Status"].transformations
        assert tfs[0].params["allowed"] == ["active", "graduated"]
        assert "tf_edit_Status" not in at.session_state
        with pytest.raises(KeyError):
            at.text_area(key="edit_p_allowed_Status_0")

    def test_edit_empty_allowed_rule_prefills_from_data(self) -> None:
        """An empty allowed list (a no-op rule) seeds the edit form from the column's data."""
        at = self._loaded()
        profile = at.session_state["dictionary"].profiles["Status"]
        profile.transformations.append(
            validate_values_transformation(allowed=[], on_mismatch="flag")
        )
        at.run()
        at.button(key="tf_edit_btn_Status_0").click()
        at.run()
        assert not at.exception
        assert at.text_area(key="edit_p_allowed_Status_0").value == "active\ninactive"


class TestSaveEdits:
    def _editing(self, allowed: list[str]) -> AppTest:
        at = AppTest.from_file(APP_PATH)
        _load(at)
        _seed_suggested_validate_values(at, allowed)
        at.button(key="tf_edit_btn_Status_0").click()
        at.run()
        assert not at.exception
        return at

    def test_save_replaces_transformation_in_place(self) -> None:
        at = self._editing(["active", "graduated"])
        at.text_area(key="edit_p_allowed_Status_0").set_value("active\nwithdrawn\nunknown")
        at.selectbox(key="edit_p_vv_policy_Status_0").set_value("null")
        at.run()
        at.button(key="tf_edit_save_Status_0").click()
        at.run()
        assert not at.exception
        dictionary = at.session_state["dictionary"]
        tfs = dictionary.profiles["Status"].transformations
        assert len(tfs) == 1
        assert tfs[0].type == "validate_values"
        assert tfs[0].params["allowed"] == ["active", "withdrawn", "unknown"]
        assert tfs[0].params["on_mismatch"] == "null"
        assert dictionary.configured is True

    def test_save_preserves_origin(self) -> None:
        at = self._editing(["active", "graduated"])
        at.session_state["dictionary"].profiles["Status"].transformations[0].origin = (
            "auto_constraint"
        )
        at.text_area(key="edit_p_allowed_Status_0").set_value("active")
        at.run()
        at.button(key="tf_edit_save_Status_0").click()
        at.run()
        assert not at.exception
        tf = at.session_state["dictionary"].profiles["Status"].transformations[0]
        assert tf.origin == "auto_constraint"

    def test_save_preserves_surrounding_transformations(self) -> None:
        at = self._editing(["active", "graduated"])
        profile = at.session_state["dictionary"].profiles["Status"]
        profile.transformations.append(set_range_transformation(minimum=1, maximum=9))
        at.run()
        at.text_area(key="edit_p_allowed_Status_0").set_value("active")
        at.run()
        at.button(key="tf_edit_save_Status_0").click()
        at.run()
        assert not at.exception
        tfs = at.session_state["dictionary"].profiles["Status"].transformations
        assert len(tfs) == 2
        assert tfs[0].params["allowed"] == ["active"]
        assert tfs[1].type == "set_range"

    def test_second_edit_reseeds_from_saved_values(self) -> None:
        at = self._editing(["active", "graduated"])
        at.text_area(key="edit_p_allowed_Status_0").set_value("active\nwithdrawn")
        at.run()
        at.button(key="tf_edit_save_Status_0").click()
        at.run()
        at.button(key="tf_edit_btn_Status_0").click()
        at.run()
        assert not at.exception
        assert at.text_area(key="edit_p_allowed_Status_0").value == "active\nwithdrawn"


class TestSetRangeEditGuard:
    """The edit form mirrors the add-flow guard: set_range needs a bound."""

    def _editing(self) -> AppTest:
        at = AppTest.from_file(APP_PATH)
        _load(at)
        profile = at.session_state["dictionary"].profiles["Age"]
        profile.transformations.append(set_range_transformation(minimum="18", maximum="90"))
        at.run()
        at.button(key="tf_edit_btn_Age_0").click()
        at.run()
        assert not at.exception
        return at

    def test_form_prefills_bounds_and_policies(self) -> None:
        at = self._editing()
        assert at.text_input(key="edit_p_min_Age_0").value == "18"
        assert at.text_input(key="edit_p_max_Age_0").value == "90"

    def test_save_disabled_when_both_bounds_cleared(self) -> None:
        at = self._editing()
        assert at.button(key="tf_edit_save_Age_0").disabled is False
        at.text_input(key="edit_p_min_Age_0").set_value("")
        at.text_input(key="edit_p_max_Age_0").set_value("")
        at.run()
        assert at.button(key="tf_edit_save_Age_0").disabled is True

    def test_save_applies_edited_bound(self) -> None:
        at = self._editing()
        at.text_input(key="edit_p_min_Age_0").set_value("21")
        at.run()
        at.button(key="tf_edit_save_Age_0").click()
        at.run()
        assert not at.exception
        tf = at.session_state["dictionary"].profiles["Age"].transformations[0]
        assert tf.params["min"] == "21"
        assert tf.params["max"] == "90"


class TestEditStateReset:
    def test_new_data_file_clears_edit_state(self) -> None:
        at = AppTest.from_file(APP_PATH)
        _load(at)
        _seed_suggested_validate_values(at, ["active", "graduated"])
        at.button(key="tf_edit_btn_Status_0").click()
        at.run()
        assert "tf_edit_Status" in at.session_state
        at.file_uploader[0].set_value(
            (OTHER_FIXTURE.name, OTHER_FIXTURE.read_bytes(), "text/csv")
        )
        at.run()
        assert not at.exception
        assert "tf_edit_Status" not in at.session_state
        assert "edit_p_allowed_Status_0" not in at.session_state

    def test_reset_helper_clears_edit_keys(self) -> None:
        # Regression guard for the prefix list: edit keys must be cleared when
        # a fresh dictionary is loaded.
        at = AppTest.from_file(APP_PATH)
        _load(at)
        _seed_suggested_validate_values(at, ["active", "graduated"])
        at.button(key="tf_edit_btn_Status_0").click()
        at.run()
        # Run the reset inside the app's session via a fresh data load.
        at.file_uploader[0].set_value(
            (OTHER_FIXTURE.name, OTHER_FIXTURE.read_bytes(), "text/csv")
        )
        at.run()
        for key in ("tf_edit_Status", "edit_p_allowed_Status_0"):
            assert key not in at.session_state
