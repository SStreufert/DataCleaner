# Run statistics live in core (RunStats); the Report reads them

Date: 2026-12-09 · Status: accepted · Supersedes: nothing · Relates to: ADR-0001

## Context

When a run finishes, the app shows what the run changed: rows dropped and
transformed, columns renamed or type-converted, rule violations, and per-step
drop details. That math used to live in the UI runner (`ui/runner.py`), and the
raw audit-record shape (the audit entry's field names) was re-read in four
places — the runner, `core/report.py`, `ui/artifacts.py`, and the schema
definition in `core/steps.py`. Meaning traveled inside strings that other code
had to parse back apart: "did this column get a type conversion?" was decided
by finding the word "Converted" in a free-text reason, the app's
"Columns transformed" metric split `"source -> standardized"` strings, and
row-level drops hid behind a fake column named `"_row"`.

The Report even received its violations as a `warnings=` parameter computed by
the UI, and re-read step `params` (`drop_null_columns`) for its
transformations list — so drop accounting flowed through two parallel channels
(audit entries *and* step params), and a Report could not be produced from the
run's outputs alone. That is the exact coupling ADR-0001 removed from the
pipeline itself; the Report still carried it.

An architecture review (2026-12-08, "Give the run its RunStats module") made
the case for computing these numbers once, in core.

## Decision

1. **One core module, `RunStats` (`core/run_stats.py`), is built once per run**
   from the audit trail, the applied steps, and the data dictionary
   (`RunStats.from_run(...)`). It exposes typed values — counts, rename pairs,
   violation records, per-step drops — never dicts of raw audit entries or
   display strings.
2. **`Report.generate(cleaned, dictionary, stats, metadata=None)` reads its
   run content from `RunStats`.** The `applied_steps=`, `input_df=`,
   `warnings=`, and `audit=` parameters are gone; the violations, dropped
   rows, and applied step names all come from the stats.
3. **The preview screens and panels read the same object.** `run_preview`
   returns `(cleaned_frame, RunStats)`; the app's summary metrics, the impact
   matrix, and the per-column panels read typed accessors. `ui/runner.py`
   keeps pipeline assembly and display-row formatting only.
4. **The audit entry schema is read in one place.** `core/steps.py` defines it
   (`AuditTrailRow`, plus `AUDIT_ENTRY_FIELDS` for its serialized shape);
   `RunStats` is the only module that interprets entries.
5. **Type conversions are identified by the entry's `transformation`
   identity** (`"convert_type"`), not by substring-matching the reason text.

## Consequences

- Misspelling an audit field name is now a type error, not a silent zero.
- The string conventions are gone: no `"Converted"` substring checks, no
  `"a -> b"` splitting, no `"_row"` fake column.
- Tests for run statistics use small hand-written audit entries instead of
  running pipelines over DataFrames (`tests/test_run_stats.py`).
- The Report's machine-readable JSON payload is unchanged.
- ADR-0001's decoupling holds end to end: the Report is generated from the
  run's outputs — cleaned data, dictionary, and RunStats — with no second
  input channel.
- If a future engine (DuckDB) produces a different audit representation, only
  `RunStats.from_run` adapts — the UI and the Report do not.
