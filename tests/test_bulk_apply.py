"""Tests for bulk-apply transformation panel (ticket #55).

Covers the pure model helpers (select_columns_by_type, select_columns_by_pattern,
bulk_apply_transformation) and the end-to-end UI vertical (UI -> model -> pipeline -> audit -> persistence).
"""

import logging
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary
from datacleaner.core.transformations import Condition
from datacleaner.ui.streamlit_app import (
    bulk_apply_transformation,
    fill_null_transformation,
    map_values_transformation,
    select_columns_by_pattern,
    select_columns_by_type,
    trim_transformation,
)

FIXTURE = Path(__file__).parent / "fixtures" / "messy_students.csv"
APP_PATH = str(Path(__file__).parent.parent / "src" / "datacleaner" / "ui" / "streamlit_app.py")

SOURCE_COLUMNS = [
    "First Name",
    "Last Name",
    "Age",
    "GPA",
    "Phone",
    "Enrollment Year",
    "Status",
]


def _make_dictionary() -> DataDictionary:
    """Build a DataDictionary matching the fixture columns."""
    d = DataDictionary()
    for name in SOURCE_COLUMNS:
        d.add_profile(ColumnProfile(source_name=name, data_type="string"))
    d.profiles["Age"].data_type = "integer"
    d.profiles["GPA"].data_type = "float"
    d.configured = True
    return d


class TestSelectColumnsByType:
    """Pure helpers for selecting columns by data type."""

    def test_select_columns_by_type_returns_matching(self) -> None:
        d = _make_dictionary()
        result = select_columns_by_type(d, "integer")
        assert result == ["Age"]

    def test_select_columns_by_type_returns_multiple(self) -> None:
        d = _make_dictionary()
        result = select_columns_by_type(d, "string")
        assert "First Name" in result
        assert "Last Name" in result
        assert "Phone" in result
        assert "Status" in result
        assert "Age" not in result

    def test_select_columns_by_type_empty_when_no_match(self) -> None:
        d = _make_dictionary()
        result = select_columns_by_type(d, "datetime")
        assert result == []

    def test_select_columns_by_type_empty_dict(self) -> None:
        d = DataDictionary()
        result = select_columns_by_type(d, "string")
        assert result == []


class TestSelectColumnsByPattern:
    """Pure helpers for selecting columns by name regex pattern."""

    def test_select_columns_by_pattern_matches_regex(self) -> None:
        d = _make_dictionary()
        result = select_columns_by_pattern(d, "Name")
        assert result == ["First Name", "Last Name"]

    def test_select_columns_by_pattern_no_match(self) -> None:
        d = _make_dictionary()
        result = select_columns_by_pattern(d, "ZZZZZ")
        assert result == []

    def test_select_columns_by_pattern_case_insensitive_hint(self) -> None:
        d = _make_dictionary()
        result = select_columns_by_pattern(d, "phone")
        assert result == []

    def test_select_columns_by_pattern_empty_dict(self) -> None:
        d = DataDictionary()
        result = select_columns_by_pattern(d, ".*")
        assert result == []

    def test_select_columns_by_pattern_invalid_regex(self) -> None:
        d = _make_dictionary()
        result = select_columns_by_pattern(d, "[invalid")
        assert result == []


