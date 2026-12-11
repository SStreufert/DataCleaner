"""Streamlit entry point for the DataCleaner single-page app.

Entry point for the Streamlit app:
``streamlit run src/datacleaner/ui/streamlit_app.py``

The implementation lives in focused sibling modules under ``datacleaner.ui``
(upload, dictionary views/IO, runner, artifacts, transforms, panels, app).
This module keeps the ``main()`` entry call and re-exports the historical
public API so existing callers and tests keep working.
"""

from __future__ import annotations

from datacleaner.core.transformations import (
    change_case_transformation,
    fill_null_transformation,
    map_values_transformation,
    trim_transformation,
)
from datacleaner.ui.app import StreamlitUI
from datacleaner.ui.artifacts import (
    _generate_timestamp,
    audit_trail_csv,
    audit_trail_json,
    cleaned_csv,
    create_artifact_zip,
    dictionary_metadata,
    run_metadata,
)
from datacleaner.ui.dictionary_views import coerced_columns, detailed_profile_rows, profile_rows
from datacleaner.ui.formatting import format_memory_usage
from datacleaner.ui.panels import render_bulk_apply_panel, render_column_context_inputs
from datacleaner.ui.report_rows import column_stats_rows
from datacleaner.ui.runner import impact_table_rows, run_and_report, run_preview
from datacleaner.ui.transformation_forms import ACTION_FORMS
from datacleaner.ui.transforms import (
    append_transformation,
    bulk_apply_transformation,
    move_transformation,
    remove_transformation,
    select_columns_by_pattern,
    select_columns_by_type,
)
from datacleaner.ui.upload import UserUpload

__all__ = [
    "ACTION_FORMS",
    "StreamlitUI",
    "UserUpload",
    "_generate_timestamp",
    "append_transformation",
    "audit_trail_csv",
    "audit_trail_json",
    "bulk_apply_transformation",
    "change_case_transformation",
    "cleaned_csv",
    "coerced_columns",
    "column_stats_rows",
    "create_artifact_zip",
    "detailed_profile_rows",
    "dictionary_metadata",
    "fill_null_transformation",
    "format_memory_usage",
    "impact_table_rows",
    "map_values_transformation",
    "move_transformation",
    "profile_rows",
    "remove_transformation",
    "render_bulk_apply_panel",
    "render_column_context_inputs",
    "run_and_report",
    "run_metadata",
    "run_preview",
    "select_columns_by_pattern",
    "select_columns_by_type",
    "trim_transformation",
]

def main() -> None:
    """Streamlit entry point: construct the UI and start the render loop."""
    StreamlitUI().run()


if __name__ == "__main__":
    # Streamlit executes this script as __main__; guard so that importing this
    # module (e.g. from datacleaner.ui) never renders the app a second time.
    main()
