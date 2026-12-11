# Plan: Give the run its RunStats module

- **Source**: architecture review 2026-12-08, candidate 3 — `architecture-review-20261208-165259.html` (repo root)
- **Status**: proposed
- **Date**: 2026-12-09
- **Scope**: code refactor + tests + documentation updates. Nothing else from the review is included.

---

## The problem, in plain words

After a cleaning run finishes, DataCleaner shows you "what did the run change?"
— rows dropped, rows transformed, columns renamed or converted, rule
violations. That question has one answer, but today the work of figuring it out
is scattered in the wrong places:

1. **The number-crunching lives in the UI layer.** Three functions in
   `src/datacleaner/ui/runner.py` (`constraint_violations_from_audit`,
   `compute_impact_stats`, `compute_summary_stats`) read the run's audit trail
   and do the math. This is core knowledge ("what did the run change?") being
   computed by a UI module.

2. **The raw record shape is known in four places.** Every audit entry is a
   dict with fields like `action`, `column`, `input_row_index`,
   `transformation`. The schema is defined in `core/steps.py`, but the field
   names are re-read (and could be misspelled) in:
   - `ui/runner.py` — all three stats functions
   - `core/report.py` — picks out dropped rows for the report
   - `ui/artifacts.py` — a hand-written CSV header for the empty case that is
     already stale (it is missing the `transformation` column)
   - `core/steps.py` — the definition itself (this one is correct)

3. **Meaning is smuggled inside strings, then parsed back out.**
   - "Did this column get a type conversion?" is decided by looking for the
     word `"Converted"` inside a free-text reason field (`ui/runner.py` L244).
   - The app metric "Columns transformed" splits the string `"source -> standardized"`
     back apart (`ui/app.py` L473).
   - Row-level drops (duplicates) hide behind a fake column named `"_row"`
     inside the impact dict (`ui/runner.py`).

4. **The Report gets part of its content handed to it by the UI.**
   `Report.generate(...)` takes a `warnings=` parameter — a list of rule
   violations that the *UI runner* had to extract from the audit trail first
   (see the calls in `tests/test_end_to_end.py`). The Report also re-reads
   step `params` (`drop_null_columns`) to build its "transformations" list, so
   drop accounting flows through two parallel channels (audit entries *and*
   step params). This is exactly the split ADR-0001 wanted to avoid: the
   Report cannot be produced from the run's outputs alone.

## The fix, in plain words

Create **one new core module, `RunStats`**, that is built **once** per run from
the run's own records (audit trail, applied steps, dictionary). It answers
"what did the run change?" with typed values — counts, name pairs, violation
records — instead of dicts-of-strings. Everything that needs those numbers
reads them from `RunStats`:

- `Report.generate` reads violations, dropped rows, and the step list from it
  (the `warnings=`, `audit=`, and `applied_steps=` parameters go away).
- The preview metrics, impact matrix, and per-column panels in the UI read it
  (the string parsing disappears).
- `ui/runner.py` keeps only two jobs: assembling the pipeline, and turning
  stats into display rows.

The audit-entry schema is then known in exactly one reading place: `RunStats`.

---

## The new interface

New file: `src/datacleaner/core/run_stats.py`. Sketch (naming negotiable;
mypy-strict compatible, ruff line-length 100):

