"""Tests for the transposed detailed profile table builder."""

import pandas as pd

from datacleaner.core.data_dictionary import (
    ColumnMetadata,
    ColumnProfile,
    DataDictionary,
)
from datacleaner.ui.streamlit_app import coerced_columns, detailed_profile_rows

METRICS = [
    "Raw Type",
    "Inferred Type",
    "Standardized Name",
    "Description",
    "Min/Max",
    "Mean",
    "Median",
    "Mode",
    "Std Dev",
    "Skewness",
    "Kurtosis",
    "Pattern",
    "Unique Values",
    "Null Count",
]


def _build_dictionary() -> DataDictionary:
    dictionary = DataDictionary()
    dictionary.add_profile(
        ColumnProfile(
            source_name="age",
            data_type="integer",
            source_data_type="int64",
            metadata=ColumnMetadata(
                min_value=20,
                max_value=40,
                mean_value=30.0,
                median_value=30.0,
                mode_value=25.0,
                missing_count=1,
                null_ratio=0.1,
                distinct_count=5,
                pattern=None,
                type_distribution={"integer": 2, "float": 0, "boolean": 0, "datetime": 0, "string": 0, "object": 0},
            ),
        )
    )
    dictionary.add_profile(
        ColumnProfile(
            source_name="name",
            data_type="string",
            source_data_type="object",
            metadata=ColumnMetadata(
                min_value=None,
                max_value=None,
                mean_value=None,
                median_value=None,
                mode_value=None,
                missing_count=0,
                null_ratio=0.0,
                distinct_count=3,
                pattern="[A-Za-z]+",
                type_distribution={"integer": 0, "float": 0, "boolean": 0, "datetime": 0, "string": 3, "object": 0},
            ),
        )
    )
    return dictionary


def test_returns_metric_keyed_dict() -> None:
    """Outer keys are the metric names in order; inner keys are the source column names."""
    table = detailed_profile_rows(_build_dictionary())
    assert list(table.keys()) == METRICS
    for metric in METRICS:
        assert set(table[metric].keys()) == {"age", "name"}


def test_numeric_column_metrics() -> None:
    table = detailed_profile_rows(_build_dictionary())
    assert table["Inferred Type"]["age"] == "integer"
    assert table["Min/Max"]["age"] == "20 / 40"
    assert table["Mean"]["age"] == "30"
    assert table["Median"]["age"] == "30"
    assert table["Mode"]["age"] == "25"
    assert table["Null Count"]["age"] == "1 (10.0%)"
    assert table["Unique Values"]["age"] == "5"
    assert table["Pattern"]["age"] == ""


def test_string_column_min_max_uses_char_length_and_pattern() -> None:
    df = pd.DataFrame({"name": ["Alice", "Bob", "Xyzw"]})
    table = detailed_profile_rows(_build_dictionary(), df)
    # lengths: Alice=5, Bob=3, Xyzw=4 -> min 3, max 5
    assert table["Min/Max"]["name"] == "3 / 5 (chars)"
    assert table["Pattern"]["name"] == "[A-Za-z]+"


def test_distribution_stats_computed_from_df_for_numeric_columns() -> None:
    """Std Dev / Skewness / Kurtosis are computed from the passed dataframe."""
    df = pd.DataFrame({"age": [20, 25, 30, 35, 40]})
    table = detailed_profile_rows(_build_dictionary(), df)
    assert table["Std Dev"]["age"] == "7.91"
    assert table["Skewness"]["age"] == "0"
    assert table["Kurtosis"]["age"] == "-1.2"


def test_distribution_stats_blank_without_df_for_numeric_columns() -> None:
    """Without a dataframe the distribution stats cannot be computed."""
    table = detailed_profile_rows(_build_dictionary())
    assert table["Std Dev"]["age"] == ""
    assert table["Skewness"]["age"] == ""
    assert table["Kurtosis"]["age"] == ""


