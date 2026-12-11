"""Tests for the object-oriented cleaning pipeline and its steps."""

from pathlib import Path

import pandas as pd
import pytest

from datacleaner.adapters.pandas_adapter import PandasAdapter
from datacleaner.core.data_dictionary import (
    ColumnProfile,
    DataDictionary,
    Transformation,
)
from datacleaner.core.pipeline import CleaningPipeline
from datacleaner.core.steps import (
    Duplicate,
    PipelineStep,
    StandardizedColumnName,
    TransformationStep,
    TypeConversion,
)
from datacleaner.core.transformations import (
    set_range_transformation,
    validate_regex_transformation,
    validate_values_transformation,
)

FIXTURE = Path(__file__).parent / "fixtures" / "messy_students.csv"

# The default pandas engine, handed to direct step.apply calls.
ENGINE = PandasAdapter()


def build_dictionary() -> DataDictionary:
    dictionary = DataDictionary()
    dictionary.add_profile(
        ColumnProfile(source_name="First Name", standardized_name="first_name", data_type="string")
    )
    dictionary.add_profile(
        ColumnProfile(source_name="Last Name", standardized_name="last_name", data_type="string")
    )
    dictionary.add_profile(
        ColumnProfile(source_name="Age", standardized_name="age", data_type="integer")
    )
    return dictionary


class TestPipelineStepBase:
    def test_pipeline_step_is_abstract(self) -> None:
        with pytest.raises(TypeError):
            PipelineStep()

    def test_subclass_with_apply_is_instantiable(self) -> None:
        step = StandardizedColumnName()
        assert step.name

    def test_step_records_params(self) -> None:
        step = StandardizedColumnName()
        assert isinstance(step.params, dict)


class TestTypeConversion:
    def test_converts_integer_column(self) -> None:
        df = pd.DataFrame({"Age": pd.Series([22, 30, 25], dtype=object)})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="Age", standardized_name="age", data_type="integer")
        )

        result = TypeConversion().apply(df, dictionary, ENGINE)

        assert str(result["Age"].dtype) == "int64"

    def test_converts_float_column(self) -> None:
        df = pd.DataFrame({"GPA": pd.Series([3.8, 2.1, 4.0], dtype=object)})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="GPA", standardized_name="gpa", data_type="float")
        )

        result = TypeConversion().apply(df, dictionary, ENGINE)

        assert str(result["GPA"].dtype) == "float64"

    def test_converts_string_column(self) -> None:
        df = pd.DataFrame({"Phone": [12345, 67890]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="Phone", standardized_name="phone", data_type="string")
        )

        result = TypeConversion().apply(df, dictionary, ENGINE)

        assert result["Phone"].tolist() == ["12345", "67890"]
        assert pd.api.types.is_string_dtype(result["Phone"].dtype)

    def test_converts_datetime_column(self) -> None:
        df = pd.DataFrame({"Date": ["2024-01-01", "2024-06-15"]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="Date", standardized_name="date", data_type="datetime")
        )

        result = TypeConversion().apply(df, dictionary, ENGINE)

        assert result["Date"].dtype.kind == "M"

    def test_converts_boolean_column(self) -> None:
        df = pd.DataFrame({"Flag": ["true", "false"]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="Flag", standardized_name="flag", data_type="boolean")
        )

        result = TypeConversion().apply(df, dictionary, ENGINE)

        assert result["Flag"].dtype == bool
        assert result["Flag"].tolist() == [True, False]

    def test_columns_without_profile_are_untouched(self) -> None:
        df = pd.DataFrame({"Age": [22, 30], "extra": ["a", "b"]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="Age", standardized_name="age", data_type="integer")
        )

        result = TypeConversion().apply(df, dictionary, ENGINE)

        assert result["extra"].tolist() == ["a", "b"]

    def test_converts_integer_column_with_nan(self) -> None:
        df = pd.DataFrame({"Age": pd.Series([22, None, 25], dtype=object)})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="Age", standardized_name="age", data_type="integer")
        )

        result = TypeConversion().apply(df, dictionary, ENGINE)

        # Should use Int64 dtype to handle nullable integers
        assert str(result["Age"].dtype) == "Int64"
        assert result["Age"].iloc[0] == 22
        assert pd.isna(result["Age"].iloc[1])
        assert result["Age"].iloc[2] == 25

    def test_converts_integer_column_with_float_strings(self) -> None:
        """Test that float strings like '1.5' are truncated to integers."""
        df = pd.DataFrame({"Value": pd.Series(["1.5", "2.5", "hello", "3.0", "world"], dtype=object)})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="Value", standardized_name="value", data_type="integer")
        )

        result = TypeConversion().apply(df, dictionary, ENGINE)

        # Should use Int64 dtype and truncate floats
        assert str(result["Value"].dtype) == "Int64"
        assert result["Value"].iloc[0] == 1  # 1.5 -> 1
        assert result["Value"].iloc[1] == 2  # 2.5 -> 2
        assert pd.isna(result["Value"].iloc[2])  # "hello" -> <NA>
        assert result["Value"].iloc[3] == 3  # 3.0 -> 3
        assert pd.isna(result["Value"].iloc[4])  # "world" -> <NA>

    def test_unknown_data_type_fallthrough(self) -> None:
        df = pd.DataFrame({"Age": [22, 30, 25]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="Age", standardized_name="age", data_type="")  # Empty string triggers fallback
        )

        result = TypeConversion().apply(df, dictionary, ENGINE)

        # Should return the series unchanged for unknown/empty data types
        assert result["Age"].tolist() == [22, 30, 25]


