"""App-level tests for data dictionary upload — the dictionary-load transition.

The apply policy's rules live on the model and are tested once in
tests/test_data_dictionary.py (TestApplyUpload). This file covers what the UI
does around it: loading replaces all settings for matching columns, blank
values overwrite, the extra-columns warning, and the saved-file provenance
(new / modified / identical).
"""

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from datacleaner.core.data_dictionary import (
    ColumnMetadata,
    ColumnProfile,
    DataDictionary,
)
from datacleaner.core.transformations import (
    Transformation,
    set_range_transformation,
    validate_regex_transformation,
    validate_values_transformation,
)
from datacleaner.ui.artifacts import DictionaryMetadata, dictionary_metadata

FIXTURE = Path(__file__).parent / "fixtures" / "messy_students.csv"
APP_PATH = str(Path(__file__).parent.parent / "src" / "datacleaner" / "ui" / "streamlit_app.py")


def build_uploaded() -> DataDictionary:
    """An external dictionary uploaded by the user."""
    dictionary = DataDictionary()
    dictionary.add_profile(
        ColumnProfile(
            source_name="Age",
            standardized_name="age_years",
            description="Uploaded Age",
            data_type="integer",
            transformations=[set_range_transformation(minimum=5.0, maximum=90.0)],
        )
    )
    dictionary.add_profile(
        ColumnProfile(
            source_name="Status",
            standardized_name="status",
            description="Uploaded Status",
            data_type="string",
            transformations=[
                validate_values_transformation(["active", "inactive"], on_mismatch="flag")
            ],
        )
    )
    return dictionary


def build_uploaded_with_extra_cols() -> DataDictionary:
    """An external dictionary with columns not in source data."""
    dictionary = DataDictionary()
    dictionary.add_profile(
        ColumnProfile(
            source_name="Age",
            standardized_name="age_years",
            description="Uploaded Age",
            data_type="integer",
        )
    )
    dictionary.add_profile(
        ColumnProfile(
            source_name="NonExistentColumn",
            standardized_name="non_existent",
            description="This column does not exist",
            data_type="string",
        )
    )
    dictionary.add_profile(
        ColumnProfile(
            source_name="AnotherMissing",
            standardized_name="another_missing",
            description="Another missing column",
            data_type="float",
        )
    )
    return dictionary


def build_uploaded_with_blank_fields() -> DataDictionary:
    """An external dictionary with blank standardized_name and description."""
    dictionary = DataDictionary()
    dictionary.add_profile(
        ColumnProfile(
            source_name="Age",
            standardized_name="",  # blank
            description="",  # blank
            data_type="integer",
            transformations=[set_range_transformation(minimum=5.0, maximum=90.0)],
        )
    )
    dictionary.add_profile(
        ColumnProfile(
            source_name="Status",
            standardized_name="status",
            description="Uploaded Status",
            data_type="string",
            transformations=[
                validate_values_transformation(["active", "inactive"], on_mismatch="flag")
            ],
        )
    )
    return dictionary


def _load_data(at: AppTest) -> None:
    at.file_uploader[0].set_value((FIXTURE.name, FIXTURE.read_bytes(), "text/csv"))
    at.run()
    assert not at.exception


def _upload_dictionary(at: AppTest, dictionary: DataDictionary, name: str = "dict.json") -> None:
    content = dictionary.to_json().encode("utf-8")
    at.file_uploader[1].set_value((name, content, "application/json"))
    at.run()
    assert not at.exception


def _dismiss_extra_columns_warning(at: AppTest) -> None:
    for btn in at.button:
        if btn.key == "dismiss_extra_columns_warning":
            btn.click()
            break
    else:
        pytest.fail("dismiss_extra_columns_warning button not found")
    at.run()
    assert not at.exception


