"""The StreamlitUI single-page application class."""

from __future__ import annotations

from typing import Any, cast

import pandas as pd
import streamlit as st

from datacleaner.core.column_profiling import ColumnProfilingStep
from datacleaner.core.data_dictionary import DataDictionary
from datacleaner.core.steps import AuditTrail
from datacleaner.ui.artifacts import (
    RunMetadata,
    _generate_timestamp,
    audit_trail_json,
    cached_artifact_zip,
    cleaned_csv,
    dictionary_metadata,
    paginate_dataframe,
    run_metadata,
)
from datacleaner.ui.dictionary_views import coerced_columns, detailed_profile_rows
from datacleaner.ui.formatting import format_memory_usage
from datacleaner.ui.panels import render_bulk_apply_panel, render_column_context_inputs
from datacleaner.ui.runner import (
    generate_final_results,
    get_empty_standardized_names,
    run_preview,
    unified_matrix_rows,
)
from datacleaner.ui.session import DefinitionsSession, current
from datacleaner.ui.upload import UserUpload


def _on_global_setting_change() -> None:
    """Sync every global setting's flag key from its checkbox widget key.

    Registered as the checkboxes' ``on_change`` callback: the widget key
    already holds the new value; the flag follows (replacing the old
    render-time return-assignment bookkeeping).
    """
    current().sync_global_settings()


def _on_auto_type_coercion_toggle() -> None:
    """Apply or remove auto-coercion transformations when the toggle flips.

    Registered as the checkbox's ``on_change`` callback, replacing the old
    prev-value bookkeeping that ran during render (and needed a mid-render
    ``st.rerun()``).
    """
    session = current()
    session.sync_global_settings()
    dictionary = session.dictionary
    if dictionary is None:
        return
    if session.auto_type_coercion:
        from datacleaner.core.suggestions import populate_coercion_transformations

        populate_coercion_transformations(dictionary)
    else:
        from datacleaner.core.suggestions import remove_coercion_transformations

        remove_coercion_transformations(dictionary)


