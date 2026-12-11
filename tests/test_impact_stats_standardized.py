"""Impact/summary counts stay correct when "Standardize column names" is on.

The StandardizedColumnName step renames the DataFrame columns before
TransformationStep runs. Audit entries must keep reporting the dictionary's
source column names — ``RunStats``, the unified impact matrix,
and the per-column panels all key on source names. When the step recorded
the standardized names instead, the impact table showed only the dropped-row
count (misattributed to "(entire row)") and zeros everywhere else.
"""

import pandas as pd

from datacleaner.core.data_dictionary import (
    ColumnConstraints,
    ColumnMetadata,
    ColumnProfile,
    DataDictionary,
)
from datacleaner.core.transformations import validate_values_transformation
from datacleaner.ui.runner import PipelineSettings, run_preview, unified_matrix_rows


def _profile(
    name: str,
    transformations: list,
) -> ColumnProfile:
    return ColumnProfile(
        source_name=name,
        data_type="string",
        source_data_type="",
        constraints=ColumnConstraints(),
        transformations=transformations,
        metadata=ColumnMetadata(data_type="string"),
    )


def test_impact_counts_keyed_by_source_names_with_standardization() -> None:
    """Per-column counts survive the source -> standardized rename."""
    df = pd.DataFrame({"status": ["active", "bogus", "inactive"], "qty": ["10", "20", "999"]})
    dictionary = DataDictionary()
    dictionary.add_profile(
        _profile("status", [validate_values_transformation(["active", "inactive"], on_mismatch="flag")])
    )
    dictionary.add_profile(
        _profile("qty", [validate_values_transformation(["10", "20"], on_mismatch="drop")])
    )
    dictionary.profiles["status"].standardized_name = "Status"
    dictionary.profiles["qty"].standardized_name = "Qty"

    preview, stats = run_preview(
        df, dictionary, PipelineSettings(standardize_columns=True)
    )

    # Row 1 ('bogus') flagged and kept; row 2 ('999') dropped.
    assert len(preview) == 2
    assert list(preview.columns) == ["Status", "Qty"]
    assert stats.total_rows_dropped == 1
    assert stats.total_rows_transformed == 1

    # Impact is keyed by source column names even though the pipeline ran
    # against the standardized ones.
    assert stats.impact["status"].transformed == 1
    assert stats.impact["qty"].dropped == 1
    assert stats.row_drops.dropped == 0  # nothing was dropped at row level

    # The transformed column is reported by its output (standardized) name:
    # the summary metrics map it back to the source for display.
    assert stats.columns_transformed == ("Status",)

    # Per-column panels look up applied transformations by source name.
    assert stats.transformations_applied["status"] == ("validate_values",)
    assert stats.transformations_applied["qty"] == ("validate_values",)

    matrix = unified_matrix_rows(stats, df.columns.tolist(), dictionary=dictionary)
    by_source = {row["Source Column"]: row for row in matrix}
    assert by_source["status"]["Rows Transformed"] == "1"
    assert by_source["qty"]["Rows Dropped"] == "1"
    assert all(row["Source Column"] != "(entire row)" for row in matrix)
