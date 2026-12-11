# DataCleaner

Tool for cleaning tabular data (CSV by default) and generating a dual‑format report.

## Language

**InputData**:
A tabular dataset supplied to DataCleaner, typically a CSV file.
_Avoid_: RawFile, source

**CleanedData**:
The result of applying cleaning steps, with duplicates removed, missing values handled, impossible values filtered or remediated, values transformed, types converted, and column names standardized.
_Avoid_: SanitizedData, processed data

**Duplicate**:
A row that is identical to another row based on all columns after normalization (TypeConversion and StandardizedColumnName have already run).
_Avoid_: Copy, repeat

**MissingValue**:
A cell that lacks a value (null, empty string, or placeholder).
_Avoid_: Null, blank

**ImpossibleValue**:
A cell value that violates domain constraints (e.g., negative age, dates out of range).
_Avoid_: InvalidValue, outlier

**TypeConversion**:
Changing a column's data type to a target type (e.g., string → integer). Converting text like "1.5" to a whole number drops the digits after the decimal point (toward zero): 1.5 → 1, -1.5 → -1. Converting to float keeps the decimals (1.5 → 1.5); the column's DataType picks the target.
_Avoid_: Casting, coercion

**DataType**:
The canonical vocabulary for column types: integer, float, string, datetime, boolean. Engine‑specific types (e.g., numpy dtypes) map onto these names.
_Avoid_: dtype, numpy type, column type

**StandardizedColumnName**:
A column identifier normalized to a consistent naming convention (e.g., snake_case). The DataDictionary keeps both the original source name and the standardized name for each column.
_Avoid_: RenamedColumn, alias

**CleaningPipeline**:
A reusable, configurable sequence of cleaning steps that can be applied to multiple InputData sets.
_Avoid_: One‑off run, ad‑hoc script

**Report**:
An output artifact documenting the cleaning process, containing both a human‑readable summary and a machine‑readable JSON payload.
_Avoid_: Log, output

**AdditionalInput**:
Supported source formats for DataCleaner beyond CSV. Includes Parquet, XML, JSON, SQL SELECT statements, and Snowflake data source connections.
_Avoid_: RawFile, sourceData

**AdditionalOutput**:
Supported destinations for cleaned data beyond CSV. Includes Parquet files and direct INSERT operations into databases (e.g., Snowflake, PostgreSQL).
_Avoid_: Export, write‑out

**ObjectOrientedPipeline**:
A cleaning pipeline implemented as a set of Python classes with encapsulated state and behavior, enabling extensibility and reuse.
_Avoid_: Script, function‑only pipeline

**PandasLibrary**:
The primary Python library (pandas) used for DataCleaner’s core data manipulation, offering DataFrames and rich transformation APIs.
_Avoid_: Numpy‑only, manual CSV parsing

**DuckDBLibrary**:
An alternative analytical engine (DuckDB) planned for in‑process SQL‑style querying and faster columnar operations. It will plug in through the engine seam described in docs/adr/0003‑engine‑adapter‑handed‑to‑steps.md.
_Avoid_: SQLite, external database server

**DataDictionary**:
A structured description of each column in the input data, including its semantic meaning, unit, and constraints. Keyed by source column name; each profile also carries the standardized column name. Loading an uploaded dictionary replaces the settings of the columns it matches (even blanks) and lists the columns it doesn't match; each column's raw type always comes from the currently loaded data file, never from an uploaded dictionary. Saved dictionary files open with a provenance metadata section (source data file, run timestamp, input/output dictionary file names) plus a `dictionary_status` of `new` (no input dictionary loaded), `modified`, or `identical` relative to the input dictionary file that seeded the run.
_Avoid_: Schema, metadata

**ColumnMetadata**:
Per‑column information captured during profiling (e.g., type, distinct count, min/max, pattern, null ratio).
_Avoid_: ColumnInfo, stats

**ColumnProfile**:
An object that holds the ColumnMetadata together with validation rules such as allowed ranges, regex patterns, or enumerated values. Includes both the source column name and its standardized name.
_Avoid_: Profile, validator

**ColumnConstraints**:
Specific rules for a column, e.g., numeric range (GPA 0‑4), regex for phone numbers with country code, enum of allowed categories. Each constraint carries a ViolationRemediation policy (drop or transform the offending cell). `drop_if_null` is the null‑constraint drop policy; `default_value` supplies the value used when the remediation transforms an enum/regex violation.
_Avoid_: Checks, validation

**Transformation**:
A cleaning action that mutates a cell value while preserving the row (e.g., trim whitespace, change case, fill nulls, round, clip, regex replace). Contrasts with Constraint, which may instead drop the row. Each Transformation may carry an optional cell‑level Condition that gates whether it applies to a given cell.
_Avoid_: rule, mutation, cleanup step

**Condition**:
A cell‑level predicate (operator + value) that determines whether a Transformation runs for a cell. Operators include is_null, is_not_null, ==, !=, <, <=, >, >=, in(list), matches_regex. A Transformation with no Condition always applies.
_Avoid_: filter, guard