class StreamlitUI:
    """Single-page progressive disclosure interface for data cleaning."""

    def __init__(self) -> None:
        self.profiler = ColumnProfilingStep()
        self.upload = UserUpload()
        self.session = DefinitionsSession()
        # store intermediate objects - only set defaults if missing
        self.session.ensure_defaults()

    def run(self) -> None:
        """Render the single-page app: sidebar upload, profiling, editing, preview, artifacts."""
        st.set_page_config(
            page_title="DataCleaner",
            page_icon=":material/cleaning_services:",
            layout="wide",
        )
        st.title("DataCleaner")

        # Sidebar for file uploads
        with st.sidebar:
            st.header("Data input")
            
            # Data file upload
            uploaded_data = self.upload.render()
            # Only (re)load when a file is present and it differs from the previously loaded one
            if (
                uploaded_data is not None
                and self.session.loaded_file_name != uploaded_data.name
            ):
                try:
                    loaded_df = self.upload.read(uploaded_data)
                except Exception as e:  # noqa: BLE001 - surface any file-parsing error to the user
                    st.error(
                        f"**Couldn't read {uploaded_data.name}.** {e}\n\n"
                        "Things that often fix this: CSV files with an unusual delimiter "
                        "(semicolon, tab) or encoding (try re-saving as UTF-8), Excel "
                        "workbooks saved in the older `.xls` format (convert to `.xlsx`), "
                        "or a JSON file that isn't an array of row objects."
                    )
                    self.session.mark_upload_failed()
                else:
                    # One transition owns every reset: results and their
                    # provenance, dictionary-derived state, global settings
                    # (flags and widget keys), column widgets, pagination.
                    self.session.new_upload(uploaded_data.name, loaded_df)
                    st.success(f"Loaded {uploaded_data.name}")

            # Persistent summary of the loaded file — shown on every rerun so
            # the sidebar always says what data is currently in play.
            if self.session.df is not None:
                loaded_df = self.session.df
                with st.container(border=True):
                    st.markdown(
                        f":material/description: **{self.session.loaded_file_name}**"
                    )
                    st.caption(
                        f"{len(loaded_df):,} rows · {len(loaded_df.columns):,} columns"
                    )

            # Data dictionary upload (conditional on data file)
            if self.session.df is not None:
                st.subheader("Data dictionary")
                # Use a counter-based key so we can reset the uploader after processing
                uploader_key = f"dict_file_uploader_{self.session.dict_uploader_key}"
                uploaded_dict = st.file_uploader(
                    "Upload existing Data Dictionary (JSON)",
                    type=["json"],
                    help="Upload a previously exported DataDictionary to seed this run",
                    key=uploader_key,
                )
                if uploaded_dict is not None:
                    name = uploaded_dict.name
                    if name != self.session.processed_dict_name:
                        try:
                            uploaded_dd = DataDictionary.from_json(uploaded_dict.getvalue().decode("utf-8"))
                        except Exception as e:  # noqa: BLE001 - surface any malformed-dictionary error to the user
                            st.error(f"Failed to load DataDictionary: {e}")
                            uploaded_dd = None
                        if uploaded_dd is not None:
                            # Always load dictionary - replaces all settings for
                            # source columns. The transition stores the merged
                            # dictionary, captures the uploaded descriptions as
                            # the baseline, clears the column widgets, applies
                            # the uploaded global settings, and detects type
                            # mismatches.
                            result = self.session.apply_dictionary_load(
                                uploaded_dd,
                                cast(pd.DataFrame, self.session.df).columns.tolist(),
                                name,
                            )
                            st.success(f"Loaded DataDictionary with {len(uploaded_dd.profiles)} columns")
                            # Populate auto coercion transformations if the
                            # uploaded settings enabled them.
                            if result.coercion_applied:
                                st.rerun()
                            if result.type_mismatches:
                                st.toast(
                                    f":material/warning: Type mismatches detected: {len(result.type_mismatches)} "
                                    f"column(s) differ from source data — see Data Definitions"
                                )
                            # Reset uploader to clear the widget
                            self.session.dict_uploader_key += 1
            else:
                st.file_uploader(
                    "Upload existing Data Dictionary (JSON)",
                    type=["json"],
                    disabled=True,
                    help="Upload a data file first to enable dictionary upload",
                    key="dict_file_uploader_disabled",
                )

            # Show extra columns warning if pending
            if self.session.pending_extra_columns_warning:
                extra_cols = self.session.pending_extra_columns_warning
                if isinstance(extra_cols, list) and all(isinstance(c, str) for c in extra_cols):
                    extra_cols_str = ", ".join(extra_cols)
                else:
                    extra_cols_str = str(extra_cols)
                st.warning(
                    f"Data Dictionary defines one or more columns not present in the source data. "
                    f"The column(s) will be ignored: {extra_cols_str}"
                )
                if st.button("OK", key="dismiss_extra_columns_warning"):
                    self.session.dismiss_extra_columns_warning()
                    st.rerun()

        # Main area - progressive disclosure
        if self.session.df is None:
            st.info(
                "Upload a CSV, Parquet, or JSON file to start. "
                "Excel (.xlsx) workbooks are supported too."
            )
            return

        # Section jump links (anchors on the headers below)
        st.markdown(
            "Jump to · [1. Source](#source) · "
            "[2. Data Definitions](#data-definitions) · "
            "[3. Preview & results](#preview-results)"
        )

        # Ensure we have a dictionary
        if self.session.dictionary is None and self.session.df is not None:
            # The transition captures the description baseline and populates
            # auto-coercion transformations when the setting is enabled.
            self.session.set_dictionary(self.profiler.profile(self.session.df))

        # Raw data preview
        st.header("1. Source", anchor="source")

        # Metrics
        metric_columns = st.columns(3)
        metric_columns[0].metric("Input rows", len(self.session.df) if self.session.df is not None else 0, border=True)
        metric_columns[1].metric("Input columns", len(self.session.df.columns) if self.session.df is not None else 0, border=True)
        metric_columns[2].metric("Memory usage", format_memory_usage(self.session.df.memory_usage(deep=True).sum())
                                 if self.session.df is not None else "0 B", border=True)

        if self.session.df is not None:
            with st.expander("View records", expanded=True):
                paginated_df = paginate_dataframe(self.session.df, "source_preview")
                st.dataframe(paginated_df, height=400, width="stretch")

        # Source-data profile, restored from the pre-refactor UI minus the
        # dictionary-editing rows that section 2's column cards already show.
        if self.session.dictionary is not None:
            with st.expander("Summary stats", expanded=True):
                st.caption(
                    "Profile of the source data: raw and inferred types, ranges, distributions, missing values, uniqueness."
                )
                table = detailed_profile_rows(self.session.dictionary, self.session.df)
                # Hide rows that are dictionary-editing metadata (shown in the
                # Data Definitions cards) or rarely populated (pattern detection
                # only fires for emails and US-style phone numbers).
                for metric in ("Standardized Name", "Description", "Pattern"):
                    table.pop(metric, None)
                if table:
                    stats_df = pd.DataFrame(table).T.rename_axis("Metric").reset_index()
                    # Base styling: right-align data cells, left-align Metric
                    styled = stats_df.style.set_properties(
                        subset=stats_df.columns[1:],
                        **{"text-align": "right !important"},
                    )
                    # Bold the Metric column and headers
                    styled = styled.set_properties(
                        subset=["Metric"],
                        **{"font-weight": "bold !important"},
                    )
                    styled = styled.set_table_styles([
                        {"selector": "th", "props": [("font-weight", "bold !important")]}
                    ])

                    # Highlight coerced cells (text color + background tint)
                    coerced = coerced_columns(table)
                    if coerced:
                        raw_row = stats_df["Metric"] == "Raw Type"
                        styled = styled.set_properties(
                            subset=cast(Any, (raw_row, coerced)),
                            **{
                                "font-weight": "bold !important",
                                "color": "#ff4b4b !important",
                                "background-color": "rgba(255, 75, 75, 0.1) !important",
                            },
                        )
                    st.table(styled, hide_index=True)
                else:
                    st.info("No columns profiled")

        st.divider()
        st.header("2. Data Definitions", anchor="data-definitions")
        st.caption("Edit column settings and constraints or load an existing Data Dictionary")

        # Aggregated type-mismatch notice; per-column details stay in the
        # column cards below.
        mismatches = self.session.type_mismatches
        if mismatches:
            mismatch_cols = ", ".join(sorted(mismatches))
            st.warning(
                f":material/warning: Data type differs from the source data for "
                f"{len(mismatches)} column(s): {mismatch_cols}. The detected type is used."
            )

        st.markdown("**Global settings**")
        with st.container(border=True):
            # The three global settings. Each renders from its keyed widget and
            # syncs the flag key via the on_change callback — no value= / return
            # assignments (Streamlit re-overwrites the flag from the widget's
            # own state on the next render; the sync is the single source of
            # truth for the pair, see DefinitionsSession.GLOBAL_SETTINGS).
            st.checkbox(
                "Remove duplicate rows",
                help="Check to remove duplicate rows during cleaning",
                key="deduplicate_checkbox",
                on_change=_on_global_setting_change,
            )

            st.checkbox(
                "Standardize column names",
                help="Check to standardize column names during cleaning",
                key="standardize_columns_checkbox",
                on_change=_on_global_setting_change,
            )

            # Automatically coerce detected types checkbox. Toggle side effects
            # (populate/remove auto transformations) run in the on_change
            # callback above — no prev-value tracking or mid-render rerun.
            st.checkbox(
                "Automatically coerce raw types to inferred types",
                help=(
                    "Adds convert_type transformations wherever the inferred type differs from the "
                    "raw source type (e.g. OrderDate: string -> datetime). Compare the Raw Type and "
                    "Inferred Type rows in the Summary stats table above."
                ),
                key="auto_type_coercion_checkbox",
                on_change=_on_auto_type_coercion_toggle,
            )

        # Bulk-apply comes first: cover as many columns as possible with shared
        # rules, then fine-tune individual columns in the list below.
        if self.session.dictionary is not None:
            render_bulk_apply_panel(self.session.dictionary)

        st.markdown("**Column-based settings**")
        st.caption(
            "Configure each column's constraints, violation policy, and ordered transformations."
        )
        if self.session.dictionary is not None:
            render_column_context_inputs(self.session.dictionary)

        # Show warning if Standardize column names is enabled but some standardized_name are empty
        if self.session.standardize_columns:
            empty_names = get_empty_standardized_names(self.session.dictionary)
            if empty_names:
                st.error(
                    "All standardized_names must have a value. Update the Data Definitions section."
                )

        # Preview & results: one cohesive section — live dry-run preview while
        # editing, then the finalize step that runs the full pipeline and
        # unlocks the artifact downloads (no separate "Results" section below).
        st.divider()
        st.header("3. Preview & Results", anchor="preview-results")
        if self.session.df is not None and self.session.dictionary is not None:
            preview_df, stats = run_preview(
                self.session.df,
                self.session.dictionary,
                self.session.pipeline_settings(),
            )
            # Store in session state so panels can access per-transformation status
            self.session.preview_stats = stats

            st.markdown("**Summary of changes**")
            col1, col2, col3, col4 = st.columns(4)
            with col1:
                # Live before/after row count: previewed output vs the
                # uploaded input (a negative delta is the rows dropped).
                input_rows = len(self.session.df)
                output_rows = len(preview_df)
                st.metric(
                    "Output Rows",
                    output_rows,
                    delta=output_rows - input_rows,
                    delta_color="off",
#                    border=True,
                    help=f"{input_rows} row(s) before cleaning",
                )
            with col2:
                input_cols = len(self.session.df.columns)
                output_cols = len(preview_df.columns)
                st.metric(
                    "Output Columns",
                    output_cols,
                    delta=output_cols - input_cols,
                    delta_color="off",
#                    border=True,
                    help=f"{input_cols} column(s) before cleaning",
                )
            with col3:
                st.metric("Rows transformed", 
                          stats.total_rows_transformed, 
#                          border=True,
                          )
            with col4:
                # Columns modified: source columns that were renamed or
                # transformed (RunStats unions them so a column counts once).
                st.metric("Columns transformed", 
                          stats.columns_modified, 
#                          border=True,
                          )

            st.markdown("**Preview of cleaned data**")
            paginated_df = paginate_dataframe(preview_df, "cleaned_preview")
            st.dataframe(paginated_df, height=400, width="stretch")

            # Unified impact & transformation matrix: merges the former
            # per-column impact table, transformations-configured table, and
            # transformations-applied list into a single view. Renders
            # regardless of the standardize_columns setting.
            st.markdown("**Impact & transformations**")
            st.caption(
                "All rules configured in Data Definitions. Rows that violate more than "
                "one rule for dropping purposes will only be counted once."
            )
            matrix_rows = unified_matrix_rows(
                stats,
                self.session.df.columns.tolist(),
                dictionary=self.session.dictionary,
            )
            st.dataframe(pd.DataFrame(matrix_rows), hide_index=True)

            # Action buttons
            # The Generate Final Results & Artifacts button is enabled only
            # when there are no results yet or the Data Definitions changed
            # since the last generation (see ui/session.py). Empty standardized
            # names always block generation.
            disable_generate = False
            results_up_to_date = False
            if self.session.standardize_columns:
                empty_names = get_empty_standardized_names(self.session.dictionary)
                if empty_names:
                    disable_generate = True
            if not disable_generate:
                results_up_to_date = self.session.results_exist() and not self.session.results_are_stale()
                disable_generate = results_up_to_date

            verbose_audit = st.checkbox(
                "Enable verbose, per-cell audit trail",
                value=False,
                help="When checked, the audit trail lists every changed cell. Applies next time results are generated.",
            )

            if st.button("Generate Final Results & Artifacts", type="primary", width="stretch", disabled=disable_generate):
                # Generate the run timestamp up front so it can be stamped into
                # the report/audit metadata and reused for the artifact file names.
                timestamp = _generate_timestamp()
                metadata = run_metadata(
                    self.session.loaded_file_name,
                    timestamp,
                    self.session.processed_dict_name,
                )
                # Run actual pipeline and store results
                with st.spinner("Running the cleaning pipeline…"):
                    cleaned, report, audit_trail, pipeline_warnings = generate_final_results(
                        self.session.df,
                        self.session.dictionary,
                        settings=self.session.pipeline_settings(),
                        verbose=verbose_audit,
                        metadata=metadata,
                    )

                # One transition stores everything: results, provenance, the
                # definitions signature (snapshotted AFTER the run — the
                # pipeline may add transformations itself, e.g. convert_type
                # for statistic fill_null, which must not read as a later
                # definitions change), and the one-shot toast flag.
                self.session.store_results(
                    cleaned=cleaned,
                    report=report,
                    audit_trail=audit_trail,
                    warnings=pipeline_warnings,
                    timestamp=timestamp,
                    metadata=metadata,
                )
                st.rerun()
            if results_up_to_date:
                st.caption(
                    ":material/check_circle: Results are up to date — change "
                    "Data Definitions to enable regeneration."
                )
        # Final results & artifacts — unlocked by the button above. The live
        # preview already shows the summary metrics and the unified impact
        # matrix, so only the finalize-specific output lives here.
        if self.session.results_exist() and self.session.dictionary is not None:
