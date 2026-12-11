import pandas as pd

from datacleaner.core.column_profiling import ColumnProfilingStep
from datacleaner.ui.runner import PipelineSettings
from datacleaner.ui.streamlit_app import run_and_report, run_preview


def test_duplicate_checkbox_controls_pipeline() -> None:
    # Create a DataFrame with duplicate rows and no missing values
    df = pd.DataFrame({
        'A': [1, 2, 2, 3],
        'B': ['x', 'y', 'y', 'z'],
        'C': [1.0, 2.0, 2.0, 3.0]
    })

    # Generate a dictionary via profiling (will produce data types, no constraints)
    profiler = ColumnProfilingStep()
    dictionary = profiler.profile(df)

    # When deduplicate is False, duplicate step should NOT be applied
    cleaned_false, report_false, _ = run_and_report(df, dictionary, PipelineSettings(deduplicate=False))
    transformations_false = report_false.machine_readable["transformations"]
    assert "drop_duplicates" not in transformations_false, \
        f"Unexpected duplicate step when deduplicate=False: {transformations_false}"

    # When deduplicate is True, duplicate step SHOULD be applied
    cleaned_true, report_true, _ = run_and_report(df, dictionary, PipelineSettings(deduplicate=True))
    transformations_true = report_true.machine_readable["transformations"]
    assert "drop_duplicates" in transformations_true, \
        f"Expected duplicate step when deduplicate=True: {transformations_true}"

    # Additionally, verify that duplicates are actually removed when flag is True
    # Original df has 4 rows, with one duplicate pair (rows 1 and 2 index 1&2) => 3 unique rows
    assert len(cleaned_true) == 3, f"Expected 3 rows after deduplication, got {len(cleaned_true)}"
    # When flag is False, no rows should be dropped by duplicate step (but other steps may drop none)
    assert len(cleaned_false) == 4, f"Expected no rows dropped when deduplicate=False, got {len(cleaned_false)}"


def test_duplicate_checkbox_in_preview() -> None:
    df = pd.DataFrame({
        'A': [1, 2, 2, 3],
        'B': ['x', 'y', 'y', 'z'],
        'C': [1.0, 2.0, 2.0, 3.0]
    })
    profiler = ColumnProfilingStep()
    dictionary = profiler.profile(df)

    # Preview with deduplicate=False -> dropped rows should be 0 (assuming no missing/constraint violations)
    _, stats_false = run_preview(df, dictionary, PipelineSettings(deduplicate=False))
    # Impact stats include per-column dropped rows; duplicate step would add to any column?
    # In our impact calculation, dropped rows are counted per column? Actually RunStats
    # increments dropped count for column when action dropped, column empty string?
    # In Duplicate step, column="" (empty). In RunStats, if col is not a known input
    # column, it counts the drop at row level (``row_drops``).
    dropped_false = stats_false.row_drops.dropped
    assert dropped_false == 0, f"Expected 0 dropped rows in preview when deduplicate=False, got {dropped_false}"

    # Preview with deduplicate=True -> dropped rows should be 1 (one duplicate row)
    _, stats_true = run_preview(df, dictionary, PipelineSettings(deduplicate=True))
    dropped_true = stats_true.row_drops.dropped
    assert dropped_true == 1, f"Expected 1 dropped row in preview when deduplicate=True, got {dropped_true}"