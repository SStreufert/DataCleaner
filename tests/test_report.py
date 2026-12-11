"""Tests for the Report generator."""

import json
from typing import Any, cast

import pandas as pd
import pytest

from datacleaner.core.data_dictionary import (
    ColumnProfile,
    DataDictionary,
    Transformation,
)
from datacleaner.core.pipeline import (
    CleaningPipeline,
    Duplicate,
    StandardizedColumnName,
    TypeConversion,
)
from datacleaner.core.report import Report
from datacleaner.core.run_stats import RunStats
from datacleaner.core.steps import AuditTrail, TransformationStep
from datacleaner.core.transformations import (
    set_range_transformation,
    validate_values_transformation,
)


def _stats(
    applied_steps: list[dict[str, Any]] | None = None,
    audit: AuditTrail | None = None,
    df: pd.DataFrame | None = None,
    dictionary: DataDictionary | None = None,
) -> RunStats:
    """Build RunStats for Report.generate calls that don't care about run stats."""
    frame = df if df is not None else pd.DataFrame()
    return RunStats.from_run(
        audit if audit is not None else cast(AuditTrail, {"entries": []}),
        applied_steps or [],
        dictionary if dictionary is not None else DataDictionary(),
        input_columns=[str(c) for c in frame.columns],
        input_rows=len(frame),
        output_columns=[str(c) for c in frame.columns],
    )


