"""Pipeline execution and preview orchestration for the Streamlit UI.

Run statistics live in :mod:`datacleaner.core.run_stats` and are built once
per run from the audit trail, the applied steps, and the dictionary. This
module assembles pipelines and turns RunStats into display rows.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import pandas as pd
import streamlit as st

from datacleaner.core.data_dictionary import DataDictionary
from datacleaner.core.pipeline import (
    CleaningPipeline,
    Duplicate,
    EditDescriptions,
    PipelineStep,
    StandardizedColumnName,
)
from datacleaner.core.report import Report
from datacleaner.core.run_stats import ColumnImpact, RunStats
from datacleaner.core.steps import AuditTrail, TransformationStep, description_edits


@dataclass(frozen=True)
class PipelineSettings:
    """The session values that shape which pipeline steps run.

    Passed in as a parameter (instead of read from session state) so the
    pipeline assembly runs — and tests — without a Streamlit runtime. The
    app builds it from ``DefinitionsSession.pipeline_settings()``.
    """

    standardize_columns: bool = False
    deduplicate: bool = False
    description_baseline: dict[str, str] | None = None


# Module-level default for parameter defaults (a frozen dataclass, so sharing
# one instance is safe) — avoids a function call in argument defaults (B008).
_DEFAULT_SETTINGS = PipelineSettings()


def _cleaning_steps(
    dictionary: DataDictionary, settings: PipelineSettings
) -> list[PipelineStep]:
    """Return the pipeline steps to run, gated by rule configuration.

    The cleaning steps only run once the rules have been explicitly
    configured (edited or loaded from an external dictionary). The standardized
    name and duplicate steps are gated independently by their own settings.
    The description step runs only when a description was added or edited
    relative to the settings' baseline snapshot.
    """
    steps: list[PipelineStep] = []
    if settings.standardize_columns:
        steps.append(StandardizedColumnName())
    if description_edits(dictionary, settings.description_baseline):
        steps.append(EditDescriptions(settings.description_baseline))
    if dictionary.configured:
        steps.append(TransformationStep())
    if settings.deduplicate:
        steps.append(Duplicate())
    return steps


def generate_final_results(
    df: pd.DataFrame,
    dictionary: DataDictionary,
    settings: PipelineSettings = _DEFAULT_SETTINGS,
    verbose: bool = True,
    metadata: Mapping[str, Any] | None = None,
) -> tuple[pd.DataFrame, Report, AuditTrail, list[dict[str, Any]]]:
    """Run the cleaning pipeline and build the final Report and AuditTrail.

    Single implementation shared by the UI's "Generate Final Results" path
    and :func:`run_and_report`. The run's statistics are built once from the
    audit trail, the applied steps, and the dictionary, and every generated
    report carries them (validate_* rule violations, dropped rows, applied
    step names). When ``metadata`` is given, both artifacts open with the run
    provenance. Returns the cleaned frame, the report, the audit trail, and
    the pipeline's transformation warnings. Which steps run is decided by
    ``settings`` — passed in by the caller (the app builds it from
    ``DefinitionsSession.pipeline_settings()``), never read from session state.
    """
    pipeline = CleaningPipeline(dictionary)
    for step in _cleaning_steps(dictionary, settings):
        pipeline.add_step(step)
    cleaned = pipeline.run(df)
    audit_trail: AuditTrail = pipeline.get_audit_trail(verbose=verbose)
    if metadata is not None:
        audit_trail = {"metadata": metadata, **audit_trail}
    stats = RunStats.from_run(
        audit_trail,
        pipeline.applied_steps,
        dictionary,
        input_columns=df.columns.tolist(),
        input_rows=len(df),
        output_columns=cleaned.columns.tolist(),
    )
    report = Report.generate(cleaned, dictionary, stats, metadata=metadata)
    return cleaned, report, audit_trail, pipeline.get_warnings()


def run_and_report(
    df: pd.DataFrame,
    dictionary: DataDictionary,
    settings: PipelineSettings = _DEFAULT_SETTINGS,
    verbose: bool = True,
) -> tuple[pd.DataFrame, Report, AuditTrail]:
    """Run the canonical cleaning pipeline on the input and generate the Report and AuditTrail."""
    cleaned, report, audit_trail, _ = generate_final_results(
        df, dictionary, settings=settings, verbose=verbose
    )
    return cleaned, report, audit_trail


def run_preview(
    df: pd.DataFrame,
    dictionary: DataDictionary,
    settings: PipelineSettings = _DEFAULT_SETTINGS,
) -> tuple[pd.DataFrame, RunStats]:
    """Run a preview (dry-run) using a cloned pipeline, returning the cleaned frame and its RunStats.

    The heavy body is cached (see ``_run_preview_cached``) keyed on the data,
    the serialized definitions, and the pipeline settings, so reruns only
    recompute when something that affects the preview actually changed.
    """
    return _run_preview_cached(df, dictionary, settings)


@st.cache_data(
    show_spinner="Computing preview…",
    ttl="15m",
    max_entries=8,
)
def _run_preview_cached(
    df: pd.DataFrame,
    dictionary: DataDictionary,
    settings: PipelineSettings,
) -> tuple[pd.DataFrame, RunStats]:
    """Cached body of :func:`run_preview`.

    The whole settings object is part of the cache key, so a flag toggle or
    baseline change invalidates the preview (the settings shape
    ``_cleaning_steps``' output).
    """
    pipeline = CleaningPipeline(dictionary)
    for step in _cleaning_steps(dictionary, settings):
        pipeline.add_step(step)
    cloned = pipeline.clone()
    preview_cleaned = cloned.run(df)
    stats = RunStats.from_run(
        cloned.get_audit_trail(),
        cloned.applied_steps,
        dictionary,
        input_columns=df.columns.tolist(),
        input_rows=len(df),
        output_columns=preview_cleaned.columns.tolist(),
    )
    return preview_cleaned, stats


def get_empty_standardized_names(dictionary: DataDictionary | None) -> list[str]:
    """Return list of column names that have empty standardized_name."""
    if dictionary is None:
        return []
    return [name for name, profile in dictionary.profiles.items() if not profile.standardized_name]


def impact_table_rows(
    stats: RunStats,
    columns: list[str],
    dictionary: DataDictionary | None = None,
    standardize_columns: bool = False,
) -> list[dict[str, str]]:
    """Render a run's impact stats as display rows for the impact table."""
    rows: list[dict[str, str]] = []
    for col in columns:
        col_impact = stats.impact.get(col, ColumnImpact())
        row: dict[str, str] = {
            "Column": col,
            "Rows Dropped": str(col_impact.dropped),
            "Rows Transformed": str(col_impact.transformed),
        }
        if standardize_columns and dictionary is not None:
            profile = dictionary.profiles.get(col)
            if profile:
                row["Standardized Name"] = profile.standardized_name or ""
        rows.append(row)
    # Add row-level drops (e.g. duplicate removal) if any
    if stats.row_drops.dropped:
        row = {
            "Column": "(entire row)",
            "Rows Dropped": str(stats.row_drops.dropped),
            "Rows Transformed": str(stats.row_drops.transformed),
        }
        if standardize_columns and dictionary is not None:
            row["Standardized Name"] = ""
        rows.append(row)
    return rows


def unified_matrix_rows(
    stats: RunStats,
    columns: list[str],
    dictionary: DataDictionary | None = None,
) -> list[dict[str, str]]:
    """Build rows for the unified impact & transformation matrix.

    Combines the per-column impact stats, configured transformations, and
    applied transformations into one row per source column::

        Source Column | Standardized Name | Configured Rules | Rows Transformed | Rows Dropped

    This replaces the previously separate per-column impact table,
    transformations-configured table, and transformations-applied list.
    """
    rows: list[dict[str, str]] = []
    for col in columns:
        col_impact = stats.impact.get(col, ColumnImpact())
        profile = dictionary.profiles.get(col) if dictionary is not None else None
        rows.append(
            {
                "Source Column": col,
                "Standardized Name": (profile.standardized_name if profile else "") or "",
                "Configured Rules": ", ".join(stats.transformations_configured.get(col, ())),
                "Rows Transformed": str(col_impact.transformed),
                "Rows Dropped": str(col_impact.dropped),
            }
        )
    # Row-level drops (e.g. duplicate removal) are not tied to one column.
    if stats.row_drops.dropped:
        rows.append(
            {
                "Source Column": "(entire row)",
                "Standardized Name": "",
                "Configured Rules": "",
                "Rows Transformed": str(stats.row_drops.transformed),
                "Rows Dropped": str(stats.row_drops.dropped),
            }
        )
    return rows
