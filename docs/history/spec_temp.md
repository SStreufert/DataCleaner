## Problem Statement

Users need a reliable, reusable tool to clean tabular datasets from various sources, obtain clear column semantics, and produce both human‑readable and machine‑readable reports. The current process lacks a guided UI for defining column meanings and constraints, making it error‑prone and non‑reproducible.

## Solution

Provide an object‑oriented Python cleaning library (using Pandas, optionally DuckDB) wrapped in a Streamlit UI. The UI uploads raw data, auto‑profiles columns, and lets users supply a **DataDictionary** via an interactive table before the **CleaningPipeline** runs and generates the dual‑format report.

## User Stories

1. As a data analyst, I want to upload a CSV/Parquet/JSON/XML/SQL result file, so that I can start cleaning without manual file handling.
2. As a data analyst, I want the system to auto‑detect column names and types, so that I see a sensible starting point.
3. As a data analyst, I want to edit each column’s **ColumnProfile** (semantic name, unit, constraints like GPA range 0‑4 or phone regex), so that the cleaning respects domain rules.
4. As a data analyst, I want to confirm or adjust the **DataDictionary** in a table UI, so that the downstream pipeline has accurate metadata.
5. As a developer, I want the cleaning steps to be encapsulated in an **ObjectOrientedPipeline** class hierarchy, so that I can extend or replace steps cleanly.
6. As a developer, I want the pipeline to default to **PandasLibrary** but allow switching to **DuckDBLibrary**, so that I can experiment with performance.
7. As a user, I want the cleaned output saved as CSV, Parquet, or directly INSERTed into a database, so that downstream analysis pipelines can consume it.
8. As a user, I want a JSON report describing transformations, column stats, and any validation warnings, so that I have an audit trail.
9. As a data engineer, I want to reuse the same **CleaningPipeline** on multiple datasets via configuration files, so that I avoid re‑implementing logic.
10. As a data steward, I want the UI to flag columns that violate **ColumnConstraints** (e.g., GPA out of range), so that data quality issues are surfaced early.
11. As a data steward, I want to export the finalized **DataDictionary** as a CSV/JSON, so that documentation stays in sync with the data.
12. As a developer, I want unit tests for each pipeline step and integration tests for the end‑to‑end UI flow, so that future changes are safe.
13. As a project maintainer, I want the issue created with the **ready-for-agent** label, so that the automation pipeline can pick it up.

## Implementation Decisions

- **Modules**: `core/pipeline.py` (ObjectOrientedPipeline, Step base class), `core/data_dictionary.py` (DataDictionary, ColumnProfile, ColumnConstraints), `adapters/pandas_adapter.py`, `adapters/duckdb_adapter.py`, `ui/streamlit_app.py` (StreamlitUI, UserUpload, ColumnProfilingStep, ColumnContextInput, ProceedButton).
- **Interfaces**: `CleaningPipeline.add_step(step: PipelineStep)`, `CleaningPipeline.run(input: InputData) -> CleanedData`. `DataDictionary.get_profile(col_name) -> ColumnProfile`.
- **Technical clarifications**: Use Pandas for default DataFrame ops; DuckDB optional via a flag to `CleaningPipeline.set_engine('duckdb')`. Column profiling performed with Pandas describe + custom heuristics for ranges/regex detection.
- **Architectural decisions**: Keep UI separate from core library; UI calls `pipeline.run` after user confirms `DataDictionary`. Export report via `Report.generate(human=True, json=True)`.
- **Schema changes**: No database schema changes; `AdditionalOutput` supports Parquet via `to_parquet` and DB insert via SQLAlchemy engine.
- **API contracts**: `InputData` accepted as path string or file‑like object; `CleaningPipeline.run` returns tuple `(CleanedData, Report)`.

## Testing Decisions

- **Good test definition**: Verify external behavior only (input file → cleaned output + report), not internal implementation details.
- **Modules to test**: `core/pipeline.py`, `core/data_dictionary.py`, `adapters/*`, and the Streamlit UI flow via `streamlit.testing` utilities.
- **Prior art**: Similar test patterns exist in the `tests/` folder for other projects using `pytest` with fixtures for CSV inputs.

## Out of Scope

- Authentication and credential management for Snowflake or other external databases.
- Real‑time streaming data sources; only batch file uploads are covered.
- Advanced machine‑learning based anomaly detection; only rule‑based constraints are included.

## Further Notes

- The **DataDictionary** can be exported and re‑imported to speed up repeated runs on similar datasets.
- Future work may include a plugin system for custom validation rules.
- The spec is ready for automation; creating the issue with label `ready-for-agent` will trigger downstream agents.
