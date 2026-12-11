# One apply policy for the DataDictionary (review candidate 6)

Date: 2026-12-11 · Source: `architecture-review-20261208-165259.html`, candidate 6
("One apply policy for the DataDictionary") · Status: accepted (landed as docs/adr/0007)

Plain-language card: the app has **three different code paths** for "apply an
uploaded data dictionary", each behaving slightly differently, and only one of
them is actually used. Two are dead leftovers, one is a leftover yes/no check
from a removed feature, and one fact (the list of fields left out of saved
files) is typed out by hand in two places. This card replaces all of that with
**one method on the DataDictionary itself**, deletes the dead code, and puts
each piece of knowledge in exactly one place.

---

## The problem, in plain words

Users can upload a previously saved data dictionary (a JSON file of column
descriptions and cleaning rules) instead of retyping it. "Apply the uploaded
file" is written three times:

| # | Where | What it does | Who uses it |
|---|---|---|---|
| 1 | `DataDictionary.merge` (`core/data_dictionary.py` L325–376) | Keeps what's already on screen; refreshes the measured statistics from the upload | **Nobody in the app** — only old tests |
| 2 | `apply_dictionary_load` (`ui/dictionary_io.py` L16–38) | Keeps only matching columns and uses the upload as-is | **Nobody in the app** — only tests (the *session* has a method with the same name that does the real work; it does not call this) |
| 3 | `apply_uploaded_dictionary_fields` (`ui/dictionary_io.py` L41–110) | Copies the upload onto matching columns — always overwrites (even blanks) — keeps existing stats when the upload has none, reports non-matching columns | **The app** (via `DefinitionsSession.apply_dictionary_load`) |

Note: the review HTML points at `ui/artifacts.py L59–96` for #3; that snapshot
has since moved — all three helpers now live in `ui/dictionary_io.py`. The
review's findings are unchanged.

Three leftovers come with them:

- `requires_conflict_prompt` (`ui/dictionary_io.py` L11–13) always answers
  "no". It is the last remnant of the removed *DictionaryMergeConflict*
  warning feature. The glossary (`CONTEXT.md`) still describes that removed
  feature.
- The list of fields left out when **saving** a dictionary file —
  `("unit", "metadata")` — is typed by hand twice in `ui/artifacts.py`
  (L68, L242) and copied as a constant in `tests/test_dictionary_persistence.py`.
- If the upload logic moves into the DataDictionary model, the whole file
  `ui/dictionary_io.py` can be deleted.

One extra inconsistency (discussed and decided with the user): each column's
**raw type** (the data type auto-detected from the currently loaded data file,
shown as "Raw Type" and used for auto type-conversion suggestions) is treated
differently depending on the path — see "Raw type rule" below.

---

## The fix in one sentence

Add `DataDictionary.apply_upload(uploaded, *, source_columns, policy=...)` as
the single way an uploaded dictionary is applied, with one explicit policy
today; delete `merge`, `requires_conflict_prompt`, and the whole of
`ui/dictionary_io.py`; keep the saved-file shape next to `to_json` on the
model.

## The new design

### 1. `DataDictionary.apply_upload` — the one method (`core/data_dictionary.py`)

```python
def apply_upload(
    self,
    uploaded: "DataDictionary",
    *,
    source_columns: Iterable[str],
    policy: UploadPolicy = "replace_matching",
) -> list[str]:
```

- `UploadPolicy` is a `Literal["replace_matching"]` type alias in
  `core/data_dictionary.py` — one named option today, matching the review's
  sketch of an explicit policy setting. A second behavior later means a new
  value plus test rows, not a fourth function.