#            st.divider()
            # One-shot confirmation after the Generate button (results render
            # below the fold, so point the user at the downloads).
            if self.session.clear_generation_notice():
                st.toast("Final results generated — downloads are available below")
            # Non-blocking staleness notice: definitions changed after these
            # results were generated. Regenerate to refresh.
            if self.session.results_are_stale():
                st.warning(
                    ":material/history: Data Definitions changed since these results "
                    "were generated. Click **Generate Final Results & Artifacts** to refresh them."
                )

            audit_trail = cast(AuditTrail, self.session.audit_trail)
            # results_exist() guarantees these are set; the cast keeps mypy honest.
            cleaned = cast(pd.DataFrame, self.session.cleaned)
            dictionary = cast(DataDictionary, self.session.dictionary)

            # Dropped rows detail (constraint 'drop' policy and duplicate removal)
#            dropped = dropped_rows_detail(st.session_state.report)
#            if dropped:
#                total_dropped = sum(int(d["Rows Dropped"]) for d in dropped)
#                with st.expander(f":material/delete: Dropped rows ({total_dropped})", expanded=False):
#                    st.caption("Rows removed due to constraint violations (policy: 'drop') or duplicate removal.")
#                    st.dataframe(pd.DataFrame(dropped), hide_index=True)

            # Transformation Issues (only when non-empty)
            pipeline_warnings = self.session.pipeline_warnings
            if pipeline_warnings:
                with st.container(border=True):
                    st.subheader(":material/error: Transformation issues")
                    st.caption("Errors encountered during transformation that were skipped (original values kept).")
                    # Format pipeline warnings for display
                    tf_warnings = [
                        {
                            "Column": w.get("column", ""),
                            "Row": str(w.get("row_index", "")),
                            "Transformation": w.get("transformation", ""),
                            "Original Value": str(w.get("original_value", "")),
                            "Reason": w.get("reason", ""),
                        }
                        for w in pipeline_warnings
                    ]
                    st.dataframe(pd.DataFrame(tf_warnings), hide_index=True)