class TestRuleViolationHandling:
    """Rows violating validate_* rules are handled by the TransformationStep's policies."""

    def _dictionary_with(self, transformations: list[Transformation]) -> DataDictionary:
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="GPA",
                standardized_name="gpa",
                data_type="float",
                transformations=transformations,
            )
        )
        dictionary.configured = True
        return dictionary

    def test_drop_policy_drops_violating_rows(self) -> None:
        df = pd.DataFrame({"GPA": ["3.8", "7.2", "2.1", "9.9"]})
        dictionary = self._dictionary_with(
            [validate_values_transformation(["3.8", "2.1"], on_mismatch="drop")]
        )

        pipeline = CleaningPipeline(dictionary)
        pipeline.add_step(TransformationStep())
        result = pipeline.run(df)

        # The executor coerces numeric-looking values; the drop policy
        # removes both rows whose value isn't in the allowed list.
        assert result["GPA"].tolist() == [3.8, 2.1]
        dropped = [e for e in pipeline.audit_trail if e["action"] == "dropped"]
        assert len(dropped) == 2
        assert all(e["column"] == "GPA" for e in dropped)
        assert all(e["transformation"] == "validate_values" for e in dropped)

    def test_flag_policy_keeps_rows_and_records_audit(self) -> None:
        df = pd.DataFrame({"GPA": ["3.8", "7.2", "2.1"]})
        dictionary = self._dictionary_with(
            [validate_values_transformation(["3.8", "2.1"], on_mismatch="flag")]
        )

        pipeline = CleaningPipeline(dictionary)
        pipeline.add_step(TransformationStep())
        result = pipeline.run(df)

        # Flag keeps the (coerced) original value but records the violation.
        assert result["GPA"].tolist() == [3.8, 7.2, 2.1]
        flagged = [
            e
            for e in pipeline.audit_trail
            if e["transformation"] == "validate_values" and e["action"] == "transformed"
        ]
        assert len(flagged) == 1
        assert float(flagged[0]["original_value"]) == 7.2

    def test_regex_drop_policy_drops_violating_rows(self) -> None:
        df = pd.DataFrame({"Phone": ["+1-555-0101", "not-a-phone", "+1-555-0103"]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="Phone",
                standardized_name="phone",
                data_type="string",
                transformations=[
                    validate_regex_transformation(
                        r"^\+?\d{1,3}[-\s]?\d{3,4}[-\s]?\d{4}$", on_mismatch="drop"
                    )
                ],
            )
        )
        dictionary.configured = True

        pipeline = CleaningPipeline(dictionary)
        pipeline.add_step(TransformationStep())
        result = pipeline.run(df)

        assert result["Phone"].tolist() == ["+1-555-0101", "+1-555-0103"]

    def test_columns_without_rules_are_untouched(self) -> None:
        df = pd.DataFrame({"Name": ["Alice", "Bob"]})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="Name", standardized_name="name", data_type="string")
        )
        dictionary.configured = True

        pipeline = CleaningPipeline(dictionary)
        pipeline.add_step(TransformationStep())
        result = pipeline.run(df)

        assert len(result) == 2