```python
"""Run statistics: what did one cleaning run change?

Built once from the run's audit trail, applied steps, and data dictionary.
This is the only module outside core/steps.py that reads audit entry fields.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from datacleaner.core.data_dictionary import DataDictionary
from datacleaner.core.steps import AuditTrail


@dataclass(frozen=True)
class Violation:
    """One validate_* rule violation, shaped for the report's warnings."""
    column: str
    value: Any
    constraint: str  # "validate_values" | "validate_regex"


@dataclass(frozen=True)
class ColumnImpact:
    """Per-column counts of dropped and transformed cells/rows."""
    dropped: int = 0
    transformed: int = 0


@dataclass(frozen=True)
class ColumnRename:
    """A column's source name and the standardized name it became."""
    source: str
    standardized: str


@dataclass(frozen=True)
class StepDrops:
    """Rows removed by one step, with their input row indices."""
    step: str
    indices: tuple[int, ...]

    @property
    def count(self) -> int:
        return len(self.indices)


@dataclass(frozen=True)
class RunStats:
    input_rows: int
    applied_step_names: tuple[str, ...]          # the report's "transformations" list
    violations: tuple[Violation, ...]
    drops_by_step: tuple[StepDrops, ...]
    impact: Mapping[str, ColumnImpact]           # per source column
    row_drops: ColumnImpact                      # drops not tied to one column (duplicates)
    total_rows_dropped: int
    total_rows_transformed: int
    renames: tuple[ColumnRename, ...]
    columns_type_converted: tuple[str, ...]
    columns_transformed: tuple[str, ...]         # output-side names, survivor-based
    columns_with_violations: tuple[str, ...]
    transformations_applied: Mapping[str, tuple[str, ...]]      # source column -> types
    transformations_configured: Mapping[str, tuple[str, ...]]   # source column -> types
    columns_modified: int                        # renamed ∪ transformed sources

    @classmethod
    def from_run(
        cls,
        audit: AuditTrail,
        applied_steps: list[dict[str, Any]],
        dictionary: DataDictionary,
        *,
        input_columns: list[str],
        input_rows: int,
        output_columns: list[str],
    ) -> "RunStats": ...

    @classmethod
    def empty(cls) -> "RunStats":
        """Zero stats, for degenerate reports (no steps ran)."""
```

Design notes:

- `from_run` takes plain data (lists, ints), **not** DataFrames, so tests can
  build stats from hand-written audit entries alone — the review's "tests use
  audit fixtures, not frames".
- `from_run` requires the dictionary (no `None` fallback). Both real callers
  always have one; the position-based rename fallback in
  `compute_summary_stats` dies with it.
