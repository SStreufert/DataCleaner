"""Tests for the pandas adapter."""

import numpy as np
import pandas as pd

from datacleaner.adapters.pandas_adapter import (
    as_number,
    convert_column,
    is_missing,
    parse_boolean,
)


class TestIsMissing:
    def test_detects_null_values(self) -> None:
        series = pd.Series([1, None, 3])
        result = is_missing(series)
        expected = pd.Series([False, True, False])
        pd.testing.assert_series_equal(result, expected)

    def test_detects_missing_placeholders(self) -> None:
        series = pd.Series(["ok", "N/A", "ok2", "-"])
        result = is_missing(series)
        expected = pd.Series([False, True, False, True])
        pd.testing.assert_series_equal(result, expected)

    def test_ignores_placeholders_for_non_text_dtypes(self) -> None:
        series = pd.Series([1, 2, 3])  # numeric dtype
        result = is_missing(series)
        expected = pd.Series([False, False, False])
        pd.testing.assert_series_equal(result, expected)

    def test_handles_empty_series(self) -> None:
        series = pd.Series([], dtype=object)
        result = is_missing(series)
        expected = pd.Series([], dtype=bool)
        pd.testing.assert_series_equal(result, expected)


class TestConvertColumn:
    def test_converts_integer_column(self) -> None:
        series = pd.Series(["1", "2", "3"], dtype=object)
        result = convert_column(series, "integer")
        assert result.dtype == "int64"
        assert result.tolist() == [1, 2, 3]

    def test_converts_integer_column_with_nulls(self) -> None:
        series = pd.Series(["1", None, "3"], dtype=object)
        result = convert_column(series, "integer")
        assert str(result.dtype) == "Int64"  # nullable integer
        assert result.iloc[0] == 1
        assert pd.isna(result.iloc[1])
        assert result.iloc[2] == 3

    def test_converts_integer_column_truncates_fractional_values(self) -> None:
        # Integer conversion truncates toward zero: fractional digits are dropped.
        series = pd.Series(["1.5", "-1.5", "2.0"], dtype=object)
        result = convert_column(series, "integer")
        assert result.tolist() == [1, -1, 2]

    def test_converts_integer_column_with_nulls_truncates(self) -> None:
        # Fractional values truncate, unconvertible text becomes null, nulls stay null.
        series = pd.Series(["1.5", None, "hello", "3.0"], dtype=object)
        result = convert_column(series, "integer")
        assert str(result.dtype) == "Int64"
        assert result.iloc[0] == 1  # "1.5" -> 1
        assert pd.isna(result.iloc[1])
        assert pd.isna(result.iloc[2])  # "hello" -> <NA>
        assert result.iloc[3] == 3  # "3.0" -> 3

    def test_converts_float_column(self) -> None:
        series = pd.Series(["1.5", "2.7", "3.14"], dtype=object)
        result = convert_column(series, "float")
        assert result.dtype == "float64"
        assert result.tolist() == [1.5, 2.7, 3.14]

    def test_converts_string_column(self) -> None:
        series = pd.Series([1, 2, 3])
        result = convert_column(series, "string")
        # In pandas, astype("string") returns StringDtype
        from pandas import StringDtype
        assert isinstance(result.dtype, StringDtype)
        assert result.tolist() == ["1", "2", "3"]

    def test_converts_datetime_column(self) -> None:
        series = pd.Series(["2024-01-01", "2024-06-15"])
        result = convert_column(series, "datetime")
        assert result.dtype.kind == "M"  # datetime dtype

    def test_converts_mixed_datetime_formats(self) -> None:
        # Mixed formats must parse per element, matching the profiler's
        # format="mixed" detection logic (see column_profiling).
        series = pd.Series(["2025-01-15", "01/22/25", "15-Feb-2025"])
        result = convert_column(series, "datetime")
        assert result.dtype.kind == "M"
        assert result.notna().all()
        assert [d.strftime("%Y-%m-%d") for d in result] == [
            "2025-01-15",
            "2025-01-22",
            "2025-02-15",
        ]

    def test_converts_datetime_column_with_nulls(self) -> None:
        series = pd.Series(["2024-01-01", None, "2024-06-15"])
        result = convert_column(series, "datetime")
        assert result.dtype.kind == "M"
        assert pd.isna(result.iloc[1])
        assert result.notna().sum() == 2

    def test_converts_boolean_column(self) -> None:
        series = pd.Series(["true", "false", "True", "False"])
        result = convert_column(series, "boolean")
        assert result.dtype == bool
        assert result.tolist() == [True, False, True, False]

    def test_returns_original_series_for_unknown_type(self) -> None:
        series = pd.Series([1, 2, 3])
        result = convert_column(series, "unknown_type")
        pd.testing.assert_series_equal(result, series)


class TestParseBoolean:
    def test_parses_true_values(self) -> None:
        assert parse_boolean(True) is True
        assert parse_boolean(1) is True
        assert parse_boolean(-1) is True
        assert parse_boolean("true") is True
        assert parse_boolean("t") is True
        assert parse_boolean("yes") is True
        assert parse_boolean("1") is True

    def test_parses_false_values(self) -> None:
        assert parse_boolean(False) is False
        assert parse_boolean(0) is False
        assert parse_boolean(0.0) is False
        assert parse_boolean("false") is False
        assert parse_boolean("f") is False
        assert parse_boolean("no") is False
        assert parse_boolean("") is False
        assert parse_boolean("0") is False

    def test_parses_nonzero_floats_as_true(self) -> None:
        assert parse_boolean(0.1) is True
        assert parse_boolean(-0.1) is True

    def test_handles_non_boolean_strings(self) -> None:
        assert parse_boolean("maybe") is False
        assert parse_boolean("2") is False


class TestAsNumber:
    def test_converts_integers_and_floats(self) -> None:
        assert as_number(42) == 42.0
        assert as_number(3.14) == 3.14

    def test_converts_numpy_numbers(self) -> None:
        assert as_number(np.int64(42)) == 42.0
        assert as_number(np.float64(3.14)) == 3.14

    def test_converts_numeric_strings(self) -> None:
        assert as_number("123") == 123.0
        assert as_number("45.67") == 45.67
        assert as_number("0") == 0.0

    def test_returns_none_for_non_numeric(self) -> None:
        assert as_number("abc") is None
        assert as_number("12.34.56") is None
        assert as_number("") is None
        assert as_number(None) is None
        assert as_number([]) is None
        assert as_number({}) is None
