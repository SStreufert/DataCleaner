"""Description add/edit flagged as an ``edit_descriptions`` transformation.

Adding or editing a column description is metadata-level work, but it must be
traceable like every other change: the report lists ``edit_descriptions`` under
transformations (name only) and the audit trail carries one entry per changed
column with ``original_value`` and ``new_value`` — mirroring
``standardize_column_names``.
"""

import pandas as pd

from datacleaner.adapters.pandas_adapter import PandasAdapter
from datacleaner.core.column_profiling import ColumnProfilingStep
from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary
from datacleaner.core.pipeline import CleaningPipeline, EditDescriptions
from datacleaner.core.report import Report
from datacleaner.core.run_stats import RunStats
from datacleaner.core.steps import description_edits
from datacleaner.ui.runner import PipelineSettings
from datacleaner.ui.streamlit_app import run_and_report

# The default pandas engine, handed to direct step.apply calls.
ENGINE = PandasAdapter()


def _dictionary(description: str = "") -> DataDictionary:
    dictionary = DataDictionary()
    dictionary.add_profile(
        ColumnProfile(
            source_name="age",
            standardized_name="age",
            data_type="integer",
            description=description,
        )
    )
    return dictionary


class TestDescriptionEditsHelper:
    def test_added_description_is_detected(self) -> None:
        dictionary = _dictionary()
        dictionary.get_profile("age").description = "Age in years"

        edits = description_edits(dictionary, {})

        assert edits == [{"column": "age", "original": "", "new": "Age in years"}]

    def test_edited_description_reports_previous_value(self) -> None:
        dictionary = _dictionary("Original text")
        dictionary.get_profile("age").description = "New text"

        edits = description_edits(dictionary, {"age": "Original text"})

        assert edits == [{"column": "age", "original": "Original text", "new": "New text"}]

    def test_unchanged_description_is_not_reported(self) -> None:
        dictionary = _dictionary("Same")

        assert description_edits(dictionary, {"age": "Same"}) == []

    def test_missing_baseline_entry_counts_as_added(self) -> None:
        dictionary = _dictionary("Written later")

        assert description_edits(dictionary, {"other": ""}) == [
            {"column": "age", "original": "", "new": "Written later"}
        ]

    def test_none_baseline_reports_nothing(self) -> None:
        dictionary = _dictionary("Some description")

        assert description_edits(dictionary, None) == []


class TestEditDescriptionsStep:
    def test_added_description_records_audit_entry(self) -> None:
        df = pd.DataFrame({"age": [22, 30]})
        dictionary = _dictionary()
        dictionary.get_profile("age").description = "Age in years"

        step = EditDescriptions({})
        cleaned = step.apply(df, dictionary, ENGINE)

        # Descriptions are metadata: the data is returned unchanged.
        pd.testing.assert_frame_equal(cleaned, df)
        assert step.audit_entries == [
            {
                "input_row_index": -1,
                "step": "edit_descriptions",
                "action": "edited",
                "column": "age",
                "original_value": "",
                "new_value": "Age in years",
                "reason": "Description added",
                "transformation": None,
            }
        ]
        assert step.params == {
            "description_edits": [{"column": "age", "original": "", "new": "Age in years"}]
        }

    def test_edited_description_records_original_and_new(self) -> None:
        df = pd.DataFrame({"age": [22]})
        dictionary = _dictionary("Old description")
        dictionary.get_profile("age").description = "New description"

        step = EditDescriptions({"age": "Old description"})
        step.apply(df, dictionary, ENGINE)

        entry = step.audit_entries[0]
        assert entry["original_value"] == "Old description"
        assert entry["new_value"] == "New description"
        assert entry["reason"] == "Description edited"

    def test_no_change_records_nothing(self) -> None:
        df = pd.DataFrame({"age": [22]})
        dictionary = _dictionary("Same")

        step = EditDescriptions({"age": "Same"})
        cleaned = step.apply(df, dictionary, ENGINE)

        assert step.audit_entries == []
        assert step.params == {"description_edits": []}
        pd.testing.assert_frame_equal(cleaned, df)

    def test_none_baseline_records_nothing(self) -> None:
        df = pd.DataFrame({"age": [22]})
        dictionary = _dictionary("Some description")

        step = EditDescriptions(None)
        step.apply(df, dictionary, ENGINE)

        assert step.audit_entries == []

    def test_net_change_only_one_entry_per_column(self) -> None:
        df = pd.DataFrame({"age": [22]})
        dictionary = _dictionary("First draft")
        dictionary.get_profile("age").description = "Final text"

        step = EditDescriptions({"age": "First draft"})
        step.apply(df, dictionary, ENGINE)

        assert len(step.audit_entries) == 1
        assert step.audit_entries[0]["original_value"] == "First draft"
        assert step.audit_entries[0]["new_value"] == "Final text"


