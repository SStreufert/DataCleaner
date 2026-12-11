"""Tests for Transformation execution (ticket #50)."""

import pandas as pd

from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary
from datacleaner.core.pipeline import CleaningPipeline
from datacleaner.core.steps import (
    PipelineStep,
    StandardizedColumnName,
    TransformationStep,
)
from datacleaner.core.transformations import (
    Condition,
    Transformation,
    convert_type_transformation,
    map_values_transformation,
    set_range_transformation,
    validate_regex_transformation,
    validate_values_transformation,
)


def build_dictionary(profiles: list[ColumnProfile]) -> DataDictionary:
    dictionary = DataDictionary()
    for profile in profiles:
        dictionary.add_profile(profile)
    dictionary.configured = True
    return dictionary


def run(
    profiles: list[ColumnProfile], df: pd.DataFrame, steps: list[PipelineStep]
) -> tuple[pd.DataFrame, CleaningPipeline]:
    pipeline = CleaningPipeline(build_dictionary(profiles))
    for step in steps:
        pipeline.add_step(step)
    return pipeline.run(df), pipeline


class TestOrderedTransformations:
    def test_trim_then_convert_applies_in_order(self) -> None:
        profile = ColumnProfile(
            source_name="num",
            data_type="",
            transformations=[
                Transformation(type="trim"),
                convert_type_transformation("integer"),
            ],
        )
        df = pd.DataFrame({"num": [" 42 ", "  7  ", "99"]})
        out, _ = run([profile], df, [TransformationStep()])

        assert out["num"].tolist() == [42, 7, 99]

    def test_implicit_data_type_conversion_still_works(self) -> None:
        profile = ColumnProfile(source_name="age", data_type="integer")
        df = pd.DataFrame({"age": ["1", "2", "3"]})
        out, _ = run([profile], df, [TransformationStep()])

        assert out["age"].tolist() == [1, 2, 3]


class TestConditionGating:
    def test_condition_evaluated_against_post_prior_value(self) -> None:
        profile = ColumnProfile(
            source_name="name",
            transformations=[
                Transformation(
                    type="lowercase",
                    conditions=[Condition(operator="is_not_null")],
                )
            ],
        )
        df = pd.DataFrame({"name": ["ABC", None, "DEF"]})
        out, _ = run([profile], df, [TransformationStep()])

        # Non-null cells are lowercased; the missing cell is gated and stays missing.
        assert out.at[0, "name"] == "abc"
        assert out.at[2, "name"] == "def"
        assert pd.isna(out.at[1, "name"])

    def test_condition_sees_value_after_prior_transform(self) -> None:
        # map_values is gated on '== abc'; that value only exists after lowercase runs first.
        profile = ColumnProfile(
            source_name="code",
            transformations=[
                Transformation(type="lowercase"),
                Transformation(
                    type="map_values",
                    params={"mapping": {"abc": "yes"}},
                    conditions=[Condition(operator="==", value="abc")],
                ),
            ],
        )
        df = pd.DataFrame({"code": ["ABC"]})
        out, _ = run([profile], df, [TransformationStep()])

        assert out.at[0, "code"] == "yes"