class TestBulkApplyTransformation:
    """Pure model helper that copies a transformation to selected columns."""

    def test_bulk_apply_adds_trim_to_multiple_columns(self) -> None:
        d = _make_dictionary()
        bulk_apply_transformation(d, ["First Name", "Last Name"], trim_transformation())
        assert len(d.profiles["First Name"].transformations) == 1
        assert len(d.profiles["Last Name"].transformations) == 1
        assert d.profiles["First Name"].transformations[0].type == "trim"
        assert d.profiles["Last Name"].transformations[0].type == "trim"

    def test_bulk_apply_appends_to_existing_transformations(self) -> None:
        d = _make_dictionary()
        d.profiles["Age"].transformations.append(trim_transformation())
        bulk_apply_transformation(d, ["Age"], fill_null_transformation("0"))
        tfs = d.profiles["Age"].transformations
        assert len(tfs) == 2
        assert tfs[0].type == "trim"
        assert tfs[1].type == "fill_null"

    def test_bulk_apply_noop_on_empty_selection(self) -> None:
        d = _make_dictionary()
        bulk_apply_transformation(d, [], trim_transformation())
        for profile in d.profiles.values():
            assert profile.transformations == []

    def test_bulk_apply_creates_independent_copies(self) -> None:
        d = _make_dictionary()
        bulk_apply_transformation(d, ["Age", "GPA"], trim_transformation())
        d.profiles["Age"].transformations.clear()
        assert len(d.profiles["GPA"].transformations) == 1

    def test_bulk_apply_marks_dictionary_configured(self) -> None:
        d = _make_dictionary()
        d.configured = False
        bulk_apply_transformation(d, ["Age"], trim_transformation())
        assert d.configured is True

    def test_bulk_apply_with_conditions(self) -> None:
        d = _make_dictionary()
        tf = fill_null_transformation("N/A", conditions=[Condition(operator="is_null")])
        bulk_apply_transformation(d, ["Age", "GPA"], tf)
        assert d.profiles["Age"].transformations[0].conditions[0].operator == "is_null"
        assert d.profiles["GPA"].transformations[0].conditions[0].operator == "is_null"

    def test_bulk_apply_persistence_round_trip(self) -> None:
        d = _make_dictionary()
        bulk_apply_transformation(d, ["Age", "GPA"], trim_transformation())
        json_text = d.to_saved_json()
        restored = DataDictionary.from_json(json_text)
        assert len(restored.profiles["Age"].transformations) == 1
        assert restored.profiles["Age"].transformations[0].type == "trim"
        assert len(restored.profiles["GPA"].transformations) == 1
        assert restored.profiles["GPA"].transformations[0].type == "trim"

    def test_bulk_apply_map_values_to_multiple_columns(self) -> None:
        d = _make_dictionary()
        tf = map_values_transformation({"9": None, "999": "missing"})
        bulk_apply_transformation(d, ["Age", "GPA"], tf)
        assert len(d.profiles["Age"].transformations) == 1
        assert len(d.profiles["GPA"].transformations) == 1
        assert d.profiles["Age"].transformations[0].type == "map_values"
        assert d.profiles["Age"].transformations[0].params["mapping"] == {"9": None, "999": "missing"}


