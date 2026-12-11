"""Tests for the per-column accordion (ColumnContextInput), ticket #53.

Covers the pure model helpers and the end-to-end UI vertical
(UI -> model -> pipeline -> audit -> persistence) for the two tracer
actions: trim and fill_null.
"""

from pathlib import Path

from streamlit.testing.v1 import AppTest

from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary
from datacleaner.ui.streamlit_app import (
    append_transformation,
    fill_null_transformation,
    move_transformation,
    remove_transformation,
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


class TestTransformationHelpers:
    """Pure model helpers used by the accordion's add/remove/reorder controls."""

    def test_fill_null_transformation_builds_params(self) -> None:
        tf = fill_null_transformation("unknown")
        assert tf.type == "fill_null"
        assert tf.params == {"strategy": "value", "value": "unknown"}

    def test_trim_transformation_has_no_params(self) -> None:
        tf = trim_transformation()
        assert tf.type == "trim"
        assert tf.params == {}

    def test_append_transformation(self) -> None:
        profile = ColumnProfile(source_name="c")
        append_transformation(profile, trim_transformation())
        assert len(profile.transformations) == 1
        assert profile.transformations[0].type == "trim"

    def test_move_transformation_reorders(self) -> None:
        profile = ColumnProfile(
            source_name="c",
            transformations=[trim_transformation(), fill_null_transformation(0)],
        )
        move_transformation(profile, 0, 1)
        assert [t.type for t in profile.transformations] == ["fill_null", "trim"]

    def test_move_transformation_ignores_out_of_range(self) -> None:
        profile = ColumnProfile(source_name="c", transformations=[trim_transformation()])
        move_transformation(profile, 0, 1)  # no element at index 1
        assert [t.type for t in profile.transformations] == ["trim"]

    def test_remove_transformation(self) -> None:
        profile = ColumnProfile(source_name="c", transformations=[trim_transformation()])
        remove_transformation(profile, 0)
        assert profile.transformations == []


class TestColumnContextAccordion:
    """End-to-end UI behavior of the per-column accordion."""

    def _load_fixture(self, at: AppTest) -> None:
        at.run()
        assert not at.exception
        at.file_uploader[0].set_value((FIXTURE.name, FIXTURE.read_bytes(), "text/csv"))
        at.run()
        assert not at.exception

    def test_accordion_renders_one_per_column(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load_fixture(at)
        accordion_labels = {exp.label for exp in at.expander}
        for column in SOURCE_COLUMNS:
            # Headings carry a collapsed summary (type · nulls · transformations),
            # so match on the "Column: <name>" prefix.
            assert any(
                label.startswith(f"Column: {column}")
                for label in accordion_labels
            ), f"missing accordion for {column}"

    def test_adding_fill_null_then_generate_reflects_in_output_and_audit(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load_fixture(at)

        # Configure fill_null(0) on Age through the accordion controls.
        at.session_state["add_type_Age"] = "fill_null"
        at.run()
        at.session_state["add_p_value_Age"] = "0"
        at.run()
        at.button(key="add_btn_Age").click()
        at.run()

        tfs = at.session_state["dictionary"].profiles["Age"].transformations
        assert len(tfs) == 1
        assert tfs[0].type == "fill_null"
        assert tfs[0].params["value"] == "0"

        # Run the pipeline through the UI.
        for btn in at.button:
            if btn.label == "Generate Final Results & Artifacts":
                btn.click()
                break
        at.run()
        assert not at.exception

        cleaned = at.session_state["cleaned"]
        # Every previously-missing Age cell is now filled (no NaNs remain).
        assert cleaned["Age"].isna().sum() == 0

        audit = at.session_state["audit_trail"]
        assert any(
            e["column"] == "Age" and e["action"] == "transformed"
            for e in audit["entries"]
        )

    def test_reorder_and_remove_transformations(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load_fixture(at)

        # Add trim then fill_null.
        at.session_state["add_type_Age"] = "trim"
        at.run()
        at.button(key="add_btn_Age").click()
        at.run()
        at.session_state["add_type_Age"] = "fill_null"
        at.run()
        at.session_state["add_p_value_Age"] = "0"
        at.run()
        at.button(key="add_btn_Age").click()
        at.run()

        tfs = at.session_state["dictionary"].profiles["Age"].transformations
        assert [t.type for t in tfs] == ["trim", "fill_null"]

        # Move fill_null (index 1) up.
        at.button(key="tf_up_Age_1").click()
        at.run()
        tfs = at.session_state["dictionary"].profiles["Age"].transformations
        assert [t.type for t in tfs] == ["fill_null", "trim"]

        # Remove the first transformation (fill_null): the first click only
        # arms the inline confirmation; the confirmed Delete removes it.
        at.button(key="tf_del_Age_0").click()
        at.run()
        tfs = at.session_state["dictionary"].profiles["Age"].transformations
        assert [t.type for t in tfs] == ["fill_null", "trim"]
        at.button(key="tf_del_yes_Age_0").click()
        at.run()
        tfs = at.session_state["dictionary"].profiles["Age"].transformations
        assert [t.type for t in tfs] == ["trim"]

    def test_persistence_round_trips_configured_transformations(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load_fixture(at)

        at.session_state["dictionary"].profiles["Age"].transformations.append(
            fill_null_transformation("0")
        )
        at.run()

        restored = DataDictionary.from_json(
            at.session_state["dictionary"].to_saved_json()
        )
        age = restored.get_profile("Age")
        assert len(age.transformations) == 1
        assert age.transformations[0].type == "fill_null"
        assert age.transformations[0].params["value"] == "0"
