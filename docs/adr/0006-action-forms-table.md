# One ACTION_FORMS table drives the transformation forms

Date: 2026-12-10 · Status: accepted · Supersedes: nothing · Relates to: ADR-0002

## Context

Every cleaning action the UI can build was described by hand-written code copied
across five-plus places: an action list (`V1_TRANSFORMATION_TYPES`), a
descriptions dict (`TRANSFORMATION_DESCRIPTIONS`), three render chains (add,
edit, bulk — the same 12-branch if/elif repeated in `ui/panels.py`), a describe
chain, a build chain, and a seed chain (`ui/transforms_ui.py`), plus two
hand-maintained widget-key lists (the edit-form clear list and the bulk-apply
reset list — the latter had already drifted once: the validate actions' keys
were never reset after an apply).

Widget keys don't match parameter names (`vr_pattern` ↔ `pattern`,
`vv_policy` ↔ `on_mismatch`, `target` ↔ `data_type`); each alias was
re-asserted in every chain, so adding one action meant touching all of them,
and nothing but discipline kept the copies agreeing.

Separately, the Condition editor had been disabled in the UI (2026-12-07)
pending a redesign, leaving ~250 lines of unreachable but maintained callback
code; the engine work of 2026-12-09 (single-pass interpreter, see the ADR-0002
addendum) removed the original technical blocker. An architecture review
(2026-12-08, "Tabulate the Transformation forms") made the case for one table
and left the editor's fate to this card; the decision (2026-12-10) was to
delete it.

## Decision

1. **`ui/transformation_forms.py` holds one `ACTION_FORMS` row per action**:
   the dropdown description, the parameter specs (param name, widget key,
   widget kind, options, default, conditional display via `show_when`), and
   the `build` / `seed` / `describe` hooks. It is the single vocabulary list
   for UI actions; `V1_TRANSFORMATION_TYPES` and `TRANSFORMATION_DESCRIPTIONS`
   are absorbed by it and deleted.
2. **The add, edit, bulk, and describe paths read the table through one shared
   implementation per concern** (`render_params`, `read_params`,
   `build_from_params`, `seed_params`, `clear_param_keys`,
   `describe_transformation`, `ready_to_save`); the per-action if-chains are
   deleted. Add-form-only affordances (data-driven prefill, live previews,
   prefill captions) are table hooks (`initial_seed`, `add_preview`,
   per-param `after_render`) that only the add path invokes.
3. **`TRANSFORMATION_TYPES` remains the model's validator superset.** It also
   accepts the legacy `lowercase` / `uppercase` / `extract_regex` actions that
   saved dictionary files may carry and the engine still runs; they have no
   table row and are not UI actions.
4. **The pure transformation factories live in `core/transformations.py`,
   beside the model.** `ui/transforms.py` keeps only the per-column list
   operations (append / remove / move / replace, column selection, bulk
   apply). The dead `clip_transformation` (it built an invalid `"clip"` type)
   is deleted.
5. **Widget keys keep their current names.** The key↔param alias is declared
   once per parameter (`Param.key`) and verified once by a build∘seed
   round-trip test over all actions
   (`tests/test_transformation_forms.py`) — no Streamlit runtime needed.
6. **The disabled Condition editor is deleted.** Conditions remain valid in
   the model, the engine, and saved dictionary files: dictionaries carrying
   them keep loading, executing, and round-tripping, and their row labels say
   "(if …)". No UI edits conditions until a redesigned editor lands; that
   redesign is deliberately deferred rather than kept alive as unreachable
   code. The build/seed machinery takes no `conditions` argument — a future
   editor would re-introduce it at the call site, deliberately.
7. **set_range keeps a bespoke `render` hook** (one function shared by all
   three forms) instead of forcing its bound-disabled policy selects and
   observed-bound placeholders into the generic widget schema; its build /
   seed / describe / gating are ordinary table entries.

## Consequences

- Adding a UI action is one table row, plus its model validator and factory in
  core. The dropdowns, the four form paths, and both reset lists extend
  automatically.
- The key↔param aliases exist once and are tested once, without a runtime.
- The form paths cannot drift apart: the hand-written bulk reset list that had
  silently stopped resetting the validate widgets is replaced by a list derived
  from the table.
- ~250 lines of unreachable condition-editor code and its maintenance tax are
  gone; the cost of returning conditions to the UI is a fresh, deliberate
  design.
- Minor unified details, invisible in practice: the mapping input is a
  multi-line text area in all three forms (the edit form's precedent), and the
  map_values help text is identical everywhere.