class TestFillNull:
    def test_fill_null_only_fills_missing_cells(self) -> None:
        profile = ColumnProfile(
            source_name="note",
            transformations=[Transformation(type="fill_null", params={"value": "MISSING"})],
        )
        df = pd.DataFrame({"note": ["a", None, "c"]})
        out, _ = run([profile], df, [TransformationStep()])

        assert out["note"].tolist() == ["a", "MISSING", "c"]

    def test_fill_null_value_preserves_float64_dtype(self) -> None:
        profile = ColumnProfile(
            source_name="score",
            transformations=[Transformation(type="fill_null", params={"strategy": "value", "value": 0.0})],
        )
        df = pd.DataFrame({"score": [1.5, None, 3.5]})
        out, _ = run([profile], df, [TransformationStep()])

        assert out["score"].dtype == "float64"
        assert out["score"].tolist() == [1.5, 0.0, 3.5]

    def test_fill_null_value_preserves_int64_dtype(self) -> None:
        profile = ColumnProfile(
            source_name="count",
            transformations=[Transformation(type="fill_null", params={"strategy": "value", "value": 0})],
        )
        df = pd.DataFrame({"count": pd.array([1, None, 3], dtype="Int64")})
        out, _ = run([profile], df, [TransformationStep()])

        assert pd.api.types.is_integer_dtype(out["count"])
        assert out["count"].tolist() == [1, 0, 3]

    def test_fill_null_mean_preserves_float64_dtype(self) -> None:
        profile = ColumnProfile(
            source_name="score",
            transformations=[Transformation(type="fill_null", params={"strategy": "mean"})],
        )
        df = pd.DataFrame({"score": [1.0, None, 3.0]})
        out, _ = run([profile], df, [TransformationStep()])

        assert out["score"].dtype == "float64"
        assert out["score"].tolist() == [1.0, 2.0, 3.0]

    def test_fill_null_mean_preserves_int64_dtype(self) -> None:
        profile = ColumnProfile(
            source_name="count",
            transformations=[Transformation(type="fill_null", params={"strategy": "mean"})],
        )
        df = pd.DataFrame({"count": pd.array([2, None, 4], dtype="Int64")})
        out, _ = run([profile], df, [TransformationStep()])

        assert pd.api.types.is_integer_dtype(out["count"])
        assert out["count"].tolist() == [2, 3, 4]

    def test_fill_null_median_preserves_int64_dtype(self) -> None:
        profile = ColumnProfile(
            source_name="count",
            transformations=[Transformation(type="fill_null", params={"strategy": "median"})],
        )
        df = pd.DataFrame({"count": pd.array([1, None, 5], dtype="Int64")})
        out, _ = run([profile], df, [TransformationStep()])

        assert pd.api.types.is_integer_dtype(out["count"])
        assert out["count"].tolist() == [1, 3, 5]

    def test_fill_null_mean_records_type_promotion_audit(self) -> None:
        profile = ColumnProfile(
            source_name="count",
            transformations=[Transformation(type="fill_null", params={"strategy": "mean"})],
        )
        df = pd.DataFrame({"count": pd.array([2, None, 3], dtype="Int64")})
        out, pipeline = run([profile], df, [TransformationStep()])

        assert out["count"].dtype == "float64"
        type_change_entries = [
            e for e in pipeline.audit_trail
            if e.get("transformation") == "convert_type"
        ]
        assert len(type_change_entries) >= 1
        assert "promoted" in type_change_entries[0]["reason"]


class TestPerCellFailure:
    def test_failed_cell_keeps_original_and_warns(self) -> None:
        profile = ColumnProfile(
            source_name="num",
            transformations=[Transformation(type="round")],
        )
        df = pd.DataFrame({"num": ["10", "abc", "5"]})
        out, pipeline = run([profile], df, [TransformationStep()])

        # The unparseable cell is kept unchanged; a warning is recorded.
        assert out.at[1, "num"] == "abc"
        assert len(pipeline.warnings) >= 1
        warning = pipeline.warnings[0]
        assert warning["transformation"] == "round"
        assert warning["original_value"] == "abc"


class TestRuleRemediationPolicies:
    def test_range_violation_clips_under_set_range(self) -> None:
        profile = ColumnProfile(
            source_name="score",
            transformations=[set_range_transformation(minimum=0, maximum=100)],
        )
        df = pd.DataFrame({"score": [50, 150, -5]})
        out, _ = run([profile], df, [TransformationStep()])

        assert out["score"].tolist() == [50, 100, 0]

    def test_enum_violation_replaced_under_validate_values(self) -> None:
        profile = ColumnProfile(
            source_name="cat",
            transformations=[
                validate_values_transformation(
                    ["a", "b"], on_mismatch="replace", replacement="a"
                )
            ],
        )
        df = pd.DataFrame({"cat": ["a", "c", "b"]})
        out, _ = run([profile], df, [TransformationStep()])

        assert out["cat"].tolist() == ["a", "a", "b"]

    def test_regex_violation_replaced_under_validate_regex(self) -> None:
        profile = ColumnProfile(
            source_name="code",
            transformations=[
                validate_regex_transformation(
                    r"^\d+$", on_mismatch="replace", replacement="0000"
                )
            ],
        )
        df = pd.DataFrame({"code": ["1234", "abcd"]})
        out, _ = run([profile], df, [TransformationStep()])

        assert out["code"].tolist() == ["1234", "0000"]

    def test_drop_policy_removes_violating_rows(self) -> None:
        profile = ColumnProfile(
            source_name="status",
            transformations=[
                validate_values_transformation(["active"], on_mismatch="drop")
            ],
        )
        df = pd.DataFrame({"status": ["active", "banned"]})
        out, _ = run([profile], df, [TransformationStep()])

        assert out["status"].tolist() == ["active"]