class TestDuplicate:
    def test_drops_duplicate_rows(self) -> None:
        df = pd.DataFrame(
            {"A": [1, 2, 1], "B": ["x", "y", "x"]}
        )

        result = Duplicate().apply(df, DataDictionary(), ENGINE)

        assert len(result) == 2
        assert result["A"].tolist() == [1, 2]

    def test_keeps_rows_with_no_duplicates(self) -> None:
        df = pd.DataFrame({"A": [1, 2, 3]})

        result = Duplicate().apply(df, DataDictionary(), ENGINE)

        assert len(result) == 3


class TestCleaningPipeline:
    def test_run_returns_dataframe(self) -> None:
        pipeline = CleaningPipeline(build_dictionary())
        pipeline.add_step(StandardizedColumnName())
        # Add drop_null transformation to Age column
        dictionary = build_dictionary()
        dictionary.get_profile("Age").transformations = [Transformation(type="drop_null", params={})]
        pipeline.add_step(TransformationStep())

        result = pipeline.run(
            pd.DataFrame({"First Name": ["Alice"], "Last Name": ["Smith"], "Age": [22]})
        )

        assert isinstance(result, pd.DataFrame)

    def test_run_applies_steps_in_order(self) -> None:
        pipeline = CleaningPipeline(build_dictionary())
        pipeline.add_step(StandardizedColumnName())
        # Add drop_null transformation to Age column
        dictionary = build_dictionary()
        dictionary.get_profile("Age").transformations = [Transformation(type="drop_null", params={})]
        pipeline.add_step(TransformationStep())

        result = pipeline.run(
            pd.DataFrame({"First Name": ["Alice"], "Last Name": ["Smith"], "Age": [22]})
        )

        assert list(result.columns) == ["first_name", "last_name", "age"]

    def test_run_records_applied_steps_log(self) -> None:
        pipeline = CleaningPipeline(build_dictionary())
        pipeline.add_step(StandardizedColumnName())
        pipeline.add_step(Duplicate())

        pipeline.run(
            pd.DataFrame({"First Name": ["Alice"], "Last Name": ["Smith"], "Age": [22]})
        )

        assert [entry["step"] for entry in pipeline.applied_steps] == [
            "standardize_column_names",
            "drop_duplicates",
        ]

    def test_applied_steps_entries_carry_params(self) -> None:
        pipeline = CleaningPipeline(build_dictionary())
        pipeline.add_step(StandardizedColumnName())

        pipeline.run(
            pd.DataFrame({"First Name": ["Alice"], "Last Name": ["Smith"], "Age": [22]})
        )

        entry = pipeline.applied_steps[0]
        assert isinstance(entry["params"], dict)

    def test_run_resets_log_between_runs(self) -> None:
        pipeline = CleaningPipeline(build_dictionary())
        pipeline.add_step(Duplicate())

        pipeline.run(pd.DataFrame({"A": [1, 1]}))
        assert len(pipeline.applied_steps) == 1

        pipeline.run(pd.DataFrame({"A": [1, 2]}))
        assert len(pipeline.applied_steps) == 1


class TestEndToEndPipeline:
    def test_full_pipeline_on_messy_students(self) -> None:
        from datacleaner.core.column_profiling import ColumnProfilingStep

        df = pd.read_csv(FIXTURE)
        dictionary = ColumnProfilingStep().profile(df)

        # Set standardized names (normally done by UI when "Standardize column names" is enabled)
        for name, profile in dictionary.profiles.items():
            if not profile.standardized_name:
                from datacleaner.core.column_profiling import _suggest_standardized_name
                profile.standardized_name = _suggest_standardized_name(name)

        dictionary.get_profile("Age").transformations = [
            Transformation(type="drop_null", params={}),
            set_range_transformation(minimum=0, min_policy="clip"),
        ]
        dictionary.get_profile("GPA").transformations = [
            Transformation(type="drop_null", params={}),
            set_range_transformation(minimum=0, maximum=4),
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
        # drop_null removes the three rows with missing Age; duplicates
        # (Alice) are then removed. Out-of-range values are clipped, not
        # dropped, so unlike the old ConstraintValidation no extra rows go away.
        assert len(cleaned) == 8

    def test_duplicate_runs_on_normalized_data(self) -> None:
        # String "1" and int 1 become duplicates after TypeConversion
        df = pd.DataFrame({"Age": pd.Series([1, "1"], dtype=object)})
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(source_name="Age", standardized_name="age", data_type="integer")
        )

        pipeline = CleaningPipeline(dictionary)
        pipeline.add_step(StandardizedColumnName())
        pipeline.add_step(TypeConversion())
        pipeline.add_step(Duplicate())

        result = pipeline.run(df)

        assert len(result) == 1
        assert result["age"].iloc[0] == 1


