# Plan: One owner for the definitions session state (DefinitionsSession)

- **Source**: architecture review 2026-12-08, candidate 4 — `architecture-review-20261208-165259.html` (repo root)
- **Status**: accepted
- **Date**: 2026-12-09
- **Scope**: code refactor + tests + documentation updates (ADR, architecture diagram, README, CONTEXT.md). Nothing else from the review is included.

---

## The problem, in plain words

DataCleaner remembers things between screen redraws in Streamlit's "session
state": which data file you loaded, the DataDictionary, the three global
settings (deduplicate, standardize columns, auto type coercion), the cleaning
results, and their timestamps. Today this memory has no owner:

1. **About 22 domain keys are read and written from seven modules.**
   `app.py` (166 accesses), `transforms_ui.py` (99), `panels.py` (54),
   `artifacts.py` (14), `freshness.py` (8), `upload.py` (6), `runner.py` (5).
   Nobody owns the upload → profile → configure → results lifecycle.

2. **The "new file" reset is a 30-line ritual** (`app.py` L146–177): a
   hand-maintained list that clears 16+ keys, then clears the same three
   settings twice — once as flag keys, once as widget keys ("two parallel
   lists"). It already forgets keys: `preview_summary`, `pipeline_warnings`,
   and `generation_notice` survive a new upload, so the per-column ✓/(0 rows)
   markers can show the *previous* file's preview after you switch files.

3. **Every global setting exists twice.** `deduplicate` (flag) and
   `deduplicate_checkbox` (widget) are synced by hand in four places: the
   checkbox render, the new-file reset, the dictionary load, and the
   auto-coercion callback.

4. **`runner.py` reaches into memory behind the app's back.** `_cleaning_steps`
   reads `standardize_columns`, `deduplicate`, and `description_baseline`
   straight from session state, so it can't run without a Streamlit runtime.

`freshness.py` already proves the better shape: a small module owning two keys,
taking the dictionary as a parameter, testable without a Streamlit runtime.

## The fix, in plain words

Create **one new UI module, `DefinitionsSession`** (`src/datacleaner/ui/session.py`),
by generalizing `freshness.py`. It owns the domain keys, the widget-key pairing
for the global settings, and the three transitions that reshape everything:
**new upload**, **dictionary load**, **results generated**. UI modules read and
write state through it; nobody else touches `st.session_state` for domain keys.

```
app.py ─────────────┐
panels.py           ├──> DefinitionsSession (ui/session.py)
transforms_ui.py    │      owns: ~22 keys + defaults
upload.py ──────────┘      transitions: new_upload · dictionary load · results
                           settings: one flag key ↔ one widget key, synced once
                           absorbed: freshness.py (results_exist, staleness)
runner.py ── receives settings as parameters (PipelineSettings) — no memory access
```

**Session-state key names do not change.** The owner is new; the keys are the
same, so the AppTest suite and user-visible behavior stay stable.

## The new interface

```python
"""One owner for the app's between-screens memory (session state).

DefinitionsSession owns every domain key (the loaded file, the DataDictionary,
rules in progress, global settings, results and their provenance) and the three
transitions that reshape them. Freshness tracking is absorbed here.
"""

GLOBAL_SETTINGS = {          # the flag key ↔ its checkbox widget key, in ONE place
    "deduplicate": "deduplicate_checkbox",
    "standardize_columns": "standardize_columns_checkbox",
    "auto_type_coercion": "auto_type_coercion_checkbox",
}

_DEFAULTS = { "df": None, "dictionary": None, ... }   # the 18 keys initialized today


class DefinitionsSession:
    """A live view over the session mapping (st.session_state by default).

    Tests construct one over a plain dict — no Streamlit runtime needed.
    """

    def __init__(self, state: MutableMapping[str, Any] | None = None) -> None: ...

    # -- the three transitions ------------------------------------------------
    def ensure_defaults(self) -> None: ...                  # what __init__ does today
    def new_upload(self, name: str, df: pd.DataFrame) -> None: ...   # the 30-line ritual
    def mark_upload_failed(self) -> None: ...               # the except path
    def set_dictionary(self, dictionary) -> bool: ...       # auto-profile moment; returns coercion_applied
    def apply_dictionary_load(self, uploaded, source_columns, processed_name) -> DictionaryLoadResult: ...
    def store_results(self, *, cleaned, report, audit_trail, warnings, timestamp, metadata) -> None: ...

    # -- reads ----------------------------------------------------------------
    dictionary, df, loaded_file_name, type_mismatches, preview_stats, ...   # properties
    def results_exist(self) -> bool: ...                    # from freshness.py
    def results_are_stale(self) -> bool: ...                # from freshness.py
    def clear_generation_notice(self) -> bool: ...          # one-shot toast

    # -- global settings ------------------------------------------------------
    def set_global_setting(self, name: str, value: bool) -> None: ...   # writes flag AND widget key
    def sync_global_settings(self) -> None: ...             # on_change callback body
    def pipeline_settings(self) -> PipelineSettings: ...    # what runner.py receives


def current() -> DefinitionsSession:
    """A session bound to st.session_state — for callbacks and render helpers."""
```

`definitions_signature` stays a module-level function (its unit tests import it
directly), now living in `ui/session.py`.

## Where each piece of knowledge moves

| Today (knowledge lives here) | After (lives here) |
| --- | --- |
| `app.py` `__init__` 18 default blocks | `DefinitionsSession.ensure_defaults` (`_DEFAULTS`) |
| `app.py` L146–177 reset ritual | `DefinitionsSession.new_upload` |
| `app.py` dictionary-load block (L213–272 state writes) | `DefinitionsSession.apply_dictionary_load` (+ `DictionaryLoadResult`) |
| `app.py` L536–546 results writes | `DefinitionsSession.store_results` |
| `freshness.py` (whole module) | absorbed into `ui/session.py` |
| Setting flag↔widget pairs synced by hand ×4 | `GLOBAL_SETTINGS` + `set_global_setting`/`sync_global_settings` |
| `transforms_ui._reset_column_context_widgets` + its ~35 prefixes | stays in `transforms_ui.py` (beside the widgets it names); called by the session's reset |
| `app.py` pagination-prefix loop (L173–177) | session's reset; prefix list (`source_preview`, `cleaned_preview`) exported from `artifacts.py` beside `paginate_dataframe` |
| `runner.py` reading 3 keys from session state | `PipelineSettings` parameter (Decision 3) |
| `upload.py` reading `loaded_data_file_name` raw | reads via the session (its own `selected_sheet` key stays upload-owned) |

## Implementation steps

Do them in order; each step leaves the test suite green.

### Step 0 — Save this plan into the repo
Copy to `docs/plans/definitions-session.md` (precedent: `docs/plans/run-stats.md`).

### Step 1 — Create `ui/session.py` + unit tests
- Port `__init__` defaults, the reset ritual, the load/results transitions, the
  settings pair-sync, and freshness.py's logic. Wire nothing yet.
- New `tests/test_definitions_session.py` over a **plain dict** (no Streamlit
  runtime): defaults are complete; `new_upload` clears everything it owns
  *including* `preview_summary`, `pipeline_warnings`, `generation_notice`,
  `description_baseline` (the keys today's ritual forgets);
  `apply_dictionary_load` returns extra columns/type mismatches, captures the
  description baseline, applies uploaded config to both setting keys;
  `store_results` stores everything and snapshots the signature;
  `set_global_setting` writes both keys; staleness edges.

### Step 2 — Rewire the transitions in `app.py`
Replace the reset ritual, upload-failure path, dictionary-load block,
auto-profile branch, and the Generate-button state writes with session calls.
Rendering (success/error/toast/rerun) stays in `app.py`.

### Step 3 — Centralize the global settings
All three checkboxes render with `key=` + `on_change` only (no `value=` /
return-assignment — Streamlit renders from the widget key; the sync callback
copies widget → flag). The auto-coercion callback keeps its side effects and
calls `sync_global_settings()` first. Verified by AppTest: callbacks *do* fire
under `streamlit.testing.v1` (probe confirmed on 1.61.1), and
`test_reset_global_flags_on_new_file` / `test_global_settings` /
`test_results_freshness` pin this behavior.

### Step 4 — Rewire `app.py`'s remaining reads
Mechanical: raw `st.session_state` access → session accessors. Delete
`freshness.py`; update `tests/test_results_freshness.py` imports.

### Step 5 — Rewire `panels.py`, `transforms_ui.py`, `upload.py`
`st.session_state.get("dictionary")` → `current().dictionary`, etc. Widget-key
reads/writes (add_p_, tf_edit_, bulk_, std_/desc_ seeding) stay local.

### Step 6 — Make `runner.py` parameter-driven *(Decision 3 — strike if unwanted)*
Add frozen `PipelineSettings` (standardize_columns, deduplicate,
description_baseline). `_cleaning_steps(dictionary, settings)`;
`generate_final_results` / `run_and_report` / `run_preview` take it; `app.py`
passes `session.pipeline_settings()`. Update the ~5 test files that call these
directly (`test_initial_state`, `test_impact_stats_standardized`,
`test_edit_descriptions`, `test_duplicate_checkbox`,
`test_summary_stats_bounds`). Fallback if declined: runner reads via
`current()` like panels do.

### Step 7 — Documentation updates (next section)

## Documentation updates (plain language)

The architecture documentation **does** need updating — this change moves a
responsibility between modules and adds a module, which is exactly what these
documents track. Five places:

### 1. New ADR: `docs/adr/0005-definitions-session-ownership.md`

Follow the ADR-0004 house format (title, Date/Status/Relates-to line, Context,
Decision, Consequences). Draft:

> # One owner for the definitions session state (DefinitionsSession)
>
> Date: 2026-12-09 · Status: accepted · Supersedes: nothing · Relates to: nothing
>
> ## Context
> The app remembers things between screen redraws in Streamlit's session state:
> which file is loaded, the DataDictionary, three global settings, the results,
> and their timestamps. About 22 of these keys plus the widget-key naming
> conventions were read and written from seven modules, and nobody owned the
> lifecycle. The "new file" reset was a 30-line hand-written list in `app.py`
> clearing 16+ keys in two parallel lists (setting flags and their checkbox
> widget keys); it already missed keys, so preview markers and warnings leaked
> across file loads. Every global setting existed twice — a flag key and a
> widget key — synced by hand in four places. `freshness.py` proved a better
> shape: a small module owning two keys, taking the dictionary as a parameter,
> testable without a Streamlit runtime. An architecture review (2026-12-08,
> "One owner for the definitions session state") made the case for one owner.
>
> ## Decision
> 1. **One UI module, `DefinitionsSession` (`ui/session.py`), owns the domain
>    keys and the three transitions** — new upload, dictionary load, results
>    generated. UI modules never touch `st.session_state` for domain keys
>    directly.
> 2. **The reset knowledge lives once.** `new_upload` clears exactly what the
>    session owns — and now also the keys the ritual forgot (preview stats,
>    pipeline warnings, generation notice, description baseline).
> 3. **Global settings have one home for the flag↔widget pair.** Checkboxes
>    sync through `on_change` callbacks, not render-time assignment.
> 4. **`freshness.py` is absorbed** (results_exist, results_are_stale, the
>    definitions signature).
> 5. **`runner.py` receives its settings as parameters** (`PipelineSettings`)
>    instead of reading session state.
> 6. **Session-state key names do not change**, so tests and behavior stay
>    stable.
>
> ## Consequences
> - Adding a session key is one entry in the owner; the reset cannot forget it.
> - The four hand-synced setting pairs collapse into one helper.
> - Session logic is tested over a plain dict, without a Streamlit runtime.
> - Stale ✓/(0 rows) markers after switching files are fixed by the complete reset.
> - A future second entry point (e.g. a CLI or batch mode) could reuse the
>   same settings/transition logic without importing Streamlit widgets.

### 2. Update `docs/architecture.md`

- Add a node to the **Streamlit UI** subgraph:
  `SESS["DefinitionsSession — ui/session.py<br/>(one owner for the session keys<br/>new upload · dictionary load · results generated (ADR 0005))"]`
  and add `SESS` to the `classDef ui` line.
- Add edges: `APP --> SESS` and `PANELS --> SESS` (the app and the panels
  read/write memory only through the owner).
- Component legend, Streamlit UI row: add `ui/session.py` (`DefinitionsSession`)
  to the modules; extend the responsibility with "DefinitionsSession is the
  single owner of the app's session keys and lifecycle transitions."
- Key design decisions: add a bullet — **One owner for the definitions session
  state.** UI modules touch session state only through `DefinitionsSession`
  ([ADR 0005](adr/0005-definitions-session-ownership.md)); `freshness.py` is
  folded into it.
- Regenerate `docs/images/architecture.png` with the documented mermaid-cli
  command and commit the `.md` + `.png` together.

### 3. Update `README.md`

- **Architecture & Design**: add a bullet — `DefinitionsSession`: one owner for
  what the app remembers between screen updates (loaded file, dictionary,
  settings, results) and for the three fresh-start transitions
  ([ADR 0005](docs/adr/0005-definitions-session-ownership.md)).
- **Project Layout**: add `session.py  # DefinitionsSession — one owner for the session keys & transitions`
  under `ui/`. (The listing never mentioned `freshness.py`; after this change
  that gap is resolved by listing `session.py` instead.)

### 4. Update `CONTEXT.md`

Add one term to the Language section (under StreamlitUI, near UserUpload):

> **DefinitionsSession**:
> The module that owns what DataCleaner remembers between screen updates: the
> loaded data file, the DataDictionary, cleaning rules in progress, global
> settings, results, and their provenance. It performs the three fresh-start
> moments — new file upload, dictionary load, results generated — so resets are
> written once.
> _Avoid_: scattered session-state access, reset ritual, dual-key echo.

### 5. Refresh the knowledge graph

Run `graphify update .` after the code changes (per `AGENTS.md`) so
`graphify-out/` reflects the new module and the moved call edges.

## Behavior changes to expect (small, intended)

1. **New-file reset becomes complete.** Preview stats, pipeline warnings, and
   the generation notice are cleared too — fixing stale ✓/(0 rows) markers when
   switching files.
2. **`description_baseline` is cleared on new upload** (today it self-heals via
   re-profiling; now it is explicit).
3. **Settings sync via callbacks instead of render-time assignment** — same
   observable behavior.
4. **Nothing else changes for users.** Key names, widgets, downloads, and the
   report are unchanged.

## Verification checklist

1. `python -m pytest tests/ -x -q` — full suite green; the AppTest flows for
   resets, settings, and freshness pass unchanged (same key names).
2. `python -m mypy src/datacleaner/ui/session.py src/datacleaner/ui/app.py src/datacleaner/ui/panels.py src/datacleaner/ui/transforms_ui.py src/datacleaner/ui/runner.py --ignore-missing-imports` — no new errors.
3. `python -m mypy src/ --ignore-missing-imports` (changes are widespread).
4. `ruff check src tests` (line length 100).
5. `graphify update .` — refresh the knowledge graph.
6. Manual smoke: `streamlit run src/datacleaner/ui/streamlit_app.py` — load a
   file, toggle settings, load a dictionary, generate results, then load a
   *new* file and confirm everything reset (settings off, no results, no stale
   ✓ markers, no leftover banners).

## Out of scope

- The other review candidates (1, 2, 3 are done — commits `ff597da`, `41897fc`,
  `ebbf801` / ADR-0003, ADR-0004; 5 and 6 are separate cards).
- Renaming session keys or changing what is stored.
- The Conditions editor redesign (candidate 5's decision).
- Deleting `ui/dictionary_io.py` (candidate 6's decision).

## Decisions I made — flag anything you disagree with

1. **Class, not bare functions.** The review names the module
   "DefinitionsSession" and tags the seam "local-substitutable"; a class over an
   injected mapping (default `st.session_state`) gives both. freshness.py-style
   functions would work too, with slightly clumsier test setup.
2. **`freshness.py` is absorbed, not shimmed.** Two import updates
   (`app.py`, its test); keeping a re-export shim would preserve a second name
   for the same logic.
3. **`runner.py` becomes parameter-driven** (Step 6). It closes the last
   behind-the-owner memory reads, but touches ~5 test files. Strike it and the
   card is still coherent — runner would read via `current()` like panels do.
4. **Upload's `selected_sheet` stays upload-owned.** Only upload touches it; it
   is the Excel picker's own widget value, not definitions state.
5. **Widget-prefix lists stay beside the widgets that create them**
   (`transforms_ui.py`, `artifacts.py`); the session imports them for resets, so
   renaming a widget updates the list where the rename happens.
6. **Plan file location**: committed to `docs/plans/definitions-session.md`
   (Step 0), matching `docs/plans/run-stats.md`.