- **What the `replace_matching` policy does, in plain words** (this becomes
  the docstring):
  - Keep only the columns that exist in `source_columns` (the columns of the
    data file currently loaded). The rest are *reported back*, not applied.
  - For each matching column: overwrite every user-editable field —
    standardized name, description, unit, data type, and the transformation
    list — **even when the uploaded values are blank**. The upload wins.
  - Refresh the measured statistics (`metadata`) only when the upload
    actually carries any; when the upload has none (saved files don't), keep
    the statistics measured from the current data file.
  - **Never take the raw type (`source_data_type`) from the upload** — it is
    a fact about the data file currently loaded, not part of the reusable
    rules (see "Raw type rule").
  - Columns the dictionary didn't know yet are added with the uploaded
    settings (raw type blank — the session fills it in, see below).
  - Mark the dictionary `configured = True` so cleaning steps run.
- Returns the sorted list of ignored ("extra") column names.
- It does **not** touch global settings (`config`) — the session owns that
  (ADR 0005) — and it never sees the DataFrame.

### 2. Raw type rule (user decision: "facts refreshed")

One sentence: **the raw type always comes from the data file you have loaded
right now, never from the uploaded dictionary.**

- `apply_upload` never copies `source_data_type` from the upload (matching
  columns keep their own; new columns start blank).
- After applying the upload, the session transition refreshes raw types from
  the live data file. The transition *already* re-profiles the file at that
  moment to detect type mismatches (`_detect_type_mismatches` builds a live
  profile); extend that pass to also stamp
  `profile.source_data_type = live_profile.source_data_type` for every column
  the live profile saw. One re-profile serves both purposes; rename the
  method to match what it now does (e.g. `_reconcile_with_live_types`), still
  best-effort inside the existing try/except.
- Order matters: the refresh runs **before**
  `populate_coercion_transformations`, so newly added columns now get auto
  type-conversion suggestions too (they couldn't before — their raw type was
  blank). This is the intended improvement of option B.

### 3. `ColumnMetadata.is_empty` — the emptiness check lives once

`ui/dictionary_io.py` hand-rolls an 11-field "is the uploaded metadata empty?"
check. Replace it with an `is_empty` property on `ColumnMetadata`
(`core/data_dictionary.py`) next to the fields it inspects. `apply_upload`
uses it; nothing else re-implements it.

### 4. `DataDictionary.to_saved_json` — the saved-file shape lives once

The saved-file shape (drop `unit` and per-column `metadata`; optional
provenance section first) moves next to `to_json` on the model:

```python
def to_saved_json(self, metadata: Mapping[str, Any] | None = None) -> str:
```

- Delegates to `to_json(exclude=SAVED_DICTIONARY_EXCLUDE, metadata=metadata)`
  with one module-level `SAVED_DICTIONARY_EXCLUDE = ("unit", "metadata")`
  constant. `to_json` stays the generic serializer (it keeps its `exclude`
  parameter — `to_saved_json` is built on it).
- `artifacts.data_dictionary_json` is deleted; its call sites
  (`create_artifact_zip`, tests) call `dictionary.to_saved_json(...)` directly.
  The saved-form comparison in `artifacts._saved_form_payload` uses it too.
- The copy in `tests/test_dictionary_persistence.py` (`SAVED_EXCLUDE`) is
  replaced by calls to `to_saved_json()`, and the other tests that repeat the
  tuple migrate to the new name so the shape is written once.

### 5. Deletions (the point of the card)

- `DataDictionary.merge` and its three tests in `tests/test_data_dictionary.py`.
- All of `ui/dictionary_io.py`: `apply_dictionary_load` (module-level),
  `apply_uploaded_dictionary_fields`, `requires_conflict_prompt`.
- The `streamlit_app.py` re-exports of those three names (import block +
  `__all__` entries).
- `artifacts.data_dictionary_json` (replaced by `to_saved_json`).

---

## Steps

### Step 0 — Give the plan its repo home
Copy this file to `docs/plans/dictionary-apply-policy.md` (the repo's plan
convention, alongside `definitions-session.md` and `run-stats.md`) and commit
it. Work from the copy; this working file is the drafting copy.

### Step 1 — Baseline
Run `python -m pytest tests/ -x -q` and confirm green before touching
anything. Record the count.

### Step 2 — Pin today's behavior with tests (characterization first)
Before moving code, add the missing tests that state what must stay true.
Target: `tests/test_data_dictionary_upload.py` (temporarily against the old
helpers; they move to the model in Step 3). Pins needed today that no test
covers yet:

- matching column keeps its own `source_data_type` (the upload never wins);
- uploaded **empty** metadata leaves the target's `metadata` untouched;
- `data_type` and `unit` are overwritten even when the upload is blank;
- extra columns are returned in sorted order.

Run the suite again — green.

### Step 3 — The model gains `apply_upload` (+ `is_empty`)
In `core/data_dictionary.py`: add the `UploadPolicy` literal, the `is_empty`
property on `ColumnMetadata`, and `DataDictionary.apply_upload` — the body is
today's `apply_uploaded_dictionary_fields` logic, minus the raw-type copying
(rule: never from the upload) and with `is_empty` replacing the hand-rolled
check. Move the function-level tests from `tests/test_data_dictionary_upload.py`
into `tests/test_data_dictionary.py` (the model's test home) as one test
matrix for the `replace_matching` policy:

- filters to `source_columns`; extra columns returned sorted, not applied;
- matching column: user fields overwritten even when blank;
- matching column: metadata kept when upload's metadata is `is_empty`,
  replaced otherwise;
- matching column: `source_data_type` untouched;
- new column: added with uploaded settings, raw type blank, `configured=True`;
- no profiles lost for columns the upload doesn't mention;
- `is_empty` unit tests (empty → True; each field set → False);
- the policy parameter accepts its (single) value.

### Step 4 — Rewire the session transition
`DefinitionsSession.apply_dictionary_load` (`ui/session.py`) keeps its name
and signature (it is the transition ADR 0005 documents). Inside:

- base = current dictionary, or an empty `DataDictionary()` when none;
- `extra_columns = base.apply_upload(uploaded, source_columns=...)`; store
  `base` as the dictionary;
- extend/rename `_detect_type_mismatches` → `_reconcile_with_live_types`:
  same single live re-profile, now also stamping `source_data_type` from the
  live profile for every column it saw, before coercion population runs;
- everything else (baseline capture, widget resets, global settings from
  `uploaded.config`, `input_dictionary` provenance, extra-columns warning)
  unchanged.

Session tests (`tests/test_definitions_session.py`): add
- after a dictionary load, **every** profile whose column is in the DataFrame
  has `source_data_type == str(df[col].dtype)` — including a column that is
  new to the dictionary;
- with auto-coercion enabled, a newly added column whose raw type differs from
  its uploaded type now gets a `convert_type` transformation (the B improvement);
- the existing session tests pass unchanged.

### Step 5 — Delete the old code
- Delete `ui/dictionary_io.py`.
- Delete `DataDictionary.merge` + its tests.
- Remove the three names from `streamlit_app.py`'s imports and `__all__`.
- `tests/test_data_dictionary_upload.py` keeps only the AppTest UI tests
  (`TestDictionaryUploadUI`, `TestDictionaryProvenanceUI`) — update its
  imports (no more shim re-exports) and docstring. The UI tests should pass
  untouched: the app's behavior on this path doesn't change.

### Step 6 — The saved-file shape lives once
- Add `SAVED_DICTIONARY_EXCLUDE` and `DataDictionary.to_saved_json`.
- Delete `artifacts.data_dictionary_json`; update `create_artifact_zip` and
  the tests that import `data_dictionary_json` (from
  `tests/test_data_dictionary_upload.py`, `test_dictionary_metadata.py`) to
  use `to_saved_json`.
- Update `artifacts._saved_form_payload`, `tests/test_dictionary_persistence.py`
  (`SAVED_EXCLUDE` goes away), and the other tests repeating the tuple
  (`test_data_dictionary.py`, `test_column_profiling.py`, `test_bulk_apply.py`,
  `test_global_settings.py`) to call `to_saved_json()`.
- Confirm the round-trip guarantees hold: saved file shape (key order,
  derived `constraints` section) byte-for-byte the same as before — a saved
  file from before this change must still load and still compare
  `identical`/`modified` exactly as before.

### Step 7 — Documentation updates (plain words)

1. **`CONTEXT.md`**
   - Delete the **DictionaryMergeConflict** entry (L174–175): the feature was
     removed and this card deletes its last leftover. The entry currently
     promises a conflict prompt the app never shows.
   - Extend the **DataDictionary** entry with one plain sentence, e.g.:
     "Loading an uploaded dictionary replaces the settings of the columns it
     matches (even blanks) and lists the columns it doesn't match; each
     column's raw type always comes from the currently loaded data file."
2. **`docs/architecture.md`**
   - Diagram node `DICTUP` ("Data dictionary upload / merge ·
     ui/dictionary_io.py") becomes "Data dictionary upload →
     DataDictionary.apply_upload · core/data_dictionary.py (JSON)".
   - Component-legend **Ingestion** row: drop `ui/dictionary_io.py`; the
     dictionary upload is part of the `DataDictionary` core module's job.
   - The "DataDictionary as source of truth" design-decision bullet needs no
     change — it already says uploaded files converge on the model.
3. **`README.md`**
   - Project tree: remove the `dictionary_io.py  # Dictionary upload/merge
     logic` line.
   - The `DataDictionary` bullet in the architecture section gains a short
     clause: uploaded dictionary files are applied by `apply_upload` on the
     model itself.
4. **New `docs/adr/0007-one-apply-policy-for-uploaded-dictionaries.md`**
   - *Context*: three apply paths with three different merge semantics, one
     used; dead `merge`; vestigial always-False `requires_conflict_prompt`
     from the removed DictionaryMergeConflict feature; saved-file exclude
     tuple copy-pasted; raw type treated inconsistently. (Cite the 2026-12-08
     review, candidate 6.)
   - *Decision*: one `DataDictionary.apply_upload` with an explicit
     `replace_matching` policy; raw type never taken from an upload and
     refreshed from the live file by the session transition (option B);
     saved-file shape centralized as `to_saved_json`; `ui/dictionary_io.py`
     deleted. Relates to ADR 0005 (the session owns the *transition*; the
     model owns the *merge rules*).
   - *Consequences*: adding a behavior later = one new policy value + test
     rows, not a new function; one test matrix for upload semantics; the
     excludes list can no longer leak; newly added columns get raw types and
     auto-coercion suggestions after a load.
5. **`graphify update .`** — refresh the knowledge graph (AGENTS.md rule).

### Step 8 — Full verification
Per the repo verification checklist (AGENTS.md):

1. `python -m pytest tests/ -x -q` — green, with the new matrix in place.
2. `python -m mypy src/datacleaner/core/data_dictionary.py src/datacleaner/ui/session.py src/datacleaner/ui/artifacts.py src/datacleaner/ui/streamlit_app.py src/datacleaner/ui/app.py --ignore-missing-imports` — no new errors.
3. `python -m mypy src/ --ignore-missing-imports` — changes touch several modules.
4. `ruff check src tests` (line length 100).
5. `graphify update .`
6. Manual smoke (`streamlit run src/datacleaner/ui/streamlit_app.py`):
   load a data file → upload a saved dictionary → confirm the success
   message, the extra-columns warning for a dictionary with an unknown
   column, the "Raw Type" row now filled for **all** columns (including ones
   newly added by the upload), red raw/inferred highlights unchanged, then
   download the dictionary and check its shape and provenance/status stamp
   (`new` / `modified` / `identical`) behave exactly as before.

---

## Behavior changes to expect (small, intended)

1. Columns **newly added** by an upload now get a correct raw type right after
   the load (previously blank until the file was re-profiled).
2. Auto type-conversion suggestions can now appear for those newly added
   columns (previously impossible — nothing to compare against).
3. The unreachable "no dictionary open yet" path behaves like the normal
   path: user fields copied under the one policy, raw type not taken from the
   upload (previously it kept the upload's stale raw types). Only reachable
   via direct calls/tests; the UI can never hit it.
4. Nothing else changes for users: same widgets, same warnings, same
   saved-file bytes, same status stamps.

## Out of scope

- The other review candidates (1–5 are done: commits `ff597da`, `f08b17b`,
  `ebbf801`, `41897fc`, `96cef08` / ADRs 0002–0006).
- Redesigning the Conditions editor (candidate 5's ADR-0002 note).
- Renaming session keys or changing what the session stores.
- Compatibility with dictionaries saved by pre-`source_data_type` builds
  (per user: not in production; the existing tolerant fallbacks in
  `dictionary_views.py` stay as they are).

## Decisions I made — flag anything you disagree with

1. **Policy as a one-value `Literal`** (`"replace_matching"`), per your call
   to keep an explicit policy setting. Lighter than an enum class; matches
   the repo's `Literal` usage (e.g. `dictionary_status`).
2. **Raw-type refresh lives in the session transition, not in `apply_upload`**
   — the model never sees the DataFrame, and the transition already
   re-profiles the live file at that moment. One re-profile now serves
   mismatch detection *and* raw-type stamping.
3. **Function-level upload tests move to `tests/test_data_dictionary.py`**
   (the model's test home); `test_data_dictionary_upload.py` keeps only the
   AppTest UI flows. The file keeps its name to avoid churn.
4. **`artifacts.data_dictionary_json` is deleted, not shimmed** — its two call
   sites and tests call `dictionary.to_saved_json(...)` directly. Keeping a
   one-line wrapper would preserve a second name for one line of logic.
5. **The session method keeps the name `apply_dictionary_load`** — it is the
   documented transition (ADR 0005, CONTEXT.md). Only the dead module-level
   function of the same name dies, which also removes the confusing
   name-twin situation.
6. **`to_json` keeps its `exclude` parameter** — `to_saved_json` is built on
   it; it is the generic serialization primitive, not the leak.
