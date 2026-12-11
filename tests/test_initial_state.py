"""Issue #38: initial-state behavior (input = output).

A freshly auto-profiled DataDictionary is a draft: until the user configures
any cleaning rule (or loads an external dictionary), the pipeline must not
apply any cleaning steps, so the preview/cleaned output exactly matches the
raw input. The duplicate-handling checkbox stays an independent toggle.
"""

from pathlib import Path

import pandas as pd

from datacleaner.core.column_profiling import ColumnProfilingStep
from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary
from datacleaner.core.transformations import validate_values_transformation
from datacleaner.ui.runner import PipelineSettings
from datacleaner.ui.streamlit_app import (
    run_and_report,
    run_preview,
)

FIXTURE = Path(__file__).parent / "fixtures" / "messy_students.csv"


class TestConfiguredFlag:
    def test_manual_dictionary_is_configured_by_default(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="Age", standardized_name="age", data_type="integer")
        )

        assert dictionary.configured is True

    def test_profiled_dictionary_is_an_unconfigured_draft(self) -> None:
        df = pd.DataFrame({"Age": [22, 30]})

        dictionary = ColumnProfilingStep().profile(df)

        assert dictionary.configured is False

    def test_loaded_json_dictionary_is_configured(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(ColumnProfile(source_name="Age", data_type="integer"))

        restored = DataDictionary.from_json(dictionary.to_json())

        assert restored.configured is True

    def test_configured_is_not_serialized(self) -> None:
        dictionary = ColumnProfilingStep().profile(pd.DataFrame({"Age": [22]}))

        payload = dictionary.to_json()

        assert "configured" not in payload


class TestInitialStatePipeline:
    def test_preview_of_unconfigured_draft_matches_input(self) -> None:
        df = pd.DataFrame({"First Name": ["Alice", "Bob"], "Age": [22, None]})
        dictionary = ColumnProfilingStep().profile(df)

        preview, stats = run_preview(df, dictionary)

        pd.testing.assert_frame_equal(preview, df.head(10))
        assert stats.total_rows_dropped == 0
        assert stats.total_rows_transformed == 0
        assert stats.renames == ()
        assert stats.columns_type_converted == ()
        assert stats.columns_with_violations == ()
        assert all(impact.dropped == 0 for impact in stats.impact.values())

    def test_cleaned_output_of_unconfigured_draft_matches_input(self) -> None:
        df = pd.DataFrame({"First Name": ["Alice", "Bob"], "Age": [22, None]})
        dictionary = ColumnProfilingStep().profile(df)

        cleaned, report, audit = run_and_report(df, dictionary)

        pd.testing.assert_frame_equal(cleaned, df)
        assert report.machine_readable["transformations"] == []
        assert audit == {"entries": []}

    def test_unconfigured_draft_on_messy_students_matches_input(self) -> None:
        df = pd.read_csv(FIXTURE)
        dictionary = ColumnProfilingStep().profile(df)

        cleaned, report, _ = run_and_report(df, dictionary)

        pd.testing.assert_frame_equal(cleaned, df)
        assert report.machine_readable["transformations"] == []

    def test_deduplicate_checkbox_still_applies_to_unconfigured_draft(self) -> None:
        df = pd.DataFrame({"A": [1, 2, 2, 3]})
        dictionary = ColumnProfilingStep().profile(df)

        cleaned, report, _ = run_and_report(
            df, dictionary, PipelineSettings(deduplicate=True)
        )

        assert len(cleaned) == 3
        assert report.machine_readable["transformations"] == ["drop_duplicates"]

    def test_configured_dictionary_runs_full_pipeline(self) -> None:
        df = pd.read_csv(FIXTURE)
        dictionary = ColumnProfilingStep().profile(df)
        # Set standardized names (normally done by UI when "Standardize column names" is enabled)
        for name, profile in dictionary.profiles.items():
            if not profile.standardized_name:
                from datacleaner.core.column_profiling import _suggest_standardized_name
                profile.standardized_name = _suggest_standardized_name(name)
        dictionary.configured = True

        cleaned, report, _ = run_and_report(
            df, dictionary, PipelineSettings(standardize_columns=True)
        )

        assert list(cleaned.columns) == [
            "first_name",
            "last_name",
            "age",
            "gpa",
            "phone",
            "enrollment_year",
            "status",
        ]
        assert report.machine_readable["transformations"] == [
            "standardize_column_names",
            "apply_transformations",
        ]

    def test_preview_of_configured_dictionary_shows_changes(self) -> None:
        df = pd.read_csv(FIXTURE)
        dictionary = ColumnProfilingStep().profile(df)
        # Set standardized names (normally done by UI when "Standardize column names" is enabled)
        for name, profile in dictionary.profiles.items():
            if not profile.standardized_name:
                from datacleaner.core.column_profiling import _suggest_standardized_name
                profile.standardized_name = _suggest_standardized_name(name)
        # A drop-policy rule removes the three "inactive" rows.
        dictionary.get_profile("Status").transformations = [
            validate_values_transformation(["active"], on_mismatch="drop")
        ]
        dictionary.configured = True

        _, stats = run_preview(
            df, dictionary, PipelineSettings(standardize_columns=True)
        )

        assert stats.total_rows_dropped == 3
        assert len(stats.renames) == 7

    def test_editing_rules_then_reporting_applies_cleaning(self) -> None:
        df = pd.read_csv(FIXTURE)
        draft = ColumnProfilingStep().profile(df)
        # Authoring a rule (as the UI does) marks the dictionary configured.
        draft.get_profile("Status").transformations = [
            validate_values_transformation(["active"], on_mismatch="flag")
        ]
        draft.configured = True

        _, report, _ = run_and_report(
            df, draft, PipelineSettings(standardize_columns=True)
        )

        assert report.machine_readable["transformations"] == [
            "standardize_column_names",
            "apply_transformations",
        ]