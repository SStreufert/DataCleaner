"""Artifact export helpers: CSV/JSON serialization, pagination, and the download ZIP."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime
from typing import Any, Literal, TypedDict

import pandas as pd
import streamlit as st

from datacleaner.core.data_dictionary import DataDictionary
from datacleaner.core.report import Report
from datacleaner.core.steps import AUDIT_ENTRY_FIELDS, AuditTrail


class RunMetadata(TypedDict):
    """Provenance of a cleaning run, written as the first section of the report and audit trail files."""

    source_data_file: str
    run_timestamp: str
    input_data_dictionary_file: str
    output_data_dictionary_file: str


class DictionaryMetadata(RunMetadata):
    """Run provenance written as the first section of saved data dictionary files.

    Extends :class:`RunMetadata` with the saved dictionary's relationship to
    the input dictionary file that seeded the run.
    """

    dictionary_status: Literal["new", "modified", "identical"]


def run_metadata(
    source_file_name: str | None,
    run_timestamp: str,
    input_dictionary_file_name: str | None = None,
) -> RunMetadata:
    """Build the Metadata section written at the top of the report and audit trail files.

    Args:
        source_file_name: Name of the uploaded data file the run started from.
        run_timestamp: Timestamp string used in the artifact file names.
        input_dictionary_file_name: Name of the uploaded data dictionary that
            seeded the run, or None when no dictionary was loaded.
    """
    return {
        "source_data_file": source_file_name or "",
        "run_timestamp": run_timestamp,
        "input_data_dictionary_file": input_dictionary_file_name or "",
        "output_data_dictionary_file": f"data_dictionary_{run_timestamp}.json",
    }


def _saved_form_payload(dictionary: DataDictionary) -> dict[str, Any]:
    """Return a dictionary's saved-file payload (profiles + config) for comparison.

    Both sides of a comparison are serialized in the saved-file shape
    (DataDictionary.to_saved_json: no unit, no per-column statistical
    metadata), so the result reflects exactly what would be written to disk.
    Comparing parsed dicts keeps profile insertion order — which uploads can
    change — from mattering.
    """
    payload: dict[str, Any] = json.loads(dictionary.to_saved_json())
    return payload


def dictionary_metadata(
    run: RunMetadata,
    dictionary: DataDictionary,
    input_dictionary: DataDictionary | None,
) -> DictionaryMetadata:
    """Build the Metadata section written at the top of saved data dictionary files.

    Args:
        run: The run provenance stamped when the results were generated.
        dictionary: The dictionary being exported.
        input_dictionary: The dictionary loaded from the uploaded input
            dictionary file this run, or None when none was loaded.

    The status compares the saved-form content of ``dictionary`` against
    ``input_dictionary``: ``"new"`` when no input was loaded, ``"identical"``
    when the saved content matches it exactly, ``"modified"`` when it differs
    (including machine-added changes such as auto-populated transformations).
    """
    if input_dictionary is None:
        status: Literal["new", "modified", "identical"] = "new"
    elif _saved_form_payload(dictionary) == _saved_form_payload(input_dictionary):
        status = "identical"
    else:
        status = "modified"
    return {**run, "dictionary_status": status}


def cleaned_csv(cleaned: pd.DataFrame) -> str:
    """Serialize the cleaned DataFrame as CSV text for download."""
    return cleaned.to_csv(index=False, lineterminator="\n")


def audit_trail_json(audit: AuditTrail) -> str:
    """Serialize the audit trail as JSON text for download."""
    return json.dumps(audit, indent=2, default=str)


def audit_trail_csv(audit: AuditTrail) -> str:
    """Serialize the audit trail as CSV text for download."""
    if not audit["entries"]:
        # Header derived from the schema's single field list, so it can never
        # drift from the entries' shape.
        return ",".join(AUDIT_ENTRY_FIELDS) + "\n"
    df = pd.DataFrame(audit["entries"])
    return df.to_csv(index=False, lineterminator="\n")


def _generate_timestamp() -> str:
    """Generate timestamp string for filenames: YYYY-MM-DD-HH-MM-SS"""
    # Local wall clock is intentional for user-facing artifact filenames.
    return datetime.now().strftime("%Y-%m-%d-%H-%M-%S")  # noqa: DTZ005


# The two pagination key families the app renders (see paginate_dataframe).
# DefinitionsSession imports this to clear stale pagination state on a new
# upload — the list lives here because this module creates the keys.
PAGINATION_KEY_PREFIXES = ("source_preview", "cleaned_preview")


def paginate_dataframe(
    df: pd.DataFrame,
    key_prefix: str,
    default_page_size: int = 25,
) -> pd.DataFrame:
    """
    Render pagination controls and return the current page slice of the dataframe.

    Args:
        df: DataFrame to paginate
        key_prefix: Unique prefix for session state keys (e.g., "source_preview")
        default_page_size: Default rows per page

    Returns:
        Sliced DataFrame for the current page
    """
    if df is None or len(df) == 0:
        st.caption("No data to display")
        return pd.DataFrame()

    # Session state keys
    page_key = f"{key_prefix}_page"
    size_key = f"{key_prefix}_page_size"

    # Initialize
    if page_key not in st.session_state:
        st.session_state[page_key] = 0
    if size_key not in st.session_state:
        st.session_state[size_key] = default_page_size

    page_size = st.session_state[size_key]
    total_rows = len(df)
    total_pages = max(1, (total_rows + page_size - 1) // page_size)
    current_page = min(st.session_state[page_key], total_pages - 1)

    # Reset page if out of bounds (e.g., after dataframe change)
    if st.session_state[page_key] != current_page:
        st.session_state[page_key] = current_page

    # Pagination controls row
    col1, col2, col3, col4, col5, col6 = st.columns([1, 1, 2, 1, 1, 1])

    # Previous / Next page (material icons; text goes in help/tooltip)
    with col1:
        if st.button(
            ":material/arrow_back:",
            key=f"{key_prefix}_prev",
            disabled=current_page == 0,
            help="Previous page",
        ):
            st.session_state[page_key] = current_page - 1
            st.rerun()
    with col2:
        if st.button(
            ":material/arrow_forward:",
            key=f"{key_prefix}_next",
            disabled=current_page >= total_pages - 1,
            help="Next page",
        ):
            st.session_state[page_key] = current_page + 1
            st.rerun()

    # Page indicator + input
    with col3:
        st.write(f"Page {current_page + 1} of {total_pages}")
    with col4:
        new_page = st.number_input(
            "Go to page",
            min_value=1,
            max_value=total_pages,
            value=current_page + 1,
            key=f"{key_prefix}_page_input",
            label_visibility="collapsed",
        )
        if new_page - 1 != current_page:
            st.session_state[page_key] = new_page - 1
            st.rerun()

    # Page size selector
    with col5:
        st.write("Rows:")
    with col6:
        page_size = st.selectbox(
            "Page size",
            options=[10, 25, 50, 100],
            index=[10, 25, 50, 100].index(page_size),
            key=f"{key_prefix}_size_select",
            label_visibility="collapsed",
        )
        st.session_state[size_key] = page_size
        # Reset to page 0 when page size changes
        st.session_state[page_key] = min(st.session_state[page_key], 0)

    # Row count display
    start_idx = current_page * page_size
    end_idx = min(start_idx + page_size, total_rows)
    st.caption(f"Showing rows {start_idx + 1}\u2013{end_idx} of {total_rows}")

    # Return sliced dataframe
    return df.iloc[start_idx:end_idx]


def create_artifact_zip(
    cleaned: pd.DataFrame,
    report: Report,
    audit_trail: AuditTrail,
    timestamp: str,
    dictionary: DataDictionary | None = None,  # Allow optional dictionary for flexibility
    dictionary_metadata: DictionaryMetadata | None = None,
) -> bytes:
    """Create a ZIP archive containing all artifacts (audit_trail CSV removed as no longer needed)."""
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"cleaned_{timestamp}.csv", cleaned_csv(cleaned))
        zf.writestr(f"report_{timestamp}.json", report.to_json())
        zf.writestr(f"audit_trail_{timestamp}.json", audit_trail_json(audit_trail))
        if dictionary is not None:
            zf.writestr(
                f"data_dictionary_{timestamp}.json",
                dictionary.to_saved_json(metadata=dictionary_metadata),
            )
    return zip_buffer.getvalue()


@st.cache_data(
    show_spinner="Building artifact archive…",
    ttl="15m",
    max_entries=4,
)
def cached_artifact_zip(
    cleaned: pd.DataFrame,
    report: Report,
    audit_trail: AuditTrail,
    timestamp: str,
    dictionary: DataDictionary | None = None,
    dictionary_metadata: DictionaryMetadata | None = None,
) -> bytes:
    """Cached wrapper around :func:`create_artifact_zip`.

    The download button's ``data`` is evaluated on every rerun; without a
    cache the whole archive would be rebuilt (and re-serialized) on each
    widget interaction. The key covers every input the archive is built
    from, so edits to the dictionary or a fresh generation invalidate it.
    """
    return create_artifact_zip(
        cleaned, report, audit_trail, timestamp, dictionary, dictionary_metadata
    )
