"""Tests for ColumnProfilingStep: auto-detecting column types and producing a draft DataDictionary."""

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from datacleaner.core.column_profiling import ColumnProfilingStep
from datacleaner.core.data_dictionary import ColumnMetadata, DataDictionary

FIXTURE = Path(__file__).parent / "fixtures" / "messy_students.csv"


def load_fixture() -> pd.DataFrame:
    return pd.read_csv(FIXTURE)


def profile_fixture() -> DataDictionary:
    return ColumnProfilingStep().profile(load_fixture())


class TestFixtureProfiling:
    def test_produces_one_profile_per_column(self) -> None:
        dictionary = profile_fixture()

        assert set(dictionary.profiles) == {
            "First Name",
            "Last Name",
            "Age",
            "GPA",
            "Phone",
            "Enrollment Year",
            "Status",
        }

    def test_age_observed_range_stays_in_metadata_not_constraints(self) -> None:
        profile = profile_fixture().get_profile("Age")

        assert profile.data_type == "integer"
        # Observed min/max are statistics, not set constraints
        assert profile.constraints.min_value is None
        assert profile.constraints.max_value is None
        assert profile.metadata.min_value == -5.0
        assert profile.metadata.max_value == 31.0

    def test_gpa_observed_range_stays_in_metadata_not_constraints(self) -> None:
        profile = profile_fixture().get_profile("GPA")

        assert profile.data_type == "float"
        assert profile.constraints.min_value is None
        assert profile.constraints.max_value is None
        assert profile.metadata.min_value == 2.1
        assert profile.metadata.max_value == 7.2

    def test_no_numeric_constraints_are_set_from_observed_data(self) -> None:
        dictionary = profile_fixture()

        for profile in dictionary.profiles.values():
            assert profile.constraints.min_value is None
            assert profile.constraints.max_value is None

    def test_phone_pattern_goes_to_metadata_not_constraints(self) -> None:
        profile = profile_fixture().get_profile("Phone")

        assert profile.data_type == "string"
        # Profiling observes a pattern but never seeds rules: constraints are
        # derived from transformations only.
        assert profile.constraints.regex is None
        assert profile.metadata.pattern is not None
        assert re.fullmatch(profile.metadata.pattern, "+1-555-0101") is not None

    def test_status_profiling_does_not_seed_allowed_values(self) -> None:
        profile = profile_fixture().get_profile("Status")

        assert profile.data_type == "string"
        # Explicit allowed-values rules are authored later (see
        # suggestions.suggest_allowed_values); profiling only observes.
        assert profile.constraints.allowed_values is None

    def test_high_cardinality_names_get_no_enum_suggestion(self) -> None:
        profile = profile_fixture().get_profile("First Name")

        assert profile.data_type == "string"
        assert profile.constraints.allowed_values is None

    def test_standardized_names_are_empty_on_profiling(self) -> None:
        dictionary = profile_fixture()

        assert dictionary.get_profile("First Name").standardized_name == ""
        assert dictionary.get_profile("Enrollment Year").standardized_name == ""
        assert dictionary.get_profile("GPA").standardized_name == ""

    def test_descriptions_are_empty_on_profiling(self) -> None:
        dictionary = profile_fixture()

        assert dictionary.get_profile("First Name").description == ""
        assert dictionary.get_profile("Enrollment Year").description == ""
        assert dictionary.get_profile("Status").description == ""

    def test_metadata_captures_distinct_missing_and_null_ratio(self) -> None:
        age = profile_fixture().get_profile("Age")

        assert age.metadata.distinct_count == 9
        assert age.metadata.missing_count == 4
        assert age.metadata.null_ratio == pytest.approx(4 / 14)

    def test_numeric_columns_have_mean_median_mode(self) -> None:
        dictionary = profile_fixture()
        # Age column
        age_profile = dictionary.get_profile("Age")
        assert age_profile.metadata.mean_value is not None
        assert age_profile.metadata.median_value is not None
        assert age_profile.metadata.mode_value is not None
        # GPA column
        gpa_profile = dictionary.get_profile("GPA")
        assert gpa_profile.metadata.mean_value is not None
        assert gpa_profile.metadata.median_value is not None
        assert gpa_profile.metadata.mode_value is not None


