"""Summary-metric bounds: transformed row/column counts stay within the net output.

The Summary of changes boxes show net Rows/Columns next to "Total rows
transformed" and "Columns modified". A row can be transformed and then
dropped by a later drop-policy pass, and a column can be dropped outright
(drop_column), so the transformed counts are survivor-based (see
``RunStats.from_run``). These tests pin that guarantee.
"""

import pandas as pd
import streamlit as st

from datacleaner.core.data_dictionary import (
    ColumnConstraints,
    ColumnMetadata,
    ColumnProfile,
    DataDictionary,
)
from datacleaner.core.transformations import (
    Transformation,
    validate_values_transformation,
)
from datacleaner.ui.runner import run_preview


def _profile(
    source_name: str,
    data_type: str,
    transformations: list[Transformation] | None = None,
) -> ColumnProfile:
    """Build a ColumnProfile with sensible defaults for testing."""
    return ColumnProfile(
        source_name=source_name,
        data_type=data_type,
        source_data_type="",
        constraints=ColumnConstraints(),
        transformations=transformations or [],
        metadata=ColumnMetadata(data_type=data_type),
    )


def test_transformed_counts_stay_within_net_output() -> None:
    """Transformed-then-dropped rows and dropped columns are not counted."""
    df = pd.DataFrame(
        {
            "status": ["active", "pending", "inactive", "active"],
            "amount": ["10", "20", "30", "40"],
            "junk": ["a", "b", "c", "d"],
            "junk2": ["1", "2", "3", "4"],
        }
    )
    dictionary = DataDictionary()
    dictionary.add_profile(
        _profile(
            "status",
            "string",
            [validate_values_transformation(["active", "inactive"], on_mismatch="drop")],
        )
    )
    # Explicit convert_type: every row gets a "transformed" audit entry.
    dictionary.add_profile(
        _profile(
            "amount",
            "float",
            [Transformation(type="convert_type", params={"data_type": "float"})],
        )
    )
    dictionary.add_profile(_profile("junk", "string", [Transformation(type="drop_column")]))
    dictionary.add_profile(_profile("junk2", "string", [Transformation(type="drop_column")]))

    st.session_state.deduplicate = False
    st.session_state.standardize_columns = False

    preview, stats = run_preview(df, dictionary)

    # Row 1 ("pending") is dropped; junk/junk2 columns are dropped.
    assert len(preview) == 3
    assert len(preview.columns) == 2
    assert stats.total_rows_dropped == 1

    # Without survivor-based counting these would be 4 transformed rows
    # (including the dropped one) and 3 modified columns (including the two
    # dropped ones) — both exceeding the net output.
    assert stats.total_rows_transformed == 3
    assert stats.columns_transformed == ("amount",)
    assert stats.total_rows_transformed <= len(preview)
    assert set(stats.columns_transformed) <= set(preview.columns)

    # Panels still see drop_column as applied for the dropped columns.
    assert "drop_column" in stats.transformations_applied["junk"]
    assert "drop_column" in stats.transformations_applied["junk2"]


def test_transformed_counts_match_output_without_drops() -> None:
    """Without drops the counts are unchanged and trivially within bounds."""
    df = pd.DataFrame({"status": ["active", "pending"], "amount": ["10", "20"]})
    dictionary = DataDictionary()
    dictionary.add_profile(
        _profile(
            "amount",
            "float",
            [Transformation(type="convert_type", params={"data_type": "float"})],
        )
    )

    st.session_state.deduplicate = False
    st.session_state.standardize_columns = False

    preview, stats = run_preview(df, dictionary)

    assert len(preview) == 2
    assert stats.total_rows_transformed == 2
    assert stats.columns_transformed == ("amount",)