def test_distribution_stats_blank_for_string_columns_and_short_series() -> None:
    """String columns never get distribution stats; short series are guarded."""
    table = detailed_profile_rows(_build_dictionary(), pd.DataFrame({"name": ["Alice", "Bob", "Xyzw"]}))
    assert table["Std Dev"]["name"] == ""
    assert table["Skewness"]["name"] == ""
    assert table["Kurtosis"]["name"] == ""
    # std needs >= 2 values (ddof=1), skew >= 3, kurt >= 4
    short = detailed_profile_rows(_build_dictionary(), pd.DataFrame({"age": [20]}))
    assert short["Std Dev"]["age"] == ""
    assert short["Skewness"]["age"] == ""
    assert short["Kurtosis"]["age"] == ""


def test_empty_dictionary_returns_empty_dict() -> None:
    assert detailed_profile_rows(DataDictionary()) == {}


def test_rendered_dataframe_has_source_columns_and_metric_rows() -> None:
    """The transposed render must put source columns as columns and metrics as rows."""
    table = detailed_profile_rows(_build_dictionary())
    rendered = pd.DataFrame(table).T.rename_axis("Metric").reset_index()
    # First column is the metric label; remaining columns are source data columns.
    assert list(rendered.columns) == ["Metric", "age", "name"]
    assert list(rendered["Metric"]) == METRICS


def test_raw_type_row_is_canonical_natural_type() -> None:
    """Raw Type maps the source pandas dtype to its natural canonical type."""
    dictionary = DataDictionary()
    for name, detected, source in (
        ("note", "string", "object"),
        ("count", "integer", "int64"),
        ("ratio", "float", "float64"),
        ("when", "datetime", "datetime64[ns]"),
        ("flag", "boolean", "bool"),
    ):
        dictionary.add_profile(
            ColumnProfile(
                source_name=name,
                data_type=detected,
                source_data_type=source,
                metadata=ColumnMetadata(),
            )
        )
    table = detailed_profile_rows(dictionary)
    # None of these differ from the inferred type, so nothing coerces
    assert table["Raw Type"] == {
        "note": "string",
        "count": "integer",
        "ratio": "float",
        "when": "datetime",
        "flag": "boolean",
    }


def test_raw_type_blank_without_recorded_source_dtype() -> None:
    """No recorded raw dtype (e.g. older saved dictionaries) leaves the cell blank."""
    dictionary = DataDictionary()
    dictionary.add_profile(
        ColumnProfile(
            source_name="age",
            data_type="integer",
            metadata=ColumnMetadata(),
        )
    )
    table = detailed_profile_rows(dictionary)
    assert table["Raw Type"]["age"] == ""


def test_raw_type_row_sits_above_inferred_type() -> None:
    """Raw Type is the first metric row, directly above Inferred Type."""
    table = detailed_profile_rows(_build_dictionary())
    metrics = list(table.keys())
    assert metrics.index("Raw Type") == 0
    assert metrics.index("Inferred Type") == 1


def test_coerced_columns_lists_only_raw_vs_inferred_mismatches() -> None:
    """coerced_columns picks columns whose raw type differs from the inferred type."""
    dictionary = DataDictionary()
    for name, detected, source in (
        # Coerced: object column holding datetimes / numbers, float64 holding integral values.
        ("order_date", "datetime", "object"),
        ("quantity", "integer", "object"),
        ("score", "integer", "float64"),
        # Not coerced: raw type already matches the inferred type.
        ("note", "string", "object"),
        ("count", "integer", "int64"),
    ):
        dictionary.add_profile(
            ColumnProfile(
                source_name=name,
                data_type=detected,
                source_data_type=source,
                metadata=ColumnMetadata(),
            )
        )
    table = detailed_profile_rows(dictionary)
    assert coerced_columns(table) == ["order_date", "quantity", "score"]


def test_coerced_columns_skips_columns_without_raw_type() -> None:
    """Columns with no recorded raw type are never reported as coerced."""
    dictionary = DataDictionary()
    dictionary.add_profile(
        ColumnProfile(
            source_name="mystery",
            data_type="datetime",
            metadata=ColumnMetadata(),
        )
    )
    table = detailed_profile_rows(dictionary)
    assert table["Raw Type"]["mystery"] == ""
    assert coerced_columns(table) == []
