"""Tests for Results freshness: Generate Final Results & Artifacts gating and the stale banner.

The Generate Final Results & Artifacts button is enabled only when there are no results yet or the
Data Definitions section changed since the last generation; the Results section
shows a non-blocking warning banner while results are stale.
"""

import json
from pathlib import Path

import streamlit as st
from streamlit.testing.v1 import AppTest

from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary
from datacleaner.core.transformations import trim_transformation
from datacleaner.ui.session import definitions_signature
from datacleaner.ui.transforms import append_transformation

APP_PATH = str(Path(__file__).parent.parent / "src" / "datacleaner" / "ui" / "streamlit_app.py")
FIXTURE = Path(__file__).parent / "fixtures" / "messy_students.csv"

STALE_TEXT = "Data Definitions changed since these results"


from streamlit.testing.v1.element_tree import Button


def _generate_button(at: AppTest) -> Button:
    """Return the Generate Final Results & Artifacts button element."""
    for btn in at.button:
        if btn.label == "Generate Final Results & Artifacts":
            return btn
    raise AssertionError("Generate Final Results & Artifacts button not found")


def _generate_results(at: AppTest) -> None:
    """Click Generate Final Results & Artifacts and let the app rerun."""
    _generate_button(at).click()
    at.run()


def _sample_dictionary() -> DataDictionary:
    """Build a minimal two-column dictionary for signature unit tests."""
    dictionary = DataDictionary()
    dictionary.add_profile(
        ColumnProfile(source_name="Name", standardized_name="name", data_type="string")
    )
    dictionary.add_profile(
        ColumnProfile(source_name="Age", standardized_name="age", data_type="integer")
    )
    return dictionary


class TestDefinitionsSignature:
    """Unit tests for the canonical definitions signature."""

    def test_signature_is_stable_for_unchanged_dictionary(self) -> None:
        dictionary = _sample_dictionary()
        first = definitions_signature(dictionary)
        second = definitions_signature(dictionary)
        assert first is not None
        assert first == second

    def test_signature_changes_when_description_edited(self) -> None:
        dictionary = _sample_dictionary()
        before = definitions_signature(dictionary)
        dictionary.profiles["Age"].description = "Age in years"
        assert definitions_signature(dictionary) != before

    def test_signature_changes_when_transformation_added(self) -> None:
        dictionary = _sample_dictionary()
        before = definitions_signature(dictionary)
        append_transformation(dictionary.profiles["Age"], trim_transformation())
        assert definitions_signature(dictionary) != before

    def test_signature_ignores_config_only_changes(self) -> None:
        before = _sample_dictionary()
        after = _sample_dictionary()
        after.config.remove_duplicates = True
        after.config.standardize_column_names = True
        assert definitions_signature(before) == definitions_signature(after)

    def test_signature_changes_when_global_setting_flag_toggles(self) -> None:
        dictionary = _sample_dictionary()
        before = definitions_signature(dictionary)
        try:
            st.session_state["deduplicate"] = True
            assert definitions_signature(dictionary) != before
        finally:
            st.session_state["deduplicate"] = False

    def test_signature_is_none_for_missing_dictionary(self) -> None:
        assert definitions_signature(None) is None

    def test_signature_uses_stable_json_serialization(self) -> None:
        """Two structurally identical dictionaries must hash identically."""
        payload = json.loads(_sample_dictionary().to_json())
        rebuilt = DataDictionary.from_json(json.dumps(payload))
        assert definitions_signature(_sample_dictionary()) == definitions_signature(rebuilt)


class TestGenerateResultsFreshness:
    """AppTest flows for button gating and the Results staleness banner."""

    def _upload_fixture(self, at: AppTest) -> None:
        at.file_uploader[0].set_value((FIXTURE.name, FIXTURE.read_bytes(), "text/csv"))
        at.run()
        assert not at.exception

    def test_generate_button_enabled_before_results(self) -> None:
        at = AppTest.from_file(APP_PATH)
        at.run()
        assert not at.exception
        self._upload_fixture(at)
        assert not _generate_button(at).disabled

    def test_generate_button_disabled_after_generation(self) -> None:
        at = AppTest.from_file(APP_PATH)
        at.run()
        self._upload_fixture(at)
        _generate_results(at)
        assert not at.exception
        assert _generate_button(at).disabled
        assert not any(STALE_TEXT in str(w.value) for w in at.warning)

    def test_definition_edit_enables_button_and_shows_stale_banner(self) -> None:
        at = AppTest.from_file(APP_PATH)
        at.run()
        self._upload_fixture(at)
        _generate_results(at)
        assert _generate_button(at).disabled

        at.text_area(key="desc_Age").set_value("Age in years")
        at.run()
        assert not at.exception
        assert not _generate_button(at).disabled
        assert any(STALE_TEXT in str(w.value) for w in at.warning)

    def test_regenerating_clears_stale_banner(self) -> None:
        at = AppTest.from_file(APP_PATH)
        at.run()
        self._upload_fixture(at)
        _generate_results(at)
        at.text_area(key="desc_Age").set_value("Age in years")
        at.run()
        assert any(STALE_TEXT in str(w.value) for w in at.warning)

        _generate_results(at)
        assert not at.exception
        assert _generate_button(at).disabled
        assert not any(STALE_TEXT in str(w.value) for w in at.warning)

    def test_global_setting_toggle_enables_button_and_shows_stale_banner(self) -> None:
        at = AppTest.from_file(APP_PATH)
        at.run()
        self._upload_fixture(at)
        _generate_results(at)
        assert _generate_button(at).disabled

        at.checkbox(key="deduplicate_checkbox").set_value(True)
        at.run()
        assert not at.exception
        assert not _generate_button(at).disabled
        assert any(STALE_TEXT in str(w.value) for w in at.warning)

    def test_new_data_upload_resets_results_and_enables_button(self) -> None:
        at = AppTest.from_file(APP_PATH)
        at.run()
        self._upload_fixture(at)
        _generate_results(at)
        assert _generate_button(at).disabled

        # Upload the same content under a different file name: the app treats
        # it as new input, resets all results, and the button enables again.
        at.file_uploader[0].set_value(
            ("messy_students_v2.csv", FIXTURE.read_bytes(), "text/csv")
        )
        at.run()
        assert not at.exception
        assert not _generate_button(at).disabled
