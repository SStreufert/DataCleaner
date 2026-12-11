# Plan: Tabulate the Transformation forms (one ACTION_FORMS table)

- **Source**: architecture review 2026-12-08, candidate 5 — `architecture-review-20261208-165259.html` (repo root)
- **Status**: draft — ready to implement
- **Date**: 2026-12-10
- **Scope**: code refactor + tests + documentation updates (ADR, ADR-0002 correction, architecture.md, README.md, CONTEXT.md). Nothing else from the review is included. Candidates 1–4 are already done (commits `ff597da`, `41897fc`, `ebbf801`, `f08b17b` / ADR-0003, ADR-0004, ADR-0005); candidate 6 is a separate card.
- **User decision recorded 2026-12-10**: the disabled Condition editor is **deleted** (see Step 2 and ADR-0006 §6).

---

## The problem, in plain words

Every cleaning action the app can build — trim, change case, fill nulls, validate
values, and so on — is described by its own hand-written code, and that code is
copied per screen:

1. **The action list exists three times.**
   - `V1_TRANSFORMATION_TYPES` — 12 actions, in `core/transformations.py` L34–49
     (the dropdown's options).
   - `TRANSFORMATION_DESCRIPTIONS` — 12 descriptions, in `ui/transforms_ui.py`
     L40–53 (the dropdown's labels).
   - The widget if-chain — 12 branches, repeated in three render paths (below).
   (`TRANSFORMATION_TYPES`, 15, is the model's own validator list. It accepts
   three extra legacy actions — `lowercase`, `uppercase`, `extract_regex` — that
   saved JSON files may contain and the engine still runs. That superset is
   legitimate and stays. The triplication above is not.)

2. **Four screens each hand-draw the same 12-branch chain.**
   - Add form — `panels.py` L477–662 (`if add_type == "change_case": … elif …`).
   - Edit form — `panels.py` L156–264 (same chain, different widget keys).
   - Bulk form — `panels.py` L793–892 (same chain a third time).
   - Row description — `transforms_ui.py` `_describe_transformation` L104–174
     (12 more branches, plus the "(if …)" and "(auto)" suffixes).

3. **Building and seeding are two more 12-branch chains.**
   - `_build_transformation_from_params` (`transforms_ui.py` L398–471) maps
     widget values → factories.
   - `_seed_edit_widgets` (`transforms_ui.py` L641–701) maps params → widget
     values for the edit form.
   Every branch must agree with every other branch by hand.

4. **Widget keys don't match parameter names, and nobody owns the mapping.**
   `vr_pattern` ↔ `pattern`, `vr_policy` ↔ `on_mismatch`, `vv_policy` ↔
   `on_mismatch`, `target` ↔ `data_type`. Each alias is re-asserted in the
   builder, the seeder, `_EDIT_PARAM_NAMES` (20 hand-listed names, L547–568),
   the bulk-apply reset list (~15 hand-written `del` lines, L865–895), and the
   render keys in all three forms.

5. **Adding one action touches five-plus places** — model validator, factory,
   dropdown list, descriptions dict, three render chains, describe chain, build
   chain, seed chain, two clear lists. The review's estimate: five-plus;
   counting the chains it is closer to ten.

6. **The disabled Condition editor strands ~120 lines of live callbacks**
   (`transforms_ui.py` L234–372 and L791–820; `panels.py`
   `_render_condition_editor` early-returns at L153). Conditions work in the
   engine (since `ff597da`) and round-trip in saved files, but nothing on
   screen can create or edit them. **Decision (2026-12-10): delete the editor.**
   Conditions stay valid in the model, the engine, and saved dictionary files;
   if a UI returns later it will be a fresh design (the old one was disabled
   for being confusing, so its code would not be reused as-is anyway).

## The fix, in plain words

One declarative table — **`ACTION_FORMS`** — with **one row per action**. Each
row says: what the action's parameters are, how they map to widget keys, how to
build a Transformation from them, how to seed them back into a form, and how to
describe the result in one line. The add, edit, bulk, and describe paths all
read from that one table through a small set of shared functions. The pure
factories move next to the model in `core/transformations.py`.

```
add form (panels) ────────┐
edit form (panels) ───────┼──> ACTION_FORMS  (ui/transformation_forms.py — 12 rows)
bulk form (panels) ───────┤      per row: description · params · build · seed · describe · extras
describe (transforms_ui) ─┘
build/seed/clear (transforms_ui callbacks) ──^
factories ──> core/transformations.py (beside the Transformation model)
```

Adding an action becomes: one model validator + one factory in core, one row in
the table. Nothing else.

## The new table (sketch)

New module `src/datacleaner/ui/transformation_forms.py`:

```python
@dataclass(frozen=True)
class Param:
    param: str                 # Transformation.params key, e.g. "on_mismatch"
    key: str                   # widget-key fragment, e.g. "vv_policy" — the alias lives HERE, once
    label: str
    kind: str                  # "text" | "textarea" | "select"
    options: tuple[str, ...] = ()          # for select (e.g. VALIDATE_VALUES_POLICIES)
    default: Any = None
    help: str | None = None
    show_when: tuple[str, str] | None = None   # (param, value): show only when another param equals it
                                               # e.g. ("on_mismatch", "replace") shows the Replacement input
    after_render: Callable[[str], None] | None = None  # captions right under this widget
                                               # (validate_values' prefill/case-variant captions)

@dataclass(frozen=True)
class ActionForm:
    action: str
    description: str                       # dropdown label — absorbs TRANSFORMATION_DESCRIPTIONS
    params: tuple[Param, ...]              # empty for trim / drop_column / drop_null
    build: Callable[[dict[str, Any]], Transformation | None]   # values (keyed by PARAM name) -> Transformation
    seed: Callable[[dict[str, Any]], dict[str, Any]]           # params -> widget values (keyed by PARAM name)
    describe: Callable[[dict[str, Any]], str]                  # params -> "set_range(min=3 (clip), …)"
    initial_seed: Callable[[str], dict[str, Any]] | None = None  # add-form prefill from data (validate_values, convert_type)
    add_preview: Callable[[str], None] | None = None       # add-form live previews (validate_regex, validate_values, convert_type warning)
    blurb: str | None = None                               # bulk-form caption for parameter-less actions (drop_column, drop_null)
    render: Callable[..., None] | None = None              # bespoke widget rendering (set_range only), shared by add/edit/bulk

ACTION_FORMS: dict[str, ActionForm] = { ... }   # 12 rows — THE vocabulary list
```

Machinery — the deep part, one implementation each, replacing five chains:

```python
def action_options() -> list[str]              # dropdown options (absorbs V1_TRANSFORMATION_TYPES + _ACTION_OPTIONS)
def format_action_option(action: str | None) -> str   # "action — description" (absorbs format_transformation_option)
def render_params(action, prefix, suffix="") -> None          # renders the action's widgets for any form path
def read_params(action, prefix, suffix="") -> dict[str, Any]  # widget values keyed by PARAM name (aliases resolved once)
def build_from_params(action, values) -> Transformation | None
def seed_params(action, params, prefix, suffix="") -> None    # writes params back into widget keys
def clear_param_keys(prefix, suffix="") -> None               # pops every row's widget keys — absorbs _EDIT_PARAM_NAMES
                                                              #   and the hand-written bulk reset list
def describe_transformation(tf: Transformation) -> str        # row.describe + " (if …)" + " (auto)"
def ready_to_save(action, values) -> bool                     # save-button gating (set_range: at least one bound)
```

Form-path key schemes stay exactly as today: add = `add_p_{key}_{col}`,
edit = `edit_p_{key}_{col}_{index}`, bulk = `bulk_p_{key}`. Widget keys do not
change, so the AppTest suites keep passing.

`BuildError(message)` replaces the two warning conventions: set_range's specific
"Set a minimum and/or maximum…" warning is raised by its row's `build`; `None`
returns produce today's generic "Could not build the {action} transformation —
check the inputs." The three callbacks drop their `elif action != "set_range"`
special-casing.

## Where each piece of knowledge moves

| Today (knowledge lives here) | After (lives here) |
| --- | --- |
| `V1_TRANSFORMATION_TYPES` (core, 12 actions) | `ACTION_FORMS` row keys, via `action_options()` |
| `TRANSFORMATION_DESCRIPTIONS` (ui/transforms_ui.py L40–53) | `ActionForm.description` |
| Add-form 12-branch chain (`panels.py` L477–662) | `render_params` + rows' params/initial_seed/add_preview |
| Edit-form 12-branch chain (`panels.py` L156–264) | `render_params` + rows (+ "no parameters" caption when a row has none) |
| Bulk-form 12-branch chain (`panels.py` L793–892) | `render_params` + rows + `blurb` |
| `_describe_transformation` 12 branches (L104–174) | rows' `describe` + shared "(if …)"/"(auto)" suffixes in `describe_transformation` |
| `_build_transformation_from_params` 12 branches (L398–471) | rows' `build` (calling the factories) |
| `_seed_edit_widgets` 12 branches (L641–701) | rows' `seed` |
| `_EDIT_PARAM_NAMES`, 20 names (L547–568) | derived from rows (`clear_param_keys`) |
| Bulk reset list, ~15 `del` lines (L865–895) | `clear_param_keys(prefix="bulk_p_")` |
| Widget-key aliases (vr_pattern ↔ pattern, …) | `Param.key` vs `Param.param` — one place, tested once |
| set_range needs-bound gating ×3 forms | `ready_to_save` (one) |
| Factories in `ui/transforms.py` | `core/transformations.py` beside the model |
| Condition editor + callbacks (~250 lines, both files) | deleted (model/engine/file round-trip keep conditions) |

## Implementation steps

Do them in order; each step leaves the test suite green.

### Step 0 — Save this plan into the repo
Copy this file to `docs/plans/transformation-forms.md` (precedent:
`docs/plans/run-stats.md`, `docs/plans/definitions-session.md`).

### Step 1 — Move the pure factories into core
Move `trim_transformation`, `change_case_transformation`,
`drop_column_transformation`, `drop_null_transformation`,
`fill_null_transformation`, `fill_null_statistic_transformation`,
`round_transformation`, `regex_replace_transformation`, and their
`_normalize_conditions` helper from `ui/transforms.py` into
`core/transformations.py` beside `convert_type`/`map_values`/`set_range`/
`validate_regex`/`validate_values`. Add them to `__all__` there.
`ui/transforms.py` keeps the per-column list operations (`append/remove/move/
replace_transformation`, `select_columns_by_type/pattern`,
`bulk_apply_transformation`) — they operate on profiles, not forms; update its
docstring. Delete `clip_transformation` (dead: no callers, and `"clip"` is not
even a valid `TRANSFORMATION_TYPES` member — it would raise if called). Update
imports in `transforms_ui.py`, `streamlit_app.py`, and tests.

### Step 2 — Delete the disabled Condition editor (decision 2026-12-10)
Conditions remain fully supported in the model, the engine, and saved files;
only the unreachable UI surface goes.

- `transforms_ui.py`: delete `_build_condition`, `_read_conditions_from_widgets`,
  `_add_condition_callback`, `_shift_condition_widget_state`,
  `_remove_condition_callback`, `PENDING_COND_DELETE_PREFIX`,
  `_request_condition_delete_callback`, `_cancel_condition_delete_callback`,
  `_edit_cond_pending_key`, `_clear_condition_widgets`,
  `_condition_to_widget_state`, `_read_edit_conditions`,
  `_add_edit_condition_callback`, `_remove_edit_condition_callback`; delete the
  condition seeding in `_start_edit_callback` (L735–742), the condition cleanup
  in `_clear_edit_widgets` (L708–714), the condition reads/clears in
  `_append_transformation_callback` (L383, L389–391) and
  `_bulk_apply_callback` (L848, L898), the `cond_*`/`conds_` prefixes in
  `reset_column_context_widgets` (L212–216), and the now-unused `Condition`
  import. Build/seed calls pass no conditions (factories default to `[]`).
- `panels.py`: delete `_render_condition_editor` (L123–153), its three call
  sites (edit L266–278, add L664–683, bulk L894–911),
  `_CONDITION_OPERATOR_OPTIONS`/`_CONDITION_OPERATOR_DEFAULT`, and the
  condition-related imports.
- Tests: the commented-out condition-UI blocks go away (`test_actions_ui_v1.py`
  L98–106, `test_transformation_edit_ui.py` L244–281); drop
  `tf_edit_conds_Status_0` from the reset test's tuple
  (`test_transformation_edit_ui.py` L313). All condition model/engine/
  persistence tests stay (they don't touch the UI editor).
- Keep the reset prefix list's other entries; `test_definitions_session.py`
  pins `add_p_min_Age`/`tf_edit_Name` clearing — untouched.

### Step 3 — Create `ui/transformation_forms.py` (table + machinery), wired into nothing yet
- Write `Param`, `ActionForm`, the 12 rows, and the machinery functions.
- Port each branch faithfully — identical defaults, labels, help texts, widget
  kinds, aliases, warnings, captions, previews, and gating. Move
  `render_outlier_policy_select`, `OUTLIER_POLICY_DESCRIPTIONS`,
  `_observed_bounds`, `_format_mapping`, and `allowed_values_prefill` here
  (set_range/validate_values are their only consumers).
- New `tests/test_transformation_forms.py`, mostly without a Streamlit runtime:
  - every `ACTION_FORMS` key is a valid `TRANSFORMATION_TYPES` member, and the
    dropdown pins the 12 UI actions (the pin that lived in
    `test_transformation_model.py` L99);
  - **round-trip for every action**: `build_from_params(action,
    row.seed(params))` reproduces an equal Transformation — this is the
    "key-alias offsets tested once" guard;
  - every `show_when`/`after_render` target exists in its row;
  - `describe_transformation` matches `_describe_transformation`'s current
    output for representative params of all 12 actions (frozen before rewiring);
  - `ready_to_save` edges (set_range with/without bounds).

### Step 4 — Rewire the build / seed / describe / clear paths
- `_build_transformation_from_params` → `build_from_params` (update
  `TestSetRangeBuilderGuards` in `test_actions_ui_v1.py` to the new entry
  point; the `conditions` argument disappears with Step 2).
- `_seed_edit_widgets` → `seed_params` (seeding rows are identical; the
  validate_values empty-allowed prefill and the convert_type in-list guard are
  part of the rows' `seed`).
- `_describe_transformation` → `describe_transformation` (update `panels.py`).
- `_append_transformation_callback`, `_save_edit_callback`,
  `_bulk_apply_callback` call `read_params` + `build_from_params`; the
  `elif action != "set_range"` special-cases are replaced by `BuildError`.
- `_clear_edit_widgets` → `clear_param_keys(prefix="edit_p_",
  suffix=f"_{col}_{index}")`; the bulk reset list →
  `clear_param_keys(prefix="bulk_p_")`. `origin` preservation in
  `_save_edit_callback` is unchanged.

### Step 5 — Rewire the three render paths and collapse the vocabulary
- Add form: replace the chain with `initial_seed` (applied when the widget key
  is absent) → `render_params` → `add_preview`. Keep the validate_values
  prefill + case-variant captions (per-widget `after_render`) and the three
  live previews as row hooks so behavior is unchanged.
- Edit form: `render_params`; "This transformation has no parameters." caption
  when a row has none; set_range renders through its shared `render` hook
  (observed-bounds placeholders, bound-disabled policy selects); keep the
  needs-bound gating on Save via `ready_to_save`.
- Bulk form: `render_params`; `blurb` captions for drop_column/drop_null; no
  previews (unchanged); needs-bound gating via `ready_to_save`.
- Dropdowns: `_ACTION_OPTIONS = sorted(ACTION_FORMS)`,
  `format_func=format_action_option`.
- Delete `V1_TRANSFORMATION_TYPES` and `TRANSFORMATION_DESCRIPTIONS`; update
  the re-exports in `core/__init__.py` and `ui/streamlit_app.py` and the tests
  that import them (`test_actions_ui_v1.py` L18/L22 iterate the table instead).
  Leave `TRANSFORMATION_TYPES` as the model's superset with a comment naming
  the three legacy actions.
- panels.py keeps: accordion/row rendering, delete/move/edit buttons, pending-
  delete confirmation, CSS. Its import list from `transforms_ui` shrinks to the
  delete/move/edit callbacks.

### Step 6 — Documentation updates (next section)

## Documentation updates (plain language)

The documents track exactly what this change moves — where form knowledge
lives, and what the UI offers for conditions. Five places:

### 1. New ADR: `docs/adr/0006-action-forms-table.md`

Follow the ADR-0004/0005 house format (title, Date/Status/Relates-to line,
Context, Decision, Consequences). Draft:

> # One ACTION_FORMS table drives the transformation forms
>
> Date: 2026-12-10 · Status: accepted · Relates to: ADR-0002
>
> ## Context
> Every cleaning action the UI can build was described in five-plus hand-written
> places: an action list, a descriptions dict, three render chains (add, edit,
> bulk), a describe chain, a build chain, a seed chain, and two hand-listed
> clear lists. Widget keys don't match parameter names (vr_pattern ↔ pattern)
> and each alias was re-asserted in every chain, so adding one action meant
> touching all of them. Separately, the Condition editor had been disabled
> (2026-12-07) pending a redesign, leaving ~250 lines of unreachable but
> maintained code; the engine work of 2026-12-09 (single-pass interpreter)
> removed the original technical blocker. An architecture review (2026-12-08,
> "Tabulate the Transformation forms") made the case for one table and left the
> editor's fate to this card.
>
> ## Decision
> 1. `ui/transformation_forms.py` holds one `ACTION_FORMS` row per action:
>    description, parameter specs (param name, widget key, widget kind,
>    options, defaults, conditional display), build, seed, describe, and
>    per-form extras. It is the single vocabulary list for UI actions.
> 2. The add, edit, bulk, and describe paths render, build, seed, and describe
>    through one shared implementation per concern; the per-action if-chains
>    are deleted.
> 3. `V1_TRANSFORMATION_TYPES` and `TRANSFORMATION_DESCRIPTIONS` are absorbed
>    by the table. `TRANSFORMATION_TYPES` remains the model's validator
>    superset: it also accepts the legacy `lowercase`/`uppercase`/
>    `extract_regex` actions that saved files may carry and the engine still
>    runs; they are not UI actions.
> 4. The pure transformation factories live in `core/transformations.py`,
>    beside the model.
> 5. Widget keys keep their current names. The key↔param alias is declared
>    once per parameter in the table and verified once by a build∘seed
>    round-trip test over all actions.
> 6. The disabled Condition editor is deleted. Conditions remain valid in the
>    model, the engine, and saved dictionary files, and dictionaries carrying
>    them keep loading, executing, and round-tripping. No UI edits conditions
>    until a redesigned editor lands; that redesign is deliberately deferred,
>    not implicit in kept-around code.
>
> ## Consequences
> - Adding a UI action is one table row (plus its model validator and factory
>   in core).
> - The key↔param aliases exist once and are tested once, without a Streamlit
>   runtime.
> - The dropdown list, the descriptions, and the four form paths cannot drift
>   apart.
> - ~250 lines of unreachable condition-editor code and its maintenance tax are
>   gone; the cost of returning conditions to the UI is a fresh, deliberate
>   design.

### 2. Correct `docs/adr/0002-transformation-remediation-model.md`

The 2026-12-09 addendum ends with "**Conditions now work in the UI.**" — that
overstates: the engine supports them, but no screen can edit them. Rewrite that
bullet to say conditions run end-to-end in the engine, and that the disabled
editor was removed on 2026-12-10 (see ADR-0006), so the record matches reality.

### 3. Update `docs/architecture.md`

- Component table, **Streamlit UI** row: add `ui/transformation_forms.py` to
  the module list and extend the responsibility text: "ACTION_FORMS is the
  single table behind the add / edit / bulk / describe transformation forms;
  adding a UI action is one row."
- **Key design decisions**: add a bullet — **One table for the transformation
  forms.** The add/edit/bulk/describe paths render from `ACTION_FORMS`
  ([ADR 0006](adr/0006-action-forms-table.md)); the pure factories live beside
  the model in `core/transformations.py`, and the disabled Condition editor was
  removed rather than kept on standby.
- Regenerate `docs/images/architecture.png` with the documented mermaid-cli
  command and commit the `.md` + `.png` together.

### 4. Update `README.md`

- **Architecture & Design**: add a bullet — `ACTION_FORMS`: one table defining
  every transformation action the app can build — its label, parameter widgets,
  and build/seed/describe logic; adding an action is one row
  ([ADR 0006](docs/adr/0006-action-forms-table.md)).
- **Project Layout**: add `transformation_forms.py  # ACTION_FORMS — one table behind the add/edit/bulk/describe forms`
  under `ui/`, and update the `transforms.py` comment to
  `# Per-column transformation list operations` (the factories moved to core).

### 5. Update `CONTEXT.md`

Add one term to the Language section (near ColumnContextInput):

> **ActionForms**:
> The single table that defines every Transformation action the app can build —
> its label, its parameter widgets, and how widget values map into the
> DataDictionary. The add, edit, bulk, and describe screens all read from it;
> adding an action means adding one row. Conditions are editable nowhere: they
> exist in the model, the engine, and saved dictionary files only.
> _Avoid_: per-form if-chains, widget-key alias maps, duplicated action lists.

### 6. Refresh the knowledge graph

Run `graphify update .` after the code changes (per `AGENTS.md`) so
`graphify-out/` reflects the new module, the moved factories, and the deleted
editor.

## Behavior changes to expect (small, intended)

1. **None of the widgets change.** Widget keys, labels, help texts, defaults,
   warnings, previews, captions, and save-button gating are ported faithfully;
   the AppTest suites pin them.
2. **The condition editor disappears** — it was already unreachable, so nothing
   user-visible changes. Dictionaries that already contain conditions keep
   loading, executing, and round-tripping exactly as before.
3. `V1_TRANSFORMATION_TYPES` and `TRANSFORMATION_DESCRIPTIONS` stop being
   importable from `core` / `streamlit_app` (public re-export lists updated;
   the tests iterate the table instead).
4. Dead `clip_transformation` is deleted (no callers; would have raised).

## Verification checklist

1. `python -m pytest tests/ -x -q` — full suite green; the AppTest flows for
   add/edit/bulk/describe pass with unchanged widget keys.
2. `python -m mypy src/datacleaner/ui/transformation_forms.py src/datacleaner/ui/panels.py src/datacleaner/ui/transforms_ui.py src/datacleaner/ui/transforms.py src/datacleaner/core/transformations.py --ignore-missing-imports`
   — no NEW errors (pre-existing ones elsewhere are acceptable per AGENTS.md).
3. `python -m mypy src/ --ignore-missing-imports` (changes are widespread).
4. `ruff check src tests` (line length 100).
5. `graphify update .` — refresh the knowledge graph.
6. Manual smoke, `streamlit run src/datacleaner/ui/streamlit_app.py`: for each
   of the 12 actions — add it on a column, edit it back (form seeds the saved
   values), bulk-apply it (form resets after apply), and check the row
   description. Verify specifically: validate_regex live match preview;
   validate_values prefill + case-variant captions + preview; convert_type
   preselect + null-impact warning; set_range observed-bound placeholders +
   disabled save until a bound is entered; drop_column/drop_null bulk captions;
   the two-step delete confirmation; and that a saved dictionary containing a
   conditioned transformation still loads and runs.

## Out of scope

- The other review candidates (1–4 done; 6 — one apply policy for the
  DataDictionary — is a separate card).
- The legacy actions `lowercase`/`uppercase`/`extract_regex` stay model-only:
  loadable from saved files, executable by the engine, absent from the
  dropdown.
- Engine-side condition semantics for `drop_column`/`drop_null` (ADR-0002's
  open question) — moot for the UI while no editor exists.
- A redesigned Conditions UI (explicitly deferred, recorded in ADR-0006 §6).
- The widget-key prefix strategy (`add_p_`/`edit_p_`/`bulk_p_`) and the rest of
  the reset-prefix list beyond the condition keys.

## Decisions I made — flag anything you disagree with

1. **New module `ui/transformation_forms.py`** rather than growing
   `transforms_ui.py` (898 lines) or `panels.py` (925). The table + machinery
   is one deep module both files import from. Alternative: absorb into
   `transforms_ui.py`.
2. **Widget keys keep their current names.** The alias (`vr_pattern` ↔
   `pattern`) is declared once per parameter and tested once. Renaming keys to
   match params would be tidier but bleeds typed values between the two regex
   actions (shared `pattern` key after rename) and churns several AppTests for
   no user-visible gain.
3. **`V1_TRANSFORMATION_TYPES` and `TRANSFORMATION_DESCRIPTIONS` die**;
   `TRANSFORMATION_TYPES` stays as the model's superset with a comment naming
   the three legacy actions.
4. **set_range keeps a bespoke `render` hook** (one function shared by
   add/edit/bulk) instead of forcing a constraint system (bound-disabled policy
   selects, observed-bound placeholders) into the table schema. Its
   build/seed/describe are still plain table rows.
5. **The forms machinery takes no `conditions` argument** (Step 4). The core
   factories keep accepting `conditions` — the model, engine, and files
   support them — but nothing in the UI can supply them anymore. If a redesigned
   editor lands, it re-introduces the argument at the call site, deliberately.
6. **Round-trip test is the alias guard**: for every action,
   build(seed(params)) reproduces the same Transformation. That single test is
   what makes the once-declared alias safe.
7. **Plan location**: committed to `docs/plans/transformation-forms.md`
   (Step 0), matching the repo's two existing plan files.