class TestDictionaryUploadUI:
    def test_upload_replaces_all_settings_directly(self) -> None:
        """Loading a dictionary applies all settings for matching columns, ignoring extra columns."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load_data(at)
        _upload_dictionary(at, build_uploaded())

        # No conflict prompt shown. The bulk-mode selector is a segmented
        # control (not a radio), so no radio widgets should exist at all.
        assert len(at.radio) == 0, (
            f"Unexpected radio button(s): {[r.key for r in at.radio]}"
        )
        assert any(sc.key == "bulk_mode" for sc in at.segmented_control)
        assert any("Loaded DataDictionary" in str(s.value) for s in at.success)

        dictionary = at.session_state["dictionary"]
        # Uploaded dict has Age and Status - both in source, so both get updated settings
        # Auto-profiled dictionary had Age, Status, GPA
        # After upload: Age and Status get updated settings, GPA retains original auto-profiled settings
        assert "Age" in dictionary.profiles
        assert "Status" in dictionary.profiles
        assert "GPA" in dictionary.profiles  # Retained from original (not in uploaded)
        assert dictionary.configured is True

        # Age and Status should have uploaded's standardized_name and description
        age = dictionary.get_profile("Age")
        assert age.standardized_name == "age_years"
        assert age.description == "Uploaded Age"
        assert age.constraints.min_value == 5.0
        assert age.constraints.max_value == 90.0

        status = dictionary.get_profile("Status")
        assert status.standardized_name == "status"
        assert status.description == "Uploaded Status"

    def test_blank_fields_in_uploaded_overwrite_existing(self) -> None:
        """Blank standardized_name and description in uploaded overwrite existing values."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load_data(at)

        # First load a dictionary with some values
        first_upload = DataDictionary()
        first_upload.add_profile(
            ColumnProfile(
                source_name="Age",
                standardized_name="user_age",
                description="User's description",
                data_type="integer",
            )
        )
        first_upload.add_profile(
            ColumnProfile(source_name="GPA", data_type="float")
        )
        first_upload.configured = True
        _upload_dictionary(at, first_upload, name="dict1.json")
        at.run()

        # Now upload another dict with blank standardized_name for Age
        second_upload = build_uploaded_with_blank_fields()
        _upload_dictionary(at, second_upload, name="dict2.json")

        dictionary = at.session_state["dictionary"]
        age = dictionary.get_profile("Age")
        # Should overwrite with blank values
        assert age.standardized_name == ""
        assert age.description == ""

    def test_extra_columns_warning_shown_and_dismissed(self) -> None:
        """Test that extra columns warning appears and can be dismissed."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load_data(at)

        # Upload dictionary with extra columns
        _upload_dictionary(at, build_uploaded_with_extra_cols())

        # Warning should appear with extra column names
        assert len(at.warning) >= 1
        warning_msg = str(at.warning[0].value)
        assert "NonExistentColumn" in warning_msg
        assert "AnotherMissing" in warning_msg

        # Dismiss warning
        _dismiss_extra_columns_warning(at)

        # Warning should be gone after dismiss
        at.run()
        extra_warnings = [w for w in at.warning if "NonExistentColumn" in str(w.value)]
        assert len(extra_warnings) == 0

    def test_standardized_name_and_description_applied_from_upload(self) -> None:
        """Test that uploaded standardized_name and description are applied."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load_data(at)

        # Upload dictionary with specific standardized_name and description
        uploaded = build_uploaded()
        _upload_dictionary(at, uploaded)

        dictionary = at.session_state["dictionary"]
        age = dictionary.get_profile("Age")
        # standardized_name and description from uploaded should be applied
        assert age.standardized_name == "age_years"
        assert age.description == "Uploaded Age"

    def test_constraints_applied_from_upload(self) -> None:
        """Test that constraints from uploaded dictionary are applied."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load_data(at)

        uploaded = build_uploaded()
        _upload_dictionary(at, uploaded)

        dictionary = at.session_state["dictionary"]
        age = dictionary.get_profile("Age")
        # Constraints from uploaded should be applied
        assert age.constraints.min_value == 5.0
        assert age.constraints.max_value == 90.0

        status = dictionary.get_profile("Status")
        assert status.constraints.allowed_values == ["active", "inactive"]

    def test_all_fields_applied_from_upload(self) -> None:
        """Test that ALL fields from uploaded dictionary are applied, including those previously missing."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load_data(at)

        # Create uploaded dictionary with all fields set to specific values
        uploaded = DataDictionary()
        uploaded.add_profile(
            ColumnProfile(
                source_name="Age",
                standardized_name="age_years",
                description="Uploaded Age Description",
                unit="yrs",
                data_type="float",
                metadata=ColumnMetadata(
                    data_type="float",
                    distinct_count=5,
                    missing_count=2,
                    null_ratio=0.2,
                    min_value=1.0,
                    max_value=100.0,
                    pattern=r"^\d+$",
                    mean_value=50.0,
                    median_value=50.0,
                    mode_value=25,
                    type_distribution={"integer": 5},
                ),
                transformations=[
                    Transformation(type="drop_null", params={}),
                    Transformation(type="set_range", params={"min": 1.0, "max": 100.0, "min_policy": "clip", "max_policy": "clip"}),
                    Transformation(type="map_values", params={"mapping": {"1": "one"}}),
                    validate_regex_transformation(r"^\d+$", on_mismatch="flag"),
                    validate_values_transformation(["1", "2", "3"], on_mismatch="flag"),
                ],
            )
        )
        _upload_dictionary(at, uploaded)

        dictionary = at.session_state["dictionary"]
        age = dictionary.get_profile("Age")

        # All fields should be applied from uploaded
        assert age.standardized_name == "age_years"
        assert age.description == "Uploaded Age Description"
        assert age.unit == "yrs"
        assert age.data_type == "float"
        assert age.metadata.data_type == "float"
        assert age.metadata.distinct_count == 5
        assert age.metadata.missing_count == 2
        assert age.metadata.null_ratio == 0.2
        assert len(age.transformations) == 5
        assert age.transformations[0].type == "drop_null"
        assert age.transformations[0].params == {}
        assert age.transformations[1].type == "set_range"
        assert age.transformations[1].params == {"min": 1.0, "max": 100.0, "min_policy": "clip", "max_policy": "clip"}
        assert age.transformations[2].type == "map_values"
        assert age.transformations[2].params == {"mapping": {"1": "one"}}
        # The derived constraints summary mirrors the validate transformations.
        assert age.constraints.min_value == 1.0
        assert age.constraints.max_value == 100.0
        assert age.constraints.regex == r"^\d+$"
        assert age.constraints.allowed_values == ["1", "2", "3"]