- `RunStats` stores computed results only — it never holds the dictionary or
  frames, so it stays cheap to pass around and safe for Streamlit's
  `st.cache_data` (which pickles the preview's return value).
- `row_drops` replaces the `"_row"` fake-column convention.
- `renames` carries a typed pair; the `"source -> standardized"` string is
  only produced at render time, if anyone still wants it.

## Where each piece of knowledge moves

| Today (knowledge lives here)                      | After (lives here)                                    |
| ------------------------------------------------- | ------------------------------------------------------ |
| `ui/runner.py` `constraint_violations_from_audit` | `RunStats.from_run` (violations)                       |
| `ui/runner.py` `compute_impact_stats`             | `RunStats.from_run` (impact, row_drops)                |
| `ui/runner.py` `compute_summary_stats`            | `RunStats.from_run` (all summary counts)               |
| `core/report.py` dropped-rows extraction (L87–98) | `RunStats.from_run` (drops_by_step)                    |
| `core/report.py` step-params read (`drop_null_columns`, L72–79) | `RunStats.from_run` (applied_step_names) |
| `ui/app.py` inline "Columns transformed" re-derivation (L470–487) | `RunStats.columns_modified`             |
| `"Converted" in reason` string check              | `entry["transformation"] == "convert_type"`            |
| `"a -> b"` string split in `ui/app.py`            | `RunStats.renames` (typed pairs)                       |
| `"_row"` fake column key                          | `RunStats.row_drops`                                   |
| Hand-written audit CSV header (`ui/artifacts.py` L112) | field list defined once in `core/steps.py`        |

## Implementation steps

Do them in order; each step leaves the test suite green unless stated.

### Step 1 — Create `core/run_stats.py` + fixture tests

- Port the logic of the three runner functions into `from_run`, plus:
  - violations with the renamed-column mapping (as today);
  - `applied_step_names` from `applied_steps`, including the existing
    mappings: `apply_transformations` + `drop_null_columns` in params →
    `"drop_missing_values"`; `edit_descriptions` with no edits → skipped;
  - `columns_modified` (renamed sources ∪ transformed sources);
  - type-converted detection via `entry["transformation"] == "convert_type"`.
- New `tests/test_run_stats.py` built from **audit-entry fixtures** (hand-written
  `AuditTrailRow` dicts, small `DataDictionary`, no pipelines, no frames):
  - flag-policy and drop-policy violations surface under standardized names;
  - impact counts per column; duplicate drops land in `row_drops`, not a column;
  - survivor rules: a transformed-then-dropped row is excluded from
    `total_rows_transformed` and `columns_transformed`; a dropped column
    (`drop_column`) is excluded from `columns_transformed` but still listed in
    `transformations_applied`; header-level entries (`input_row_index == -1`)
    never count as rows;
  - renames produce pairs and only count when the standardized name is in the
    output columns;
  - type conversions are detected via the `transformation` identity — including
    the fill-null float-promotion entry (reason text "Column type promoted…",
    which the old `"Converted"` check silently missed);
  - `applied_step_names` mappings (drop_missing_values label, edit skip);
  - `columns_modified` union, no double counting;
  - `empty()` is all zeros.

### Step 2 — `Report.generate` consumes RunStats

In `core/report.py`:

- New signature: `generate(cls, cleaned, dictionary, stats: RunStats, metadata=None)`.
  Delete the `applied_steps`, `input_df`, `warnings`, and `audit` parameters.
- `machine_readable` payload keeps its exact current shape
  (`metadata`, `transformations`, `column_stats`, `warnings`, `dropped_rows`) —
  the schema assertions in
  `tests/test_end_to_end.py::test_report_json_schema_matches_spec` stay
  unchanged (only its own `Report.generate` call updates, per Step 6).
  - `transformations` ← `stats.applied_step_names`
  - `warnings` ← `[{"column": v.column, "value": v.value, "constraint": v.constraint} for v in stats.violations]`
  - `dropped_rows` ← from `stats.drops_by_step` (same `step`/`count`/`indices` shape)
- Human-readable "Input rows" ← `stats.input_rows`.
- Column stats still compute from the cleaned frame here (that is Report's own job).
- Export `RunStats` (and the small record types) from `datacleaner/core/__init__.py`,
  next to `Report`, so `test_package_layout.py` keeps resolving the public API.

### Step 3 — Rewire the final-run path

In `ui/runner.py`:

- `generate_final_results` builds `RunStats.from_run(...)` once after the
  pipeline runs and passes it to `Report.generate`. Return signature
  (`cleaned, report, audit_trail, warnings`) is unchanged.
- Delete `constraint_violations_from_audit`, `compute_impact_stats`,
  `compute_summary_stats` from the UI module.

### Step 4 — Rewire the preview path

- `ui/runner.py`: `run_preview` / `_run_preview_cached` return
  `(preview_cleaned, RunStats)` instead of `(df, impact, summary)`.
  Keep the cached function's cache key exactly as today (data, dictionary,
  two flags) so previews still invalidate correctly.
- `impact_table_rows` and `unified_matrix_rows` stay in `ui/runner.py` (they
  are formatting) but now take `stats: RunStats`; the `"_row"` branch reads
  `stats.row_drops`.
- `ui/app.py`:
  - `preview_df, stats = run_preview(...)`; store `st.session_state.preview_summary = stats`.
  - The four metric boxes read `stats.total_rows_transformed` and
    `stats.columns_modified`; delete the inline re-derivation block (L470–487).
  - `unified_matrix_rows(stats, columns, dictionary=...)`.
- `ui/panels.py` (L381–385): read
  `stats.transformations_applied.get(name, ())` / `transformations_configured`
  from the session-state `RunStats`. Session key name `preview_summary` stays
  (only its value's type changes).

### Step 5 — Small schema-channel cleanups (same knowledge, tiny diffs)

- `core/steps.py`: the legacy `TypeConversion` step tags its audit entries with
  `transformation="convert_type"` (today only the reason string says "Converted").
  This keeps its conversions counted after the string check dies.
- `core/steps.py`: define `AUDIT_ENTRY_FIELDS` (the eight field names) once,
  next to `AuditTrailRow`.
- `ui/artifacts.py`: `audit_trail_csv` builds its empty-case header from
  `AUDIT_ENTRY_FIELDS` — this also fixes the stale header that omits
  `transformation`.

### Step 6 — Update existing tests

- `tests/test_report.py`: all `Report.generate(df, dictionary, applied_steps, …)`
  calls (≈10) build stats instead. Transformations-list and warnings tests
  move to audit fixtures + `RunStats.from_run`; metadata/JSON tests use
  `RunStats.empty()`. Consider a small module-level helper
  (`_stats(audit_entries=(), applied_steps=())`) to keep it one line per test.
- `tests/test_end_to_end.py`: three `warnings=constraint_violations_from_audit(audit)`
  call sites → `stats=RunStats.from_run(audit, pipeline.applied_steps, dictionary, …)`.
- `tests/test_dropped_rows_report.py`, `tests/test_edit_descriptions.py`: same
  pattern at their direct `Report.generate` calls.
- `tests/test_summary_stats_bounds.py`, `tests/test_initial_state.py`,
  `tests/test_impact_stats_standardized.py`, `tests/test_duplicate_checkbox.py`:
  unpack the new `run_preview` return (`preview, stats = …`) and read accessors
  (`stats.total_rows_dropped`, `stats.renames`, `stats.impact`, …). The bounds
  guarantees these tests pin are ported 1:1 into `tests/test_run_stats.py` too.
- No test constructs `preview_summary` directly today; no change needed beyond
  the above.

## Behavior changes to expect (small, intended)

1. **Type-converted detection gets more accurate.** The fill-null statistic
   promotion (float promoted when averaging, `transformation="convert_type"`,
   reason text without the word "Converted") now counts in
   `columns_type_converted`; the old string check missed it.
2. **The audit CSV export's empty-file header gains the `transformation`
   column**, matching the non-empty files.
3. **Nothing else changes for users.** The report JSON payload, the preview
   metrics, the impact matrix, and the artifacts are byte-for-byte the same
   shapes as today.

## Documentation updates (plain language)

### 1. New ADR: `docs/adr/0004-run-stats-computed-once-in-core.md`

Follow the ADR-0003 house format (title, Date/Status/Relates-to line,
Context, Decision, Consequences). Draft content:

> # Run statistics live in core (RunStats); the Report reads them
>
> Date: 2026-12-09 · Status: accepted · Supersedes: nothing · Relates to: ADR-0001
>
> ## Context
> When a run finishes, the app shows what the run changed: rows dropped and
> transformed, columns renamed or converted, rule violations. That math used to
> live in the UI runner (`ui/runner.py`), and the raw audit-record shape was
> re-read in four places. Meaning traveled inside strings ("Converted to…",
> "source -> standardized") that other code had to parse back apart. The Report
> even received its violations as a parameter computed by the UI — so a Report
> could not be produced from the run's outputs alone, the exact coupling
> ADR-0001 removed from the pipeline itself.
>
> ## Decision
> One core module, `RunStats` (`core/run_stats.py`), is built once per run from
> the audit trail, the applied steps, and the data dictionary. It exposes typed
> values (counts, rename pairs, violations, per-step drops). `Report.generate`
> takes a `RunStats` instead of `warnings=`/`audit=`/`applied_steps=`;
> the preview screens and panels read the same object. The UI only formats.
>
> ## Consequences
> - The audit-entry record shape is read in one place (`core/steps.py` defines
>   it, `RunStats` reads it). Misspellings become type errors, not silent zeros.
> - The string conventions are gone: no `"Converted"` substring checks, no
>   `"a -> b"` splitting, no `"_row"` fake column.
> - Tests for run statistics use small hand-written audit entries instead of
>   running pipelines over DataFrames.
> - The report's JSON payload is unchanged.
> - If a future engine (DuckDB) produces a different audit representation, only
>   `RunStats.from_run` adapts — the UI and Report do not.

### 2. Update `docs/architecture.md`

- Add a `RUNSTATS` node to the **Reporting and Artifacts** subgraph:
  `RunStats — core/run_stats.py<br/>(what the run changed, computed once<br/>from the audit trail + steps + dictionary (ADR 0004))`
- Rewire edges: `AUDIT -- "raw entries" --> RUNSTATS`;
  `RUNNER -- "builds RunStats once (audit, steps, dictionary)" --> RUNSTATS`;
  `RUNSTATS -- "violations, drops, step list" --> REPORT`;
  change the `RUNNER --> REPORT` edge label to "cleaned frame + RunStats".
- Update the RUNNER node label: currently "(cached preview, impact and summary
  stats)" → "(pipeline assembly, cached preview, display formatting)".
- Component legend: add `core/run_stats.py` (`RunStats`) to the **Reporting and
  Artifacts** row.
- Key design decisions: extend the "Report separated from execution" bullet —
  the report reads run statistics from `RunStats`
  ([ADR 0004](adr/0004-run-stats-computed-once-in-core.md)).
- Regenerate `docs/images/architecture.png` with the documented mermaid-cli
  command and commit the `.md` + `.png` together.

### 3. Update `README.md`

- "Architecture & Design": update the `Report` & `AuditTrail` bullet — the
  report reads its run statistics (violations, dropped rows) from the core
  `RunStats` module, computed once per run
  ([ADR 0004](docs/adr/0004-run-stats-computed-once-in-core.md)).
- "Project Layout": add `run_stats.py  # RunStats — what one run changed (typed)` under
  `core/`, and trim the `runner.py` comment to "Pipeline assembly, preview caching, display formatting".

### 4. Update `CONTEXT.md`

Add one term to the Language section (keeps docs and code vocabulary aligned):

> **RunStats**:
> The record of what one cleaning run changed: rows dropped and transformed,
> columns renamed, type-converted, or otherwise modified, rule violations, and
> per-step drop details. Computed once by the core from the run's audit trail;
> the Report and the preview screens read it instead of re-computing.
> _Avoid_: stats dict, impact stats, summary stats.

## Verification checklist

1. `python -m pytest tests/ -x -q` — full suite green; the report JSON schema
   test's assertions pass unchanged (its `Report.generate` call updates per
   Step 6, the payload shape does not move).