class TestBulkApplyUITrigger:
    """End-to-end UI test: bulk-apply via the panel triggers a real run."""

    def _load_fixture(self, at: AppTest) -> None:
        at.run()
        assert not at.exception
        at.file_uploader[0].set_value((FIXTURE.name, FIXTURE.read_bytes(), "text/csv"))
        at.run()
        assert not at.exception

    def test_bulk_apply_button_applies_trim_to_all_string_columns(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load_fixture(at)

        # Set up bulk-apply state
        at.session_state["bulk_mode"] = "by_type"
        at.session_state["bulk_type"] = "string"
        at.session_state["bulk_action"] = "trim"
        at.run()

        # Trigger bulk apply
        at.button(key="bulk_apply_btn").click()
        at.run()

        # Verify string columns got trim
        for col in ["First Name", "Last Name", "Phone", "Status"]:
            tfs = at.session_state["dictionary"].profiles[col].transformations
            assert any(t.type == "trim" for t in tfs), f"trim missing from {col}"

        # Verify non-string columns did NOT get trim
        assert at.session_state["dictionary"].profiles["Age"].transformations == []

    def test_bulk_apply_by_pattern_applies_to_matching_columns(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load_fixture(at)

        at.session_state["bulk_mode"] = "by_pattern"
        at.session_state["bulk_pattern"] = "Name"
        at.session_state["bulk_action"] = "trim"
        at.run()

        at.button(key="bulk_apply_btn").click()
        at.run()

        assert len(at.session_state["dictionary"].profiles["First Name"].transformations) == 1
        assert len(at.session_state["dictionary"].profiles["Last Name"].transformations) == 1
        assert at.session_state["dictionary"].profiles["Age"].transformations == []

    def test_bulk_apply_end_to_end_run(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load_fixture(at)

        # Bulk-apply fill_null("unknown") to string columns
        at.session_state["bulk_mode"] = "by_type"
        at.session_state["bulk_type"] = "string"
        at.session_state["bulk_action"] = "fill_null"
        at.session_state["bulk_p_value"] = "unknown"
        at.run()

        at.button(key="bulk_apply_btn").click()
        at.run()

        # Enable standardize_columns so the Generate Final Results & Artifacts button appears
        at.session_state["standardize_columns"] = True
        at.session_state["standardize_columns_checkbox"] = True
        at.run()

        # Run the pipeline
        for btn in at.button:
            if btn.label == "Generate Final Results & Artifacts":
                btn.click()
                break
        at.run()
        assert not at.exception
        assert at.session_state["cleaned"] is not None

    def test_bulk_apply_multi_select_applies_to_chosen_columns(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load_fixture(at)

        # Set up multi-select mode with specific columns
        at.session_state["bulk_mode"] = "multi_select"
        at.session_state["bulk_columns"] = ["Age", "GPA"]
        at.session_state["bulk_action"] = "trim"
        at.run()

        at.button(key="bulk_apply_btn").click()
        at.run()

        # Selected columns got trim
        assert len(at.session_state["dictionary"].profiles["Age"].transformations) == 1
        assert len(at.session_state["dictionary"].profiles["GPA"].transformations) == 1
        assert at.session_state["dictionary"].profiles["Age"].transformations[0].type == "trim"
        assert at.session_state["dictionary"].profiles["GPA"].transformations[0].type == "trim"

        # Non-selected columns did NOT get trim
        assert at.session_state["dictionary"].profiles["First Name"].transformations == []
        assert at.session_state["dictionary"].profiles["Phone"].transformations == []

    def test_bulk_apply_map_values_via_panel(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load_fixture(at)

        at.session_state["bulk_mode"] = "by_type"
        at.session_state["bulk_type"] = "integer"
        at.session_state["bulk_action"] = "map_values"
        at.session_state["bulk_p_mapping"] = '{"9": null, "999": "missing"}'
        at.run()

        at.button(key="bulk_apply_btn").click()
        at.run()

        # Integer columns got map_values
        assert len(at.session_state["dictionary"].profiles["Age"].transformations) == 1
        assert at.session_state["dictionary"].profiles["Age"].transformations[0].type == "map_values"
        assert at.session_state["dictionary"].profiles["Age"].transformations[0].params["mapping"] == {"9": None, "999": "missing"}

        # Non-integer columns did NOT get map_values
        assert at.session_state["dictionary"].profiles["First Name"].transformations == []

    def test_bulk_apply_reset_does_not_conflict_with_widget_defaults(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Regression: the post-apply form reset must not write widget keys that the
        widgets also initialize with a default (Streamlit Session State API conflict,
        ticket: 'bulk_mode was created with a default value but also had its value set
        via the Session State API').

        Drives the real user flow: upload CSV -> pick type/action -> click Apply.
        """
        import streamlit.elements.lib.policies as st_policies

        class _CaptureHandler(logging.Handler):
            def __init__(self) -> None:
                super().__init__()
                self.records: list[logging.LogRecord] = []

            def emit(self, record: logging.LogRecord) -> None:
                self.records.append(record)

        # The duplicate-state warning is displayed once per process; reset it so
        # this test observes it independently of test order.
        monkeypatch.setattr(st_policies, "_shown_default_value_warning", False)
        handler = _CaptureHandler()
        policies_logger = logging.getLogger("streamlit.elements.lib.policies")
        policies_logger.addHandler(handler)
        try:
            at = AppTest.from_file(APP_PATH)
            self._load_fixture(at)

            # Reset the one-shot flag again: the fixture-upload runs must not
            # consume it before the click run below.
            monkeypatch.setattr(st_policies, "_shown_default_value_warning", False)

            at.selectbox(key="bulk_type").set_value("string")
            at.selectbox(key="bulk_action").set_value("trim")
            at.button(key="bulk_apply_btn").click()
            at.run()
            assert not at.exception

            # Trim landed on string columns (callback actually ran).
            assert any(
                t.type == "trim"
                for t in at.session_state["dictionary"].profiles["First Name"].transformations
            )
        finally:
            policies_logger.removeHandler(handler)

        conflicts = [r for r in handler.records if "Session State API" in r.getMessage()]
        assert conflicts == [], (
            "Widget keys were written via the Session State API while their widgets "
            "also declare defaults:\n"
            + "\n".join(r.getMessage() for r in conflicts)
        )

    def test_bulk_apply_form_resets_after_apply(self) -> None:
        """Regression: after a successful bulk apply the form must reset to its
        defaults (mode back to Data type, action back to placeholder, column
        selection cleared) so the user starts a fresh transformation.
        """
        at = AppTest.from_file(APP_PATH)
        self._load_fixture(at)

        at.segmented_control(key="bulk_mode").set_value("multi_select")
        at.run()
        at.multiselect(key="bulk_columns").set_value(["Age", "GPA"])
        at.selectbox(key="bulk_action").set_value("trim")
        at.button(key="bulk_apply_btn").click()
        at.run()

        # The transformation was applied to the chosen columns.
        assert len(at.session_state["dictionary"].profiles["Age"].transformations) == 1
        assert len(at.session_state["dictionary"].profiles["GPA"].transformations) == 1

        # The form reset to its defaults. (bulk_columns is mode-dependent and
        # disappears once mode resets to by_type, so check session_state instead:
        # a reset widget leaves no stale user value behind.)
        assert at.segmented_control(key="bulk_mode").value == "by_type", (
            f"bulk_mode did not reset: {at.segmented_control(key='bulk_mode').value!r}"
        )
        assert at.selectbox(key="bulk_action").value is None, (
            f"bulk_action did not reset: {at.selectbox(key='bulk_action').value!r}"
        )
        assert "bulk_columns" not in at.session_state or (
            at.session_state["bulk_columns"] == []
        ), f"bulk_columns did not reset: {at.session_state['bulk_columns']!r}"
