
import pandas as pd

from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary
from datacleaner.core.pipeline import (
    CleaningPipeline,
    Duplicate,
    StandardizedColumnName,
    TypeConversion,
)
from datacleaner.core.report import Report
from datacleaner.core.run_stats import RunStats


def test_duplicate_step_drops_rows_and_reports_them() -> None:
    # Create a DataFrame with a duplicate row
    df = pd.DataFrame({
        'A': [1, 2, 1],
        'B': [2, 2, 2]
    })

    # Create a DataDictionary with integer types
    dictionary = DataDictionary()
    dictionary.add_profile(ColumnProfile(source_name='A', standardized_name='a', data_type='integer'))
    dictionary.add_profile(ColumnProfile(source_name='B', standardized_name='b', data_type='integer'))

    # Create a pipeline with all steps
    pipeline = CleaningPipeline(dictionary)
    pipeline.add_step(StandardizedColumnName())
    pipeline.add_step(TypeConversion())
    pipeline.add_step(Duplicate())

    # Run the pipeline
    cleaned = pipeline.run(df)

    # We expect one row to be dropped by the duplicate step
    assert len(cleaned) == 2

    # Generate the report (dropped rows are read from the run statistics,
    # which read the audit trail — the single channel for row removal)
    stats = RunStats.from_run(
        pipeline.get_audit_trail(verbose=False),
        pipeline.applied_steps,
        pipeline.dictionary,
        input_columns=df.columns.tolist(),
        input_rows=len(df),
        output_columns=cleaned.columns.tolist(),
    )
    report = Report.generate(cleaned, pipeline.dictionary, stats)

    # Check that the report indicates that a row was dropped due to being a duplicate
    # We will check the human readable text for a message about dropped duplicates
    # Currently, we expect this to fail because the report doesn't have that information.
    assert "Indices: 2" in report.human_readable

