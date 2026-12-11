# One apply policy for uploaded dictionaries

Date: 2026-12-11 · Status: accepted · Supersedes: nothing · Relates to: ADR-0005

## Context

"Apply an uploaded data dictionary" — the move that seeds a run's rules from a
previously saved dictionary file — existed three times with three different
merge semantics:

1. `DataDictionary.merge` (`core/data_dictionary.py`) preserved the columns
   already on screen and refreshed only their statistics. No production code
   called it; only tests did.
2. A module-level `apply_dictionary_load` (`ui/dictionary_io.py`) kept only
   matching columns and used the upload wholesale. Also dead in production:
   the *session's* method of the same name — the real transition — never
   called it.
3. `apply_uploaded_dictionary_fields` (`ui/dictionary_io.py`) was the one the
   app actually used: matching columns are overwritten field-by-field (even
   blanks), statistics are kept from the current data when the upload carries
   none, non-matching columns are reported back.

Around them sat leftovers: `requires_conflict_prompt`, an always-`False`
remnant of the removed DictionaryMergeConflict feature (whose entry still
lived in `CONTEXT.md`'s glossary), and the saved-file exclude tuple
`("unit", "metadata")` typed by hand in two places in `ui/artifacts.py` and
copied into tests. Each column's raw type (`source_data_type`, the dtype
detected from the currently loaded data file) was treated inconsistently:
kept for matching columns, blank for columns newly added by the upload, and
taken stale from the upload itself on an unreachable "no dictionary open"
path.

An architecture review (2026-12-08, candidate 6, "One apply policy for the
DataDictionary") made the case for one deep method on the model; the raw-type
question was decided with the product owner (2026-12-11): facts are refreshed,
not trusted from the upload.

## Decision

1. **`DataDictionary.apply_upload(uploaded, *, source_columns, policy)` is the
   one way an uploaded dictionary is applied**, in `core/data_dictionary.py`
   beside the model. The policy is an explicit `Literal["replace_matching"]`
   — one named behavior today, spelled out in the docstring: keep only
   `source_columns`; overwrite every user-editable field of a matching column
   even when blank; refresh statistics only when the upload carries any; add
   new columns; report ignored columns (sorted); mark the dictionary
   configured. A second behavior later is a new policy value plus test rows,
   not a fourth function.
2. **The raw type is never taken from the upload.** `source_data_type` is a
   fact about the data file currently loaded, not part of the reusable rules.
   The dictionary-load transition re-detects it from the live data: the
   re-profile it already runs for type-mismatch detection
   (`_reconcile_with_live_types`) now also stamps each profile's raw type,
   before coercion population — so columns newly added by an upload become
   coercion candidates too.
3. **The saved-file shape lives once, beside `to_json`**:
   `DataDictionary.to_saved_json(metadata=None)` over the module constant
   `SAVED_DICTIONARY_EXCLUDE = ("unit", "metadata")`. The artifact helpers and
   tests call it instead of repeating the tuple; `to_json` stays the generic
   serializer.
4. **The dead paths and their leftovers are deleted**: `merge`, the
   module-level `apply_dictionary_load`,
   `apply_uploaded_dictionary_fields`, `requires_conflict_prompt`, and with
   them the whole `ui/dictionary_io.py` and the `streamlit_app.py`
   re-exports. `artifacts.data_dictionary_json` is absorbed by
   `to_saved_json`. The session transition keeps its public name
   (`apply_dictionary_load`), which also retires the confusing name-twin.
5. **The model method owns only profile merging.** Global settings from the
   upload, baselines, widget resets, and provenance stay with the session
   transition (ADR 0005).

## Consequences

- One policy, one test matrix (`tests/test_data_dictionary.py::TestApplyUpload`);
  the UI-level AppTest flows in `tests/test_data_dictionary_upload.py` exercise
  the transition around it and passed unchanged.
- The exclude list can no longer leak: the saved shape is written once and
  round-tripped byte-identically (saved files from before the change load and
  compare identically).
- `ui/dictionary_io.py` is gone — the deletion test passes: the know-how of
  applying uploads lives in the model, and net code shrank (~180 lines) while
  adding the test matrix.
- Columns newly added by an upload get correct raw types (previously blank)
  and therefore auto type-conversion suggestions where they qualify.
- `dictionary_status` for a dictionary saved from a *different* data file may
  now read `modified` where stale raw types would have made it `identical` —
  honest, since the saved file really does differ; the reachable same-file
  round trip stays `identical`.
- `CONTEXT.md` drops the DictionaryMergeConflict entry; the glossary's
  DataDictionary entry states the upload and raw-type rules in plain words.