class TestReport:
    def test_report_struct_has_human_readable_and_machine_readable(self) -> None:
        report = Report(
            human_readable="Test report",
            machine_readable={"transformations": [], "column_stats": {}, "warnings": []},
        )
        assert report.human_readable == "Test report"
        assert report.machine_readable == {
            "transformations": [],
            "column_stats": {},
            "warnings": [],
        }

    def test_machine_readable_has_required_keys(self) -> None:
        report = Report(
            human_readable="",
            machine_readable={"transformations": [], "column_stats": {}, "warnings": []},
        )
        machine = report.machine_readable
        assert "transformations" in machine
        assert "column_stats" in machine
        assert "warnings" in machine

    def test_generate_accepts_cleaned_dataframe_dictionary_and_run_stats(self) -> None:
        df = pd.DataFrame({"first_name": ["Alice"], "age": [22]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="first_name", standardized_name="first_name", data_type="string")
        )
        dictionary.add_profile(
            ColumnProfile(source_name="age", standardized_name="age", data_type="integer")
        )
        applied_steps = [
            {"step": "standardize_column_names", "params": {}},
            {"step": "drop_missing_values", "params": {}},
            {"step": "convert_types", "params": {}},
            {"step": "drop_duplicates", "params": {}},
        ]

        report = Report.generate(df, dictionary, _stats(applied_steps, df=df, dictionary=dictionary))

        assert isinstance(report, Report)
        assert isinstance(report.human_readable, str)
        assert isinstance(report.machine_readable, dict)

    def test_generate_machine_readable_transformations_from_run_stats(self) -> None:
        df = pd.DataFrame({"first_name": ["Alice"], "age": [22]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="first_name", standardized_name="first_name", data_type="string")
        )
        dictionary.add_profile(
            ColumnProfile(source_name="age", standardized_name="age", data_type="integer")
        )
        applied_steps = [
            {"step": "standardize_column_names", "params": {}},
            {"step": "drop_missing_values", "params": {}},
            {"step": "convert_types", "params": {}},
        ]

        report = Report.generate(df, dictionary, _stats(applied_steps, df=df, dictionary=dictionary))

        assert report.machine_readable["transformations"] == [
            "standardize_column_names",
            "drop_missing_values",
            "convert_types",
        ]

    def test_generate_machine_readable_warnings_from_violations(self) -> None:
        df = pd.DataFrame({"first_name": ["Alice"], "age": [22]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="first_name", standardized_name="first_name", data_type="string")
        )
        dictionary.add_profile(
            ColumnProfile(source_name="age", standardized_name="age", data_type="integer")
        )
        violations = [
            {"column": "age", "value": -5, "constraint": "validate_values"},
            {"column": "age", "value": 150, "constraint": "validate_values"},
        ]
        # The violations' audit-trail origin: validate_values entries recorded
        # by the flag policy (kept values audited as "transformed").
        audit = cast(
            AuditTrail,
            {
                "entries": [
                    {
                        "input_row_index": 0,
                        "step": "apply_transformations",
                        "action": "transformed",
                        "column": "age",
                        "original_value": -5,
                        "new_value": -5,
                        "reason": "below minimum",
                        "transformation": "validate_values",
                    },
                    {
                        "input_row_index": 1,
                        "step": "apply_transformations",
                        "action": "transformed",
                        "column": "age",
                        "original_value": 150,
                        "new_value": 150,
                        "reason": "above maximum",
                        "transformation": "validate_values",
                    },
                ]
            },
        )

        report = Report.generate(df, dictionary, _stats(audit=audit, df=df, dictionary=dictionary))

        assert report.machine_readable["warnings"] == violations

    def test_generate_machine_readable_column_stats(self) -> None:
        df = pd.DataFrame(
            {
                "first_name": ["Alice", "Bob", "Alice"],
                "age": [22, 30, 22],
                "gpa": [3.8, 2.1, 3.8],
            }
        )
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="first_name", standardized_name="first_name", data_type="string")
        )
        dictionary.add_profile(
            ColumnProfile(source_name="age", standardized_name="age", data_type="integer")
        )
        dictionary.add_profile(
            ColumnProfile(source_name="gpa", standardized_name="gpa", data_type="float")
        )
        applied_steps = [
            {"step": "standardize_column_names", "params": {}},
            {"step": "drop_missing_values", "params": {}},
            {"step": "convert_types", "params": {}},
            {"step": "drop_duplicates", "params": {}},
        ]

        report = Report.generate(df, dictionary, _stats(applied_steps, df=df, dictionary=dictionary))

        stats = report.machine_readable["column_stats"]
        assert "first_name" in stats
        assert "age" in stats
        assert "gpa" in stats
        for col_name, col_stats in stats.items():
            assert "row_count" in col_stats
            assert "distinct_count" in col_stats
            assert "dtype" in col_stats
            # Numeric columns should have mean, median, mode
            if col_name in ("age", "gpa"):
                assert "mean_value" in col_stats
                assert "median_value" in col_stats
                assert "mode_value" in col_stats
                # Ensure they are numbers (float or int)
                assert isinstance(col_stats["mean_value"], (int, float))
                assert isinstance(col_stats["median_value"], (int, float))
                assert isinstance(col_stats["mode_value"], (int, float))
            # Non-numeric columns may have None for these stats
            else:
                # first_name is string; may have None or missing keys
                # Our implementation only adds mean/median/mode for numeric columns,
                # so they may be absent.
                pass

    def test_human_readable_is_rendered_view_of_machine_readable(self) -> None:
        df = pd.DataFrame({"first_name": ["Alice"], "age": [22]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="first_name", standardized_name="first_name", data_type="string")
        )
        dictionary.add_profile(
            ColumnProfile(source_name="age", standardized_name="age", data_type="integer")
        )
        applied_steps = [
            {"step": "standardize_column_names", "params": {}},
            {"step": "drop_missing_values", "params": {}},
            {"step": "convert_types", "params": {}},
        ]

        report = Report.generate(df, dictionary, _stats(applied_steps, df=df, dictionary=dictionary))

        # Human readable should contain the transformations
        assert "standardize_column_names" in report.human_readable
        assert "drop_missing_values" in report.human_readable
        assert "convert_types" in report.human_readable

    def test_machine_readable_json_is_well_formed(self) -> None:
        df = pd.DataFrame({"first_name": ["Alice"], "age": [22]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="first_name", standardized_name="first_name", data_type="string")
        )
        dictionary.add_profile(
            ColumnProfile(source_name="age", standardized_name="age", data_type="integer")
        )
        applied_steps = [
            {"step": "standardize_column_names", "params": {}},
        ]

        report = Report.generate(df, dictionary, _stats(applied_steps, df=df, dictionary=dictionary))

        # Should be serializable to JSON without errors
        json_str = json.dumps(report.machine_readable)
        parsed = json.loads(json_str)
        assert parsed == report.machine_readable

    def test_to_json_handles_numpy_int64_in_dropped_rows(self) -> None:
        """Regression test for TypeError: Object of type int64 is not JSON serializable."""
        import numpy as np

        df = pd.DataFrame({"first_name": ["Alice", "Bob"], "age": [22, 30]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="first_name", standardized_name="first_name", data_type="string")
        )
        dictionary.add_profile(
            ColumnProfile(source_name="age", standardized_name="age", data_type="integer")
        )
        # Simulate an audit trail whose dropped entries carry numpy int64
        # indices (as produced by pipeline steps reading DataFrame indexes).
        audit = {
            "entries": [
                {
                    "input_row_index": np.int64(0),
                    "step": "apply_transformations",
                    "action": "dropped",
                    "column": "age",
                    "original_value": None,
                    "new_value": None,
                    "reason": "Missing value",
                    "transformation": "drop_null",
                },
                {
                    "input_row_index": np.int64(1),
                    "step": "apply_transformations",
                    "action": "dropped",
                    "column": "age",
                    "original_value": None,
                    "new_value": None,
                    "reason": "Missing value",
                    "transformation": "drop_null",
                },
            ]
        }

        report = Report.generate(df, dictionary, _stats(audit=audit, df=df, dictionary=dictionary))

        # Should not raise TypeError
        json_str = report.to_json()
        # Verify it's valid JSON (indices serialized as native Python ints)
        parsed = json.loads(json_str)
        assert parsed["dropped_rows"][0]["indices"] == [0, 1]

    def test_generate_with_metadata_places_metadata_first(self) -> None:
        """Run provenance is stamped as the first machine-readable section."""
        df = pd.DataFrame({"first_name": ["Alice"], "age": [22]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="first_name", standardized_name="first_name", data_type="string")
        )
        dictionary.add_profile(
            ColumnProfile(source_name="age", standardized_name="age", data_type="integer")
        )
        metadata = {
            "source_data_file": "students.csv",
            "run_timestamp": "2026-12-04-10-30-00",
            "input_data_dictionary_file": "seed_rules.json",
            "output_data_dictionary_file": "data_dictionary_2026-12-04-10-30-00.json",
        }

        report = Report.generate(df, dictionary, _stats(df=df, dictionary=dictionary), metadata=metadata)

        assert report.machine_readable["metadata"] == metadata
        assert next(iter(report.machine_readable.keys())) == "metadata"
        # The exported file opens with the Metadata section
        parsed = json.loads(report.to_json())
        assert next(iter(parsed.keys())) == "metadata"
        assert parsed["metadata"] == metadata

    def test_generate_without_metadata_has_no_metadata_section(self) -> None:
        """No metadata section is added when none is provided."""
        df = pd.DataFrame({"first_name": ["Alice"]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="first_name", standardized_name="first_name", data_type="string")
        )

        report = Report.generate(df, dictionary, _stats(df=df, dictionary=dictionary))

        assert "metadata" not in report.machine_readable

    def test_generate_with_full_pipeline_on_messy_students(self) -> None:
        from datacleaner.core.column_profiling import (
            ColumnProfilingStep,
            _suggest_standardized_name,
        )

        FIXTURE = "tests/fixtures/messy_students.csv"
        df = pd.read_csv(FIXTURE)
        dictionary = ColumnProfilingStep().profile(df)

        # Set standardized names (normally done by UI when "Standardize column names" is enabled)
        for name, profile in dictionary.profiles.items():
            if not profile.standardized_name:
                profile.standardized_name = _suggest_standardized_name(name)

        dictionary.get_profile("Age").transformations = [
            Transformation(type="drop_null", params={}),
            set_range_transformation(minimum=0, min_policy="clip"),
        ]
        dictionary.get_profile("GPA").transformations = [
            Transformation(type="drop_null", params={}),
            set_range_transformation(minimum=0, maximum=4),
        ]
        dictionary.get_profile("Status").transformations = [
            validate_values_transformation(["active"], on_mismatch="flag"),
        ]

        pipeline = CleaningPipeline(dictionary)
        for step in (
            StandardizedColumnName(),
            TypeConversion(),
            TransformationStep(),
            Duplicate(),
        ):
            pipeline.add_step(step)

        cleaned = pipeline.run(df)
        audit_trail = pipeline.get_audit_trail(verbose=False)
        stats = RunStats.from_run(
            audit_trail,
            pipeline.applied_steps,
            dictionary,
            input_columns=df.columns.tolist(),
            input_rows=len(df),
            output_columns=cleaned.columns.tolist(),
        )
        report = Report.generate(cleaned, dictionary, stats)

        # Verify report structure
        assert isinstance(report, Report)
        assert isinstance(report.human_readable, str)
        assert isinstance(report.machine_readable, dict)
        assert "transformations" in report.machine_readable
        assert "column_stats" in report.machine_readable
        assert "warnings" in report.machine_readable

        # Verify transformations match pipeline steps (TransformationStep
        # reports "apply_transformations", rendered as "drop_missing_values"
        # when it dropped null columns).
        expected_transformations = [
            "standardize_column_names",
            "convert_types",
            "drop_missing_values",
            "drop_duplicates",
        ]
        assert report.machine_readable["transformations"] == expected_transformations

        # Verify rule warnings exist for the "inactive" status values (flag
        # policy keeps them but records each violation in the audit trail).
        warnings = report.machine_readable["warnings"]
        assert len(warnings) == 3
        status_warnings = [w for w in warnings if w["column"] == "status"]
        assert len(status_warnings) == 3
        assert all(w["constraint"] == "validate_values" for w in status_warnings)

        # Verify column stats for all columns
        stats = report.machine_readable["column_stats"]
        for col in cleaned.columns:
            assert col in stats
            assert "row_count" in stats[col]
            assert "distinct_count" in stats[col]
            assert "dtype" in stats[col]
            # Numeric columns should have mean, median, mode
            if col in ("age", "gpa"):
                assert "mean_value" in stats[col]
                assert "median_value" in stats[col]
                assert "mode_value" in stats[col]
                # Ensure they are numbers (float or int)
                assert isinstance(stats[col]["mean_value"], (int, float))
                assert isinstance(stats[col]["median_value"], (int, float))
                assert isinstance(stats[col]["mode_value"], (int, float))

        # Verify human readable contains key information
        assert len(report.human_readable) > 0
        for step_name in expected_transformations:
            assert step_name in report.human_readable


if __name__ == "__main__":
    pytest.main([__file__, "-v"])