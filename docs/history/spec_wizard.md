## Problem Statement

The current DataCleaner Streamlit UI is a single-page flow: upload → auto-profile → edit context → run → report. Users want a **guided wizard** that:
- Shows raw data preview and summary statistics upfront
- Separates rule configuration into a dedicated step with rich per-column controls
- Provides a **preview step** showing sample cleaned rows + per-column impact counts before committing
- Generates a **row-level audit trail** (standalone JSON/CSV) capturing every input row's fate

The DataDictionary should become a **persisted artifact** (version-controlled, CI-validatable) — user edits never overwritten by re-profiling.

## Solution

Redesign the Streamlit UI as a 5-step wizard:
1. **Raw Preview** — first 10 rows of source data
2. **Summary Stats** — read-only per-column: non-null count, null/blank count, unique count, min/max (numeric) or min/max length (categorical), inferred type
3. **Rules Table** — editable per-column: Description, Standardized Name, Type, Min, Max, Drop-if-null checkbox, Allowed Values (CSV), Regex, Transform (select + param), **global Deduplication toggle**
4. **Preview** — 10 cleaned rows + per-column impact table (`dropped`, `transformed` counts)
5. **Proceed** — run pipeline, generate report, enable downloads (cleaned CSV, report JSON, **audit trail JSON/CSV**)

Backend changes:
- Pipeline supports dry-run via cloning for preview
- Audit trail emitted as standalone artifact (one row per input row, including `action=kept`)
- DataDictionary import/export respects user edits (profile only fills gaps on first run)
- `PipelineStep` formalized as public extension point

## User Stories

1. As a data analyst, I want to see the first 10 rows of my raw data after upload, so that I can verify the file loaded correctly before profiling.
2. As a data analyst, I want to see per-column summary statistics (non-null count, null count, unique count, min/max or min/max length, inferred type), so that I understand the data shape before configuring rules.
3. As a data analyst, I want to configure cleaning rules in a dedicated editable table with columns for Description, Standardized Name, Type, Min, Max, Drop-if-null, Allowed Values, Regex, and Transform, so that I have full control over each column's treatment.
4. As a data analyst, I want a global "Drop duplicate rows" toggle in the rules step, so that I can enable/disable deduplication without per-column complexity.
5. As a data analyst, I want a preview step showing 10 sample cleaned rows and a per-column impact table (rows dropped, rows transformed), so that I can verify rules before committing.
6. As a data analyst, I want to download a row-level audit trail (JSON/CSV) with one row per input row showing `input_index`, `output_index`, `action`, `column`, `original_value`, `new_value`, `reason`, so that I have a complete transformation record for compliance/debugging.
7. As a data analyst, I want to export a DataDictionary JSON, edit it externally (add descriptions, tighten constraints, add transforms), re-import it, and have my edits preserved (never overwritten by auto-profiling), so that the dictionary is a version-controlled schema artifact.
8. As a library user, I want `PipelineStep` to be a stable public extension point so I can add custom cleaning steps without forking.
9. As a developer, I want the preview to use a cloned pipeline (no mutation of the main pipeline's recorded steps), so that "Proceed" produces a clean report.

## Implementation Decisions

- **Wizard state machine**: Streamlit session state tracks current step (1–5); each step validates before advancing.
- **Rules table schema**: Single `pd.DataFrame` with columns: `Column`, `Description`, `Standardized Name`, `Type`, `Min`, `Max`, `Drop If Null`, `Allowed Values`, `Regex`, `Transform Type`, `Transform Param`, plus a global `Deduplicate` checkbox outside the table.
- **Transform types**: `none`, `trim`, `lowercase`, `extract_regex`, `map_values` (JSON dict param).
- **Preview implementation**: `CleaningPipeline(dictionary, steps=list(original_pipeline._steps)).run(df)` — clones steps, runs fresh, returns preview df + impact stats computed from step params.
- **Impact stats**: After preview run, iterate `applied_steps`; for `MissingValue`/`ConstraintValidation`/`Duplicate` collect `dropped_indices` per column; for `TypeConversion`/`StandardizedColumnName`/transform steps collect transformed row counts per column.
- **Audit trail schema**: List of dicts with keys: `input_index` (int), `output_index` (int|null), `action` (kept|dropped_missing|dropped_constraint|dropped_duplicate|transformed), `column` (str), `original_value` (any), `new_value` (any), `reason` (str). One row per input row; "kept" rows have empty column/values.
- **DataDictionary persistence**: On first run (no uploaded dict), profile → user edits → export. On re-import, merge: preserve all user-edited fields (description, unit, type, constraints, standardized_name, transforms); only fill missing profiles for new columns.
- **PipelineStep as public API**: Export `PipelineStep` from `datacleaner.core.pipeline`; document subclassing pattern; add `datacleaner.core.steps` module for built-in steps.
- **Adapter pattern**: Deferred — `pandas_adapter.py` remains unused; pipeline stays pandas-specific for now.

## Testing Decisions

- **Unit tests**: 
  - `test_wizard_steps.py` — each step renders correctly, validation works, state advances
  - `test_rules_table.py` — schema round-trip, transform parsing, deduplication toggle
  - `test_preview.py` — cloned pipeline produces correct preview df + impact stats
  - `test_audit_trail.py` — schema matches spec, includes kept rows, maps to pipeline step params
  - `test_dictionary_persistence.py` — import preserves edits, only gaps filled
- **Integration tests**: 
  - `test_wizard_e2e.py` — full upload → preview → stats → rules → preview → proceed flow with sample CSV
- **Prior art**: Existing tests in `tests/` follow pytest + fixture pattern; `test_streamlit_ui.py` uses `streamlit.testing.v1` for UI tests.

## Out of Scope

- Adapter pattern implementation (DuckDB/Polars engines)
- Custom PipelineStep registry/plugin system (just public ABC for now)
- Batch/headless API for wizard (CLI or programmatic multi-file)
- Visual diff in preview (just sample rows + counts)
- Audit trail streaming for large datasets (full in-memory for MVP)

## Further Notes

- The `.scratch/DataCleaner Feature Spec.md` file in the repo contains earlier design notes — this spec supersedes it.
- Consider adding a `CONTEXT.md` entry for "Wizard", "Audit Trail", "DataDictionary Persistence" terms.