class TestTypeDetection:
    def test_boolean_and_datetime_dtypes_map_to_canonical_types(self) -> None:
        df = pd.DataFrame(
            {
                "is_active": [True, False, True],
                "created_at": pd.to_datetime(["2024-01-01", "2024-02-01", "2024-03-01"]),
                "name": ["a", "b", "c"],
                "score": [1, 2, 3],
            }
        )

        dictionary = ColumnProfilingStep().profile(df)

        assert dictionary.get_profile("is_active").data_type == "boolean"
        assert dictionary.get_profile("created_at").data_type == "datetime"
        assert dictionary.get_profile("name").data_type == "string"
        assert dictionary.get_profile("score").data_type == "integer"

    def test_year_only_string_column_is_not_detected_as_datetime(self) -> None:
        df = pd.DataFrame({"year": ["2022", "2023", "2024"]})

        profile = ColumnProfilingStep().profile(df).get_profile("year")

        assert profile.data_type == "integer"
        # Observed range is reported as statistics only, never as a constraint
        assert profile.constraints.min_value is None
        assert profile.constraints.max_value is None
        assert profile.metadata.min_value == 2022.0
        assert profile.metadata.max_value == 2024.0

    def test_email_column_pattern_observed_in_metadata(self) -> None:
        df = pd.DataFrame({"email": ["a@example.com", "b@example.org"]})

        profile = ColumnProfilingStep().profile(df).get_profile("email")

        assert profile.data_type == "string"
        assert profile.constraints.regex is None
        assert profile.metadata.pattern is not None
        assert re.fullmatch(profile.metadata.pattern, "a@example.com") is not None

    def test_placeholder_strings_counted_as_missing(self) -> None:
        df = pd.DataFrame({"notes": ["x", "N/A", "", "y", "-"]})

        profile = ColumnProfilingStep().profile(df).get_profile("notes")

        assert profile.metadata.missing_count == 3
        assert profile.metadata.null_ratio == 0.6
        assert profile.metadata.distinct_count == 2

    def test_numpy_dtypes_map_to_canonical_types(self) -> None:
        df = pd.DataFrame(
            {
                "i": np.array([1, 2], dtype=np.int64),
                "f": np.array([1.5, 2.5], dtype=np.float64),
                "b": np.array([True, False]),
                "d": np.array(["2024-01-01", "2024-01-02"], dtype="datetime64[ns]"),
                "s": np.array(["a", "b"], dtype=object),
            }
        )

        dictionary = ColumnProfilingStep().profile(df)

        assert dictionary.get_profile("i").data_type == "integer"
        assert dictionary.get_profile("f").data_type == "float"
        assert dictionary.get_profile("b").data_type == "boolean"
        assert dictionary.get_profile("d").data_type == "datetime"
        assert dictionary.get_profile("s").data_type == "string"

    def test_object_dtype_integers_are_not_detected_as_datetime(self) -> None:
        df = pd.DataFrame({"age": pd.Series([22, None, 31, 25, -5], dtype=object)})

        profile = ColumnProfilingStep().profile(df).get_profile("age")

        assert profile.data_type == "integer"
        assert profile.metadata.min_value == -5.0
        assert profile.metadata.max_value == 31.0

    def test_object_dtype_booleans_are_detected(self) -> None:
        df = pd.DataFrame({"flag": pd.Series([True, False, None], dtype=object)})

        profile = ColumnProfilingStep().profile(df).get_profile("flag")

        assert profile.data_type == "boolean"

    def test_true_false_strings_are_detected_as_boolean(self) -> None:
        df = pd.DataFrame({"flag": ["true", "false", "true"]})

        profile = ColumnProfilingStep().profile(df).get_profile("flag")

        assert profile.data_type == "boolean"

    def test_empty_dataframe_returns_empty_dictionary(self) -> None:
        dictionary = ColumnProfilingStep().profile(pd.DataFrame())

        assert dictionary.profiles == {}


class TestMetadataJsonRoundTrip:
    def test_to_json_preserves_metadata(self) -> None:
        df = pd.DataFrame({"age": [20, 30, None]})

        original = ColumnProfilingStep().profile(df)
        restored = DataDictionary.from_json(original.to_json())

        age = restored.get_profile("age")
        assert age.data_type == "integer"
        assert age.metadata.distinct_count == 2
        assert age.metadata.missing_count == 1
        assert age.metadata.null_ratio == pytest.approx(1 / 3)

    def test_saved_form_omits_metadata(self) -> None:
        df = pd.DataFrame({"age": [20, 30, None]})

        original = ColumnProfilingStep().profile(df)
        payload = json.loads(original.to_saved_json())

        assert "metadata" not in payload["profiles"]["age"]
        # The full form (used for in-app round trips) still preserves metadata.
        full = json.loads(original.to_json())
        assert full["profiles"]["age"]["metadata"]["distinct_count"] == 2

    def test_from_json_rejects_unknown_metadata_keys(self) -> None:
        payload = (
            '{"profiles": {"age": {"data_type": "integer", '
            '"metadata": {"distinct_count": 2, "typo": 1}}}'
        )
        with pytest.raises(ValueError):
            DataDictionary.from_json(payload)

    def test_metadata_is_a_column_metadata_instance(self) -> None:
        profile = profile_fixture().get_profile("Age")

        assert isinstance(profile.metadata, ColumnMetadata)

    def test_from_json_canonicalizes_metadata_data_type(self) -> None:
        payload = (
            '{"profiles": {"age": {"data_type": "integer", '
            '"metadata": {"data_type": "int", "distinct_count": 2}}}}'
        )

        restored = DataDictionary.from_json(payload)

        assert restored.get_profile("age").metadata.data_type == "integer"