class TestDictionaryProvenanceUI:
    """Saved dictionary files carry run provenance and a new/modified/identical status."""

    def _generate_results(self, at: AppTest) -> None:
        for btn in at.button:
            if btn.label == "Generate Final Results & Artifacts":
                btn.click()
                break
        else:
            pytest.fail("Generate Final Results & Artifacts button not found")
        at.run()
        assert not at.exception

    def _dict_meta(self, at: AppTest) -> DictionaryMetadata:
        """Compose the provenance stamp the app builds for the dictionary download."""
        return dictionary_metadata(
            at.session_state["run_metadata"],
            at.session_state["dictionary"],
            at.session_state["input_dictionary"],
        )

    def test_input_dictionary_stored_for_provenance(self) -> None:
        """The parsed uploaded dictionary is kept in session state for the status comparison."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load_data(at)
        assert at.session_state["input_dictionary"] is None

        _upload_dictionary(at, build_uploaded(), name="seed_rules.json")

        stored = at.session_state["input_dictionary"]
        assert stored is not None
        assert set(stored.profiles) == {"Age", "Status"}

    def test_run_metadata_stored_at_generation(self) -> None:
        """Generation stamps the run provenance used by all saved files."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load_data(at)
        _upload_dictionary(at, build_uploaded(), name="seed_rules.json")
        self._generate_results(at)

        run_meta = at.session_state["run_metadata"]
        assert run_meta["source_data_file"] == FIXTURE.name
        assert run_meta["input_data_dictionary_file"] == "seed_rules.json"
        assert run_meta["run_timestamp"] == at.session_state["artifact_timestamp"]

    def test_status_new_without_upload(self) -> None:
        """No uploaded dictionary → the saved file is stamped 'new'."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load_data(at)
        self._generate_results(at)

        meta = self._dict_meta(at)

        assert meta["source_data_file"] == FIXTURE.name
        assert meta["input_data_dictionary_file"] == ""
        assert meta["dictionary_status"] == "new"

    def test_status_identical_for_round_trip_upload(self) -> None:
        """Re-uploading the current dictionary unchanged and downloading → 'identical'."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load_data(at)
        snapshot = at.session_state["dictionary"].to_saved_json()
        _upload_dictionary(at, DataDictionary.from_json(snapshot), name="round_trip.json")
        self._generate_results(at)

        meta = self._dict_meta(at)

        assert meta["input_data_dictionary_file"] == "round_trip.json"
        assert meta["dictionary_status"] == "identical"

    def test_status_modified_for_partial_upload(self) -> None:
        """A partial input dictionary (auto-profiled columns retained) → 'modified'."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load_data(at)
        _upload_dictionary(at, build_uploaded(), name="seed_rules.json")
        self._generate_results(at)

        meta = self._dict_meta(at)

        assert meta["dictionary_status"] == "modified"

    def test_status_modified_after_editing_uploaded_rules(self) -> None:
        """Editing an uploaded rule before generating marks the file 'modified'."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load_data(at)
        _upload_dictionary(at, build_uploaded(), name="seed_rules.json")
        at.session_state["dictionary"].get_profile("Age").description = "Edited"
        self._generate_results(at)

        meta = self._dict_meta(at)

        assert meta["dictionary_status"] == "modified"

    def test_dictionary_download_composes_metadata_first(self) -> None:
        """The exported dictionary text opens with the metadata section."""
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load_data(at)
        _upload_dictionary(at, build_uploaded(), name="seed_rules.json")
        self._generate_results(at)

        meta = self._dict_meta(at)
        exported = json.loads(at.session_state["dictionary"].to_saved_json(metadata=meta))

        assert next(iter(exported.keys())) == "metadata"
        assert exported["metadata"] == meta
        assert exported["metadata"]["dictionary_status"] == "modified"