class TestReportAndAuditTrail:
    def test_report_lists_edit_descriptions_when_it_happened(self) -> None:
        df = pd.DataFrame({"age": [22]})
        dictionary = _dictionary()
        dictionary.get_profile("age").description = "Age in years"

        pipeline = CleaningPipeline(dictionary)
        pipeline.add_step(EditDescriptions({}))
        pipeline.run(df)
        stats = RunStats.from_run(
            pipeline.get_audit_trail(verbose=False),
            pipeline.applied_steps,
            dictionary,
            input_columns=list(df.columns),
            input_rows=len(df),
            output_columns=list(df.columns),
        )
        report = Report.generate(df, dictionary, stats)

        assert report.machine_readable["transformations"] == ["edit_descriptions"]
        assert "edit_descriptions" in report.human_readable

    def test_report_omits_edit_descriptions_when_nothing_changed(self) -> None:
        df = pd.DataFrame({"age": [22]})
        dictionary = _dictionary("Baseline description")

        pipeline = CleaningPipeline(dictionary)
        pipeline.add_step(EditDescriptions({"age": "Baseline description"}))
        pipeline.run(df)
        stats = RunStats.from_run(
            pipeline.get_audit_trail(verbose=False),
            pipeline.applied_steps,
            dictionary,
            input_columns=list(df.columns),
            input_rows=len(df),
            output_columns=list(df.columns),
        )
        report = Report.generate(df, dictionary, stats)

        assert report.machine_readable["transformations"] == []

    def test_audit_trail_carries_description_entries(self) -> None:
        df = pd.DataFrame({"age": [22]})
        dictionary = _dictionary()
        dictionary.get_profile("age").description = "Age in years"

        pipeline = CleaningPipeline(dictionary)
        pipeline.add_step(EditDescriptions({}))
        pipeline.run(df)
        audit = pipeline.get_audit_trail(verbose=False)

        edited = [e for e in audit["entries"] if e["action"] == "edited"]
        assert len(edited) == 1
        assert edited[0]["original_value"] == ""
        assert edited[0]["new_value"] == "Age in years"
        # Non-transform actions are not aggregated (like renames).
        assert all(a["transformation"] != "edited" for a in audit["aggregated"])


class TestPipelineWiring:
    """The step is added by _cleaning_steps only when a description changed."""

    def test_report_flags_edited_description(self) -> None:
        df = pd.DataFrame({"Age": [22, 30]})
        dictionary = ColumnProfilingStep().profile(df)
        baseline = {name: "" for name in dictionary.profiles}
        dictionary.get_profile("Age").description = "Student age in years"

        _, report, audit = run_and_report(
            df, dictionary, PipelineSettings(description_baseline=baseline)
        )

        assert "edit_descriptions" in report.machine_readable["transformations"]
        edited = [e for e in audit["entries"] if e["action"] == "edited"]
        assert len(edited) == 1
        assert edited[0]["column"] == "Age"
        assert edited[0]["original_value"] == ""
        assert edited[0]["new_value"] == "Student age in years"

    def test_report_omits_edit_descriptions_without_edits(self) -> None:
        df = pd.DataFrame({"Age": [22, 30]})
        dictionary = ColumnProfilingStep().profile(df)
        baseline = {name: "" for name in dictionary.profiles}

        _, report, audit = run_and_report(
            df, dictionary, PipelineSettings(description_baseline=baseline)
        )

        assert "edit_descriptions" not in report.machine_readable["transformations"]
        assert all(e["action"] != "edited" for e in audit["entries"])

    def test_uploaded_descriptions_are_baseline_not_edits(self) -> None:
        # Simulates the upload path: the loaded descriptions become the
        # baseline captured alongside the dictionary, so generating results
        # right after an upload must not flag them as edits.
        df = pd.DataFrame({"Age": [22, 30]})
        dictionary = ColumnProfilingStep().profile(df)
        dictionary.get_profile("Age").description = "From uploaded file"
        baseline = {
            name: profile.description for name, profile in dictionary.profiles.items()
        }

        _, report, audit = run_and_report(
            df, dictionary, PipelineSettings(description_baseline=baseline)
        )

        assert "edit_descriptions" not in report.machine_readable["transformations"]
        assert all(e["action"] != "edited" for e in audit["entries"])

    def test_edit_relative_to_uploaded_baseline_is_flagged(self) -> None:
        df = pd.DataFrame({"Age": [22, 30]})
        dictionary = ColumnProfilingStep().profile(df)
        baseline = {"Age": "From uploaded file"}
        dictionary.get_profile("Age").description = "Edited after upload"

        _, report, audit = run_and_report(
            df, dictionary, PipelineSettings(description_baseline=baseline)
        )

        assert "edit_descriptions" in report.machine_readable["transformations"]
        edited = [e for e in audit["entries"] if e["action"] == "edited"]
        assert edited[0]["original_value"] == "From uploaded file"
        assert edited[0]["new_value"] == "Edited after upload"
