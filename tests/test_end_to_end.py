"""End-to-end test for the full DataCleaner pipeline: profile -> clean -> report."""

import json

import pandas as pd
import pytest

from datacleaner.core.column_profiling import ColumnProfilingStep
from datacleaner.core.data_dictionary import Transformation
from datacleaner.core.pipeline import (
    CleaningPipeline,
    Duplicate,
    StandardizedColumnName,
    TypeConversion,
)
from datacleaner.core.report import Report
from datacleaner.core.run_stats import RunStats
from datacleaner.core.steps import TransformationStep
from datacleaner.core.transformations import (
    set_range_transformation,
    validate_values_transformation,
)

FIXTURE = "tests/fixtures/messy_students.csv"


class TestEndToEnd:
    def test_full_pipeline_profile_clean_report(self) -> None:
        """Test the complete flow: profile -> clean -> report on messy_students.csv."""
        # Load the fixture
        df = pd.read_csv(FIXTURE)

        # Step 1: Profile the data to produce a draft DataDictionary
        dictionary = ColumnProfilingStep().profile(df)

        # Step 2: Set standardized names (normally done by UI when "Standardize column names" is enabled)
        for name, profile in dictionary.profiles.items():
            if not profile.standardized_name:
                from datacleaner.core.column_profiling import _suggest_standardized_name
                profile.standardized_name = _suggest_standardized_name(name)

        # Step 3: Author business rules as transformations. Bounds are set_range
        # clipping policies; the allowed-values rule flags violations.
        dictionary.get_profile("Age").transformations = [
            Transformation(type="drop_null", params={}),
            set_range_transformation(minimum=0, min_policy="clip"),
        ]
        dictionary.get_profile("GPA").transformations = [
            Transformation(type="drop_null", params={}),
            set_range_transformation(minimum=0, maximum=4),
        ]
        dictionary.get_profile("Status").transformations = [
            validate_values_transformation(["active"], on_mismatch="flag")
        ]

        # Step 4: Run the cleaning pipeline
        pipeline = CleaningPipeline(dictionary)
        for step in (
            StandardizedColumnName(),
            TypeConversion(),
            TransformationStep(),
            Duplicate(),
        ):
            pipeline.add_step(step)

        cleaned = pipeline.run(df)
        audit = pipeline.get_audit_trail(verbose=False)

        # Step 5: Generate the report (warnings come from the run statistics)
        report = Report.generate(
            cleaned,
            dictionary,
            RunStats.from_run(
                audit,
                pipeline.applied_steps,
                dictionary,
                input_columns=df.columns.tolist(),
                input_rows=len(df),
                output_columns=cleaned.columns.tolist(),
            ),
        )

        # Assertions on cleaned output
        assert list(cleaned.columns) == [
            "first_name",
            "last_name",
            "age",
            "gpa",
            "phone",
            "enrollment_year",
            "status",
        ]
        assert [entry["step"] for entry in pipeline.applied_steps] == [
            "standardize_column_names",
            "convert_types",
            "apply_transformations",
            "drop_duplicates",
        ]
        # set_range clipping enforces the bounds in the data itself.
        assert (cleaned["age"] >= 0).all()
        assert (cleaned["gpa"] <= 4.0).all()
        assert cleaned.duplicated().sum() == 0
        # 14 rows total:
        # - drop_null(Age) removes Bob, Henry, Laura and the duplicate Bob (missing Age)
        # - drop_null(GPA) removes Frank (N/A GPA); Henry is already gone
        # - set_range clips out-of-range values instead of dropping them
        # - duplicate removal removes the duplicate Alice
        # Remaining: 14 - 5 - 1 = 8 rows
        assert len(cleaned) == 8

        # Assertions on report
        assert isinstance(report, Report)
        assert isinstance(report.human_readable, str)
        assert isinstance(report.machine_readable, dict)

        # Verify machine-readable structure
        machine = report.machine_readable
        assert "transformations" in machine
        assert "column_stats" in machine
        assert "warnings" in machine

        # Verify transformations (TransformationStep renders as
        # "drop_missing_values" because it dropped null columns)
        expected_transformations = [
            "standardize_column_names",
            "convert_types",
            "drop_missing_values",
            "drop_duplicates",
        ]
        assert machine["transformations"] == expected_transformations

        # Verify warnings - flag-policy violations surface from the audit trail
        warnings = machine["warnings"]
        assert len(warnings) >= 1
        status_warnings = [w for w in warnings if w["column"] == "status"]
        assert all(w["constraint"] == "validate_values" for w in status_warnings)
        assert any(w["value"] == "inactive" for w in status_warnings)

        # Verify column stats for all output columns
        stats = machine["column_stats"]
        for col in cleaned.columns:
            assert col in stats, f"Missing stats for column {col}"
            assert "row_count" in stats[col]
            assert "distinct_count" in stats[col]
            assert "dtype" in stats[col]

        # Verify human-readable contains key information
        human = report.human_readable
        assert len(human) > 0
        for step_name in expected_transformations:
            assert step_name in human, f"Human readable should mention {step_name}"
        assert "Warnings" in human
        assert "Column Statistics" in human

        # Verify JSON serialization works
        json_str = report.to_json()
        parsed = json.loads(json_str)
        assert parsed == machine

    def test_report_json_schema_matches_spec(self) -> None:
        """Verify the machine-readable JSON matches the required schema."""
        df = pd.read_csv(FIXTURE)
        dictionary = ColumnProfilingStep().profile(df)
        dictionary.get_profile("Age").transformations = [Transformation(type="drop_null", params={})]
        dictionary.get_profile("GPA").transformations = [Transformation(type="drop_null", params={})]
        dictionary.get_profile("Status").transformations = [
            validate_values_transformation(["active"], on_mismatch="flag")
        ]

        pipeline = CleaningPipeline(dictionary)
        for step in (
            StandardizedColumnName(),
            TransformationStep(),
            TypeConversion(),
            Duplicate(),
        ):
            pipeline.add_step(step)

        cleaned = pipeline.run(df)
        audit = pipeline.get_audit_trail(verbose=False)
        report = Report.generate(
            cleaned,
            dictionary,
            RunStats.from_run(
                audit,
                pipeline.applied_steps,
                dictionary,
                input_columns=df.columns.tolist(),
                input_rows=len(df),
                output_columns=cleaned.columns.tolist(),
            ),
        )

        machine = report.machine_readable

        # Required top-level keys
        assert set(machine.keys()) == {"transformations", "column_stats", "warnings", "dropped_rows"}

        # transformations: list of strings
        assert isinstance(machine["transformations"], list)
        assert all(isinstance(t, str) for t in machine["transformations"])

        # column_stats: dict of column -> stats dict
        assert isinstance(machine["column_stats"], dict)
        for stats in machine["column_stats"].values():
            assert isinstance(stats, dict)
            assert "row_count" in stats
            assert "distinct_count" in stats
            assert "dtype" in stats
            assert isinstance(stats["row_count"], int)
            assert isinstance(stats["distinct_count"], int)
            assert isinstance(stats["dtype"], str)

        # warnings: list of violation dicts
        assert isinstance(machine["warnings"], list)
        for warning in machine["warnings"]:
            assert isinstance(warning, dict)
            assert "column" in warning
            assert "value" in warning
            assert "constraint" in warning
            assert isinstance(warning["column"], str)
            assert isinstance(warning["constraint"], str)

    def test_cleaned_output_matches_report_data(self) -> None:
        """Verify the report reflects the same data as the cleaned output (single source of truth)."""
        df = pd.read_csv(FIXTURE)
        dictionary = ColumnProfilingStep().profile(df)
        dictionary.get_profile("Age").transformations = [Transformation(type="drop_null", params={})]
        dictionary.get_profile("GPA").transformations = [Transformation(type="drop_null", params={})]
        # Drop-policy rule: violating rows are removed and reported.
        dictionary.get_profile("Status").transformations = [
            validate_values_transformation(["active"], on_mismatch="drop")
        ]

        pipeline = CleaningPipeline(dictionary)
        for step in (
            StandardizedColumnName(),
            TransformationStep(),
            TypeConversion(),
            Duplicate(),
        ):
            pipeline.add_step(step)

        cleaned = pipeline.run(df)
        audit = pipeline.get_audit_trail(verbose=False)
        report = Report.generate(
            cleaned,
            dictionary,
            RunStats.from_run(
                audit,
                pipeline.applied_steps,
                dictionary,
                input_columns=df.columns.tolist(),
                input_rows=len(df),
                output_columns=cleaned.columns.tolist(),
            ),
        )

        # Column stats row_count should match cleaned DataFrame length
        for col in cleaned.columns:
            assert report.machine_readable["column_stats"][col]["row_count"] == len(cleaned)

        # Distinct counts should match
        for col in cleaned.columns:
            assert (
                report.machine_readable["column_stats"][col]["distinct_count"]
                == cleaned[col].nunique()
            )

        # Warnings should correspond to violations that were removed by the
        # drop policy: a warned value must not survive in the cleaned column.
        for warning in report.machine_readable["warnings"]:
            col = warning["column"]
            val = warning["value"]
            cleaned_values = cleaned[col].tolist()
            assert str(val) not in [str(v) for v in cleaned_values], (
                f"Warning value {val!r} should not appear in cleaned column {col}"
            )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
