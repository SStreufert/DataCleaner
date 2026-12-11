# The pipeline hands the chosen engine to every step (EngineAdapter stays, the global goes)

Date: 2026-12-09 · Status: accepted · Supersedes: nothing · Relates to: ADR-0001

## Context

DataCleaner cleans data with one processing engine: the pandas library. The code also
contains a plug-in point — the `EngineAdapter` — so a different engine (DuckDB) could be
swapped in later. For a long time that plug-in point was broken in three ways:

1. **Choosing an engine did nothing.** `CleaningPipeline(dictionary, adapter=...)`
   accepted an engine choice, then wrote it into `pipeline.py`'s own namespace instead of
   anywhere the steps could see it. It was a silent no-op; nobody in the app or tests ever
   passed one, so the bug never bit.
2. **The steps did not use the plug-in point.** `core/steps.py` grabbed a frozen copy of
   the engine when the app started (an import-time copy of the `engine_adapter` global)
   and never saw any later change.
3. **The real logic bypassed the seam.** The actual "is this cell missing?" and "convert
   this column" logic lived in private copies inside `steps.py`
   (`_is_missing`, `_convert_column`, `_parse_boolean`, `_as_number`) plus a third copy in
   `execution.py` (`_DefaultPandasAdapter`). The copies had drifted: for `"1.5"` →
   integer, the steps' copy truncated to `1`, while the adapter copy raised `TypeError`.

An architecture review (2026-12-08) offered two ways out: delete the seam, or make it
real. DuckDB remains a planned engine (the packaging even carries a `duckdb` optional
dependency), so we chose to keep the seam and repair it.

## Decision

1. **The pipeline holds the chosen engine and hands it to every step.**
   `CleaningPipeline.__init__(dictionary, adapter=None)` stores `self.adapter`
   (defaulting to `PandasAdapter()`), and `run()` passes it into each
   `step.apply(df, dictionary, engine)`. The engine is a required parameter — no
   fallback, no global. `clone()` preserves the engine.
2. **`adapters/pandas_adapter.py` is the single implementation.** The private copies in
   `steps.py` were deleted; steps reach the primitives only through the engine they are
   given (`engine.is_missing`, `engine.convert_column`, `engine.parse_boolean`).
   Scalar helpers that inspect single Python values (`_cell_is_missing`,
   `_cell_is_null`, `_cell_changed`) stay in `core/steps.py` — they are core logic, not
   engine primitives, and would survive a DuckDB engine unchanged.
3. **Deleted as never-used plumbing:** the `engine_adapter` global, the
   `_DefaultPandasAdapter` copy, the `TransformationExecutor` protocol (zero
   implementations), and the `suggest_pattern` stub in the adapter. `AuditRecorder`
   stays: `TransformationStep.record`/`warn` genuinely implement it.
4. **The default import is deferred.** `pandas_adapter` transitively imports the `core`
   package, so a module-level import of `PandasAdapter` inside `core/pipeline.py` would
   be circular (visible when an `adapters` module is imported first). The default is
   resolved inside `CleaningPipeline.__init__` with a function-level import.

## The number rule (integer conversion)

Converting text to a whole number **drops the digits after the decimal point, toward
zero**: `"1.5"` → `1`, `"-1.5"` → `-1`; values that cannot be converted become null
(nullable `Int64`). Converting the same text to *float* keeps the decimals
(`"1.5"` → `1.5`) — the target type is chosen per column in the DataDictionary, and this
rule applies only to integer conversion. This is the behavior the app already had; it is
now implemented once, in `pandas_adapter.convert_column`, and pinned by tests.

## Consequences

- Passing `adapter=SomeEngine()` to `CleaningPipeline` finally has an effect.
  `tests/test_engine_threading.py` guards the hand-off with a recording test double — the
  test fails if anyone reintroduces a global or drops the parameter.
- One copy of each building block, fully tested in `tests/test_pandas_adapter.py`; the
  crash path in the never-used adapter copy is gone.
- `CleaningPipeline.__init__` keeps its `adapter` keyword; the unused
  `TransformationExecutor` export is removed from `datacleaner.core`'s public API.
- **Opening the door for DuckDB later:** write a `DuckDBAdapter` implementing
  `is_missing`, `convert_column`, and `parse_boolean`, and pass it as
  `CleaningPipeline(dictionary, adapter=DuckDBAdapter())`. No core changes should be
  needed. If cell-level semantics ever diverge per engine, revisit keeping the scalar
  helpers in core.