#            st.divider()
            st.subheader("Save artifacts")

            # Sync global settings from session state into the dictionary config
            # before serializing, so saved files carry the current settings.
            if dictionary is not None:
                dictionary.config.remove_duplicates = self.session.deduplicate
                dictionary.config.standardize_column_names = self.session.standardize_columns

            # Retrieve stored timestamp
            timestamp = self.session.artifact_timestamp or _generate_timestamp()

            # Provenance for the dictionary file: reuse the run metadata stamped
            # at generation (rebuild it if results predate that tracking), then
            # classify the current dictionary against the loaded input one.
            run_meta = self.session.run_metadata or run_metadata(
                self.session.loaded_file_name,
                timestamp,
                self.session.processed_dict_name,
            )
            dict_meta = dictionary_metadata(
                cast(RunMetadata, run_meta),
                dictionary,
                self.session.input_dictionary,
            )

            # Save All (ZIP) - primary prominent button
            st.download_button(
                "Save All (ZIP)",
                data=cached_artifact_zip(
                    cleaned,
                    self.session.report,
                    audit_trail,
                    timestamp=timestamp,
                    dictionary=dictionary,
                    dictionary_metadata=dict_meta,
                ),
                file_name=f"cleaned_{timestamp}.zip",
                mime="application/zip",
                width="stretch",
                type="primary",
                help="Save all four files in a single archive.",
            )

            # Individual file downloads in 2-column grid
            col1, col2 = st.columns(2)
            with col1:
                st.download_button(
                    "Save Cleaned Data (CSV)",
                    data=cleaned_csv(cleaned),
                    file_name=f"cleaned_{timestamp}.csv",
                    mime="text/csv",
                    width="stretch",
                    help="The primary output: your data after cleaning, one row per surviving input row, with missing values handled, types converted, transformations applied, and rule violations remediated.",
                )
                st.download_button(
                    "Save Report (JSON)",
                    data=self.session.report.to_json(),
                    file_name=f"report_{timestamp}.json",
                    mime="application/json",
                    width="stretch",
                    help="A machine-readable run summary: transformations applied, per-column statistics (row counts, distinct values, min/max/mean/median/mode), constraint violations, and which rows were dropped by which step.",
                )
            with col2:
                st.download_button(
                    "Save Data Dictionary (JSON)",
                    data=dictionary.to_saved_json(metadata=dict_meta),
                    file_name=f"data_dictionary_{timestamp}.json",
                    mime="application/json",
                    width="stretch",
                    help="The reusable rules file: standardized names, descriptions, data types, constraints (ranges, regex, allowed values), and global settings, plus provenance metadata (source file, run timestamp, input dictionary, and whether this dictionary is new, modified, or identical to it); re-uploadable in future sessions to apply the same rules to new data.",
                )
                st.download_button(
                    "Save Audit Trail (JSON)",
                    data=audit_trail_json(audit_trail),
                    file_name=f"audit_trail_{timestamp}.json",
                    mime="application/json",
                    width="stretch",
                    help="A cell-by-cell record of every change: input row, pipeline step, action, original/new values, and reason; for verification and debugging.",
                )
