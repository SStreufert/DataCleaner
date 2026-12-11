# v1 cleaning model: Transformation + ViolationRemediation, convert_type folded into the chain

DataCleaner's original model only dropped non-conforming rows (constraints, `drop_if_null`, duplicates). We extended it to mutate values while keeping rows. The decision: cleaning operations split into three categories — `Transformation` (cell-mutating, row-preserving), `Constraint` + `ViolationRemediation` (per-column drop | transform-the-offending-cell), and `DropColumn` (structural). `convert_type` is demoted from an implicit pipeline step into an explicit `Transformation` action so users control full ordering (e.g., trim → convert → round → clip). Each `Transformation` may carry an optional cell-level `Condition` (AND-only, operators: is_null, is_not_null, ==, !=, <, <=, >, >=, in, matches_regex), evaluated sequentially against the current cell value. A `Transformation` that fails on a cell keeps the original value and records a warning.

Rationale: unifying type conversion into the transformation chain removes the implicit-step ambiguity (string prep like trim must precede int conversion) and directly serves multi-step columns. Per-column remediation (rather than per-constraint) keeps the UI and model simple. Keeping a `Transformation` distinct from a constraint's transform-remediation avoids two parallel transform mechanisms. `schema_version` + migration for the persisted `DataDictionary` JSON is deliberately deferred to v2 — a known breaking change accepted for v1 scope.

Considered alternatives: (1) keep TypeConversion as a separate implicit step and run Transformations after it — rejected because string-prep transforms then cannot precede conversion; (2) per-constraint-type remediation policy instead of per-column — rejected as UI/metal overload for marginal gain; (3) a single "conditional remap" action instead of optional conditions on every action — rejected as a second, narrower mechanism.

## Addendum (2026-12-09): rule ordering now works as expected

The TransformationStep interpreter was originally implemented with four separate passes:

1. Transform all cells
2. Run `drop_null` 
3. Run `validate_regex` with drop policy
4. Run `validate_values` with drop policy

This had three problems that affect user outcomes:

**Rule ordering was wrong.** If a user authored `set_range(min_policy="null")` followed by `drop_null`, the nulls created by `set_range` would *not* be dropped because `drop_null` ran in a separate final pass, after everything else was already done. All transformations' null-creating policies now correctly feed into each other because the entire chain runs in authored order.

**Audit traces could show corrupted values.** When conditions forced the element-wise path for `validate_regex`/`validate_values` with drop policy, the string `"__VALIDATE_REGEX_DROP__"` or `"__VALIDATE_VALUES_DROP__"` could leak into the audit's `original_value`/`new_value` fields instead of being properly consumed. These marker strings are gone.

**Drop counts could be wrong.** When multiple drop rules affected the same row, only the last rule's drop was recorded, undercounting total rows removed. Now each row is dropped exactly once with a single audit entry recording the *first* reason that determined it should go.

**Conditions now work end to end in the engine.** The Condition editor had been disabled because it relied on the old 4-pass architecture where conditions couldn't be evaluated against intermediate results. A single-pass interpreter with per-cell dispatch makes conditions fully functional in the model, the engine, and saved dictionary files. The disabled UI editor did not come back with it: it was removed on 2026-12-10 (see ADR-0006) rather than kept as unreachable code, so no screen can edit conditions until a redesigned editor lands.