**ViolationRemediation**:
The policy applied when a Constraint is violated for a cell. Either DropRow (remove the row) or Transform (mutate the offending cell — e.g., clip to the nearest bound for a range violation, or set to a default for an allowed‑values/regex violation). Null handling is split: filling nulls is a Transformation; dropping rows that contain nulls is a Constraint policy.
_Avoid_: on_error, action

**DropColumn**:
A StructuralAction that removes an entire column from the dataset. (AddColumn is deferred beyond this release.)
_Avoid_: delete column, remove field

**TransformationErrorHandling**:
How a Transformation reacts when it cannot be applied to a cell (e.g., convert_type fails, regex_replace pattern is invalid, fill_null=mean on an all‑null column). Policy: keep the original value and record a warning — never silently drop the row or corrupt the cell.
_Avoid_: on_error, fail

**PerTransformationPreview**:
A UI affordance that runs a single column's transformation chain on the first N rows so the user can verify behaviour before committing the full run.
_Avoid_: live preview only

**NonDestructiveExploration**:
Safeguards that let users experiment without losing work: reset rules back to the auto‑profiled draft, and dry‑run the whole chain on a sample. Built on CleaningPipeline.clone() and run_preview().
_Avoid_: live destructive edits

## StreamlitUI
A lightweight web UI built with Streamlit to guide users through column naming and context entry.
_Avoid_: CLI‑only, static config

**UserUpload**:
File upload widget for the raw data file (CSV, Parquet, etc.).
_Avoid_: Drag‑and‑drop only, no validation

**DefinitionsSession**:
The module that owns what DataCleaner remembers between screen updates: the loaded data file, the DataDictionary, cleaning rules in progress, global settings, results, and their provenance. It performs the three fresh-start moments — new file upload, dictionary load, results generated — so resets are written once.
_Avoid_: scattered session-state access, reset ritual, dual-key echo

**ColumnProfilingStep**:
Automatic profiling of uploaded data to suggest column names and inferred types.
_Avoid_: Manual entry only

**ColumnContextInput**:
Per‑column accordion where the user edits that column's semantics, constraints, and an ordered list of Transformations; supports a bulk‑apply panel to copy a transformation across many columns. Replaces the former single flat CleaningRuleTable for anything beyond trivial rules.
_Avoid_: Implicit assumptions, missing constraints, one‑row‑per‑column table only

**ActionForms**:
The single table that defines every Transformation action the app can build — its label, its parameter widgets, and how widget values map into the DataDictionary. The add, edit, bulk, and describe screens all read from it; adding an action means adding one row. Conditions are editable nowhere: they exist in the model, the engine, and saved dictionary files only.
_Avoid_: per-form if-chains, widget-key alias maps, duplicated action lists.

**ProceedButton**:
User‑triggered action that starts the cleaning pipeline after context confirmation.
_Avoid_: Auto‑run without review

## Progressive Disclosure UI

**ProgressiveDisclosureUI**:
A single-page interface that reveals functionality incrementally as data becomes available, eliminating multi-step wizards in favor of immediate feedback and continuous interaction.

**RawDataPreview**:
A read-only display of the first 10 rows of the uploaded dataset with vertical scrolling capability to inspect more rows if needed.

**ColumnProfilingStats**:
Detailed statistical information about each column including data type distribution, min/max values, null counts, unique value counts, and pattern detection.

**CleaningRuleTable**:
The legacy flat editable table (Source column, Standardized name, Description, Data type, Min, Max, Regex, Allowed values, Drop‑if‑null). Superseded by ColumnContextInput's per‑column accordion for multi‑action rules; retained only for trivial single‑constraint columns.
_Avoid_: the only editing surface

**DuplicateHandling**:
A checkbox control that determines whether rows identical across all columns should be removed during the cleaning process.

**CleanedDataPreview**:
A preview of the dataset after applying cleaning rules, showing the first 10 rows of cleaned data alongside a summary of changes (rows dropped, rows transformed, columns modified).

**AuditFile**:
A machine-readable record documenting the exact set of cleaning rules applied to produce the cleaned output, enabling reproducibility and traceability. For v1 it records the full Transformation chain and ViolationRemediation per column in aggregated form (counts + before/after samples).
_Avoid_: Log, output

**RunStats**:
The record of what one cleaning run changed: rows dropped and transformed, columns renamed, type-converted, or otherwise modified, rule violations, and per-step drop details. Computed once by the core from the run's audit trail; the Report and the preview screens read it instead of re-computing.
_Avoid_: stats dict, impact stats, summary stats

**SaveArtifacts**:
The action that persists four outputs from a cleaning run: (1) the cleaned data file, (2) the audit file documenting applied rules, (3) the data dictionary as applied to the raw data, and (4) a summary report listing file names and changes made.

**DebouncedUpdate**:
A UI optimization that delays automatic preview updates by 500ms after rule changes to prevent excessive computation during rapid editing.

## Rules

- Be opinionated.
- Keep definitions tight.
- Only include terms specific to this project's context.