2. `python -m mypy src/datacleaner/core/run_stats.py src/datacleaner/core/report.py src/datacleaner/ui/runner.py src/datacleaner/ui/app.py src/datacleaner/ui/panels.py --ignore-missing-imports` — no new errors.
3. `python -m mypy src/ --ignore-missing-imports` (changes are widespread).
4. `ruff check src tests` (line length 100).
5. `graphify update .` — refresh the knowledge graph after the code changes
   (per `AGENTS.md`).
6. Manual smoke: `streamlit run src/datacleaner/ui/streamlit_app.py` — load a
   sample file, check the four Summary of changes metrics, the impact matrix,
   the per-column ✓/(0 rows) markers, then Generate Final Results and confirm
   the downloaded report JSON opens with the same sections as before.

## Out of scope

- The other review candidates (1 and 2 are already done — commits `ff597da`,
  `41897fc` / ADR-0003; 4, 5, 6 are separate cards).
- Deleting the legacy `TypeConversion` step (compat-only; separate cleanup).
- Any change to the exported report/audit file formats.
- UI layout or wording changes.

## Decisions I made — flag anything you disagree with

1. **Plan file location**: `docs/plans/run-stats.md` (new folder). The review
   HTML lives at the repo root; say the word and I will move it.
2. **Clean break on `Report.generate`**: the old parameters are removed, not
   deprecated. ~16 test call sites get a one-line stats builder each. Keeping
   a back-compat path would have preserved the exact two-channel problem the
   review flags.
3. **`from_run` takes plain data, not DataFrames** — so stats tests need no
   frames (the review's "tests use audit fixtures, not frames"). Callers pass
   `input_columns`, `input_rows`, `output_columns` explicitly.
4. **Step 5 is included** (TypeConversion tagging + shared CSV header): tiny
   diffs, but they are the same "schema known in four places" leak the card
   describes. Strike them if you want the strictest possible scope.
5. **Report still computes column statistics itself** from the cleaned frame —
   that is report content, not run statistics, and moving it would grow this
   refactor without removing any leak.