class TestStandardizedColumnName:
    def test_renames_columns_to_standardized_names(self) -> None:
        df = pd.DataFrame(
            {
                "First Name": ["Alice", "Bob"],
                "Last Name": ["Smith", "Jones"],
                "Age": [22, 30],
            }
        )

        result = StandardizedColumnName().apply(df, build_dictionary(), ENGINE)

        assert list(result.columns) == ["first_name", "last_name", "age"]
        assert result["first_name"].tolist() == ["Alice", "Bob"]

    def test_mutates_dictionary_rekeyed_to_standardized_name(self) -> None:
        dictionary = build_dictionary()

        StandardizedColumnName().apply(
            pd.DataFrame({"First Name": ["Alice"], "Last Name": ["Smith"]}),
            dictionary,
            ENGINE,
        )

        assert "First Name" in dictionary.profiles
        assert "first_name" not in dictionary.profiles
        profile = dictionary.get_profile_for_column("first_name")
        assert profile is not None
        assert profile.source_name == "First Name"
        assert profile.standardized_name == "first_name"

    def test_columns_without_profile_are_unchanged(self) -> None:
        dictionary = build_dictionary()
        df = pd.DataFrame({"First Name": ["Alice"], "extra": [1]})

        result = StandardizedColumnName().apply(df, dictionary, ENGINE)

        assert "extra" in result.columns
        assert result["extra"].tolist() == [1]
        assert "extra" not in dictionary.profiles

    def test_records_single_audit_entry_per_renamed_column(self) -> None:
        df = pd.DataFrame(
            {
                "First Name": ["Alice", "Bob", "Carol"],
                "Last Name": ["Smith", "Jones", "Adams"],
            }
        )

        step = StandardizedColumnName()
        step.apply(df, build_dictionary(), ENGINE)

        assert len(step.audit_entries) == 2
        for entry in step.audit_entries:
            assert entry["action"] == "renamed"
            assert entry["input_row_index"] == -1
            assert entry["reason"] == "Column renamed to standardized name"


class TestCleaningPipelineClone:
    def test_clone_returns_new_pipeline_instance(self) -> None:
        dictionary = build_dictionary()
        pipeline = CleaningPipeline(dictionary)
        pipeline.add_step(StandardizedColumnName())
        pipeline.add_step(Duplicate())

        cloned = pipeline.clone()

        assert isinstance(cloned, CleaningPipeline)
        assert cloned is not pipeline
        assert cloned.dictionary is not dictionary  # deep copied
        assert len(cloned._steps) == 2
        # Steps are new instances
        for original, clone in zip(pipeline._steps, cloned._steps):
            assert original is not clone
            assert isinstance(clone, type(original))

    def test_clone_does_not_share_step_state(self) -> None:
        dictionary = build_dictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="A",
                data_type="integer",
                transformations=[Transformation(type="drop_null", params={})],
            )
        )
        pipeline = CleaningPipeline(dictionary)
        pipeline.add_step(TransformationStep())  # step that sets params

        df = pd.DataFrame({"A": [1, None, 3]})
        pipeline.run(df)

        cloned = pipeline.clone()
        # Run cloned on different data; should not affect original applied_steps
        cloned.run(pd.DataFrame({"A": [4, 5, 6]}))

        assert len(pipeline.applied_steps) == 1
        assert len(cloned.applied_steps) == 1
        # Params describe the configured transformations, so both runs agree on
        # the content — but each step owns its own dict.
        for original, clone in zip(pipeline._steps, cloned._steps):
            assert original is not clone
            assert original.params == clone.params == {"drop_null_columns": ["A"]}
            assert original.params is not clone.params

    def test_clone_can_run_without_affecting_original(self) -> None:
        dictionary = build_dictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="A",
                data_type="integer",
                transformations=[Transformation(type="drop_null", params={})],
            )
        )
        pipeline = CleaningPipeline(dictionary)
        pipeline.add_step(TransformationStep())

        df1 = pd.DataFrame({"A": [1, None, 3]})
        result1 = pipeline.run(df1)
        # Ensure missing values dropped
        assert len(result1) == 2

        cloned = pipeline.clone()
        df2 = pd.DataFrame({"A": [7, 8, 9]})
        result2 = cloned.run(df2)

        assert len(result2) == 3  # no missing values
        # Original result unchanged
        assert len(result1) == 2