class TestPipelineOrder:
    def test_transformations_run_in_authored_order(self) -> None:
        profile = ColumnProfile(
            source_name="code",
            transformations=[
                Transformation(type="trim"),
                Transformation(type="lowercase"),
                validate_regex_transformation(
                    r"^\d+$", on_mismatch="replace", replacement="0000"
                ),
            ],
        )
        df = pd.DataFrame({"code": [" 1234 ", "abcd"]})
        out, _ = run(
            [profile],
            df,
            [StandardizedColumnName(), TransformationStep()],
        )

        assert out["code"].tolist() == ["1234", "0000"]


class TestMapValuesExecution:
    def test_map_values_replaces_sentinel_values(self) -> None:
        """Test that map_values replaces sentinel values like '9' or 9 with None/NaN."""
        profile = ColumnProfile(
            source_name="score",
            data_type="integer",
            transformations=[
                map_values_transformation({"9": None, "999": None, "N/A": None}),
            ],
        )
        df = pd.DataFrame({"score": pd.array([1, 9, 2, 999, 3, 5], dtype="Int64")})
        out, _ = run([profile], df, [TransformationStep()])

        # 9 and 999 should be replaced with None/NaN, other values unchanged
        assert out["score"].tolist() == [1, None, 2, None, 3, 5]

    def test_map_values_string_to_none(self) -> None:
        """Test mapping string sentinel values to None."""
        profile = ColumnProfile(
            source_name="age",
            data_type="integer",
            transformations=[
                map_values_transformation({"N/A": None, "unknown": None}),
            ],
        )
        df = pd.DataFrame({"age": [25, "N/A", 30, "unknown", 35]})
        out, _ = run([profile], df, [TransformationStep()])
        # Check that sentinel values were replaced with NA (pandas NA for nullable types)
        result = out["age"].tolist()
        assert result[0] == 25
        assert pd.isna(result[1])  # "N/A" -> NA
        assert result[2] == 30
        assert pd.isna(result[3])  # "unknown" -> NA
        assert result[4] == 35

    def test_map_values_preserves_unaffected_values(self) -> None:
        """Test that map_values doesn't modify values not in the mapping."""
        profile = ColumnProfile(
            source_name="id",
            data_type="integer",
            transformations=[
                map_values_transformation({"9": None, "999": None}),
            ],
        )
        df = pd.DataFrame({"id": pd.array([100, 200, 300, 400], dtype="Int64")})
        out, _ = run([profile], df, [TransformationStep()])

        # No values in mapping, so all should remain unchanged
        assert out["id"].tolist() == [100, 200, 300, 400]

    def test_map_values_with_conditions(self) -> None:
        """Test map_values with conditions - only applies when condition matches."""
        profile = ColumnProfile(
            source_name="value",
            data_type="integer",
            transformations=[
                map_values_transformation(
                    {"9": None},
                    conditions=[Condition(operator=">=", value=0)]
                ),
            ],
        )
        df = pd.DataFrame({"value": pd.array([1, -5, 9, 10, -9], dtype="Int64")})
        out, _ = run([profile], df, [TransformationStep()])

        # Only non-negative values should be checked for mapping
        # -5 and -9 are < 0, so condition fails, they stay as-is
        # 9 >= 0, so it's mapped to None
        assert out["value"].tolist() == [1, -5, None, 10, -9]