class TestCoverageEdgeCases:
    """Edge-case coverage for column profiling private helpers."""

    def test_all_integral_empty_values_returns_false(self) -> None:
        from datacleaner.core.column_profiling import _all_integral

        # Series with only placeholders -> numeric after coercion is NaN-only -> empty
        series = pd.Series(["N/A", "NA", "-"], dtype=object)
        assert _all_integral(series) is False

    def test_looks_like_datetime_empty_mask_returns_false(self) -> None:
        from datacleaner.core.column_profiling import _looks_like_datetime

        series = pd.Series([None, None, None], dtype=object)
        assert _looks_like_datetime(series) is False

    def test_infer_object_type_empty_mask_returns_string(self) -> None:
        from datacleaner.core.column_profiling import _infer_object_type

        series = pd.Series([None, None], dtype=object)
        assert _infer_object_type(series) == "string"

    def test_infer_object_type_datetime_branch(self) -> None:
        from datacleaner.core.column_profiling import _infer_object_type

        # Object strings that parse as datetime ~100% of the time
        series = pd.Series(["2024-01-01", "2024-06-15", "2024-12-31"], dtype=object)
        assert _infer_object_type(series) == "datetime"

    def test_infer_canonical_type_unknown_dtype_falls_back(self) -> None:
        from datacleaner.core.column_profiling import _infer_canonical_type

        # Object column of non-numeric, non-bool strings -> infers "string"
        series = pd.Series(["hello", "world"], dtype=object)
        assert _infer_canonical_type(series) == "string"

    def test_infer_canonical_type_unknown_pandas_dtype_falls_back(self) -> None:
        from datacleaner.core.column_profiling import _infer_canonical_type

        # pd.PeriodDtype is not handled by canonical_data_type -> ValueError -> fallback
        series = pd.Series(pd.period_range("2024-01", periods=3, freq="M"))
        assert _infer_canonical_type(series) == "string"

    def test_infer_canonical_type_valueerror_fallback_to_object_inference(self) -> None:
        from unittest.mock import patch

        from datacleaner.core.column_profiling import _infer_canonical_type, _is_text_dtype

        # Test that when canonical_data_type raises ValueError, it falls back to _infer_object_type
        # Create a series that is NOT text dtype (so it goes to the canonical_data_type path)
        # but we'll make canonical_data_type raise ValueError
        series = pd.Series([1, 2, 3], dtype='int64')  # int64 is not text dtype
        
        # Verify it's not text dtype
        assert not _is_text_dtype(series.dtype)
        
        # Patch canonical_data_type to raise ValueError
        with patch('datacleaner.core.column_profiling.canonical_data_type', side_effect=ValueError("test")):
            # Should fall back to _infer_object_type
            # For [1,2,3] with int64 dtype, _infer_object_type should return "integer" 
            # because all values are numeric and integral
            result = _infer_canonical_type(series)
            assert result == "integer"

    def test_observed_range_empty_returns_none_pair(self) -> None:
        from datacleaner.core.column_profiling import _observed_range

        # Non-numeric placeholders only
        series = pd.Series(["N/A", "NA"], dtype=object)
        assert _observed_range(series) == (None, None)

    def test_suggest_pattern_empty_mask_returns_none(self) -> None:
        from datacleaner.core.column_profiling import _suggest_pattern

        series = pd.Series([None, None], dtype=object)
        assert _suggest_pattern(series) is None

    def test_suggest_allowed_values_empty_mask_returns_none(self) -> None:
        from datacleaner.core.suggestions import suggest_allowed_values

        series = pd.Series([None, None], dtype=object)
        assert suggest_allowed_values(series) is None

    def test_suggest_allowed_values_too_many_unique_returns_none(self) -> None:
        from datacleaner.core.suggestions import suggest_allowed_values

        # > 50 distinct groups should reject the enum suggestion
        series = pd.Series([f"v{i}" for i in range(60)], dtype=object)
        assert suggest_allowed_values(series) is None

    def test_suggest_description_empty_name_returns_stripped(self) -> None:
        from datacleaner.core.column_profiling import _suggest_description

        # A name that strips to empty after whitespace-only splits
        assert _suggest_description("   ") == ""

    def test_describe_column_with_all_placeholders(self) -> None:
        # Column of only missing placeholders -> data_type "string", no min/max
        df = pd.DataFrame({"col": ["N/A", "NA", "-", "NULL"]})

        profile = ColumnProfilingStep().profile(df).get_profile("col")

        assert profile.data_type == "string"
        assert profile.metadata.missing_count == 4
        assert profile.metadata.distinct_count == 0
        assert profile.constraints.min_value is None
        assert profile.constraints.max_value is None
