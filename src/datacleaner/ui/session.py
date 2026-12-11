"""One owner for the app's between-screens memory (session state).

DefinitionsSession owns every domain key (the loaded file, the DataDictionary,
rules in progress, global settings, results and their provenance) and the three
transitions that reshape them: a new file upload, a dictionary load, and
results generation. UI modules read and write state through it; nobody else
touches ``st.session_state`` for domain keys directly.

Results freshness (results_exist / results_are_stale / the definitions
signature) is absorbed here: freshness.py proved the shape — a small owner
that takes the dictionary as a parameter and is testable without a Streamlit
runtime (see docs/adr/0005-definitions-session-ownership.md).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import MutableMapping
from dataclasses import dataclass, field
from typing import Any, cast

import pandas as pd
import streamlit as st

from datacleaner.core.column_profiling import ColumnProfilingStep
from datacleaner.core.data_dictionary import DataDictionary
from datacleaner.core.suggestions import populate_coercion_transformations
from datacleaner.ui.artifacts import PAGINATION_KEY_PREFIXES, RunMetadata
from datacleaner.ui.runner import PipelineSettings

# --- Global settings: one flag key ↔ one checkbox widget key -----------------
# The flag key feeds the pipeline; the widget key is what the checkbox stores
# its value in. The flag key alone would be re-overwritten by the widget's own
# state on the next render, so every programmatic change writes BOTH keys —
# here, in one place, never by hand at the call sites.
GLOBAL_SETTINGS: dict[str, str] = {
    "deduplicate": "deduplicate_checkbox",
    "standardize_columns": "standardize_columns_checkbox",
    "auto_type_coercion": "auto_type_coercion_checkbox",
}


def _default_state() -> dict[str, Any]:
    """The domain keys the app initializes, with their defaults."""
    return {
        "df": None,
        "dictionary": None,
        "cleaned": None,
        "report": None,
        "audit_trail": None,
        "deduplicate": False,
        "standardize_columns": False,
        "auto_type_coercion": False,
        "artifact_timestamp": None,
        "processed_dict_name": None,
        "input_dictionary": None,
        "run_metadata": None,
        "pending_extra_columns_warning": None,
        "dict_uploader_key": 0,
        "loaded_data_file_name": None,
        "type_mismatches": {},
        "results_signature": None,
        "description_baseline": None,
    }


def definitions_signature(
    dictionary: DataDictionary | None,
    *,
    state: MutableMapping[str, Any] | None = None,
) -> str | None:
    """Return a canonical hash of the Data Definitions state, or None.

    Covers everything the Data Definitions widgets feed into the pipeline:
    column profiles (standardized names, descriptions, constraints,
    transformations) plus the global setting flags. ``dictionary.config`` is
    excluded: it is derived state synced from the session flags when saving
    artifacts, so including it would flag fresh results as stale.
    """
    if dictionary is None:
        return None
    flags = st.session_state if state is None else state
    try:
        payload: dict[str, Any] = json.loads(dictionary.to_json())
        payload.pop("config", None)
        payload["settings"] = {
            key: bool(flags.get(key, False)) for key in GLOBAL_SETTINGS
        }
        canonical = json.dumps(payload, sort_keys=True)
    except Exception:  # noqa: BLE001 - non-serializable definitions must never crash rendering
        return None
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class DictionaryLoadResult:
    """What one dictionary load changed, for the app to render."""

    extra_columns: list[str] = field(default_factory=list)
    type_mismatches: dict[str, tuple[str, str]] = field(default_factory=dict)
    coercion_applied: bool = False


class DefinitionsSession:
    """A live view over the session mapping (``st.session_state`` by default).

    The class holds a reference to the mapping, never a copy: writes are
    visible to Streamlit's widgets immediately. Tests construct one over a
    plain dict, so the transitions run without a Streamlit runtime.
    """

    def __init__(self, state: MutableMapping[str, Any] | None = None) -> None:
        self._state: MutableMapping[str, Any] = (
            cast(MutableMapping[str, Any], st.session_state) if state is None else state
        )

    # -- lifecycle -------------------------------------------------------------

    def ensure_defaults(self) -> None:
        """Initialize every domain key that is missing (idempotent)."""
        for key, default in _default_state().items():
            if key not in self._state:
                self._state[key] = default

    def new_upload(self, name: str, df: pd.DataFrame) -> None:
        """Record a newly loaded source file and reset everything derived from it.

        The one place that knows the full reset: results and their provenance,
        dictionary-derived state, the global settings (flag keys AND widget
        keys), the per-column widget keys, and the preview pagination.
        """
        self._state["df"] = df
        self._state["loaded_data_file_name"] = name
        # Results and their provenance (including the keys a hand-written list
        # once forgot: preview stats, pipeline warnings, generation notice).
        for key in (
            "cleaned",
            "report",
            "audit_trail",
            "artifact_timestamp",
            "run_metadata",
            "results_signature",
        ):
            self._state[key] = None
        for key in ("pipeline_warnings", "preview_summary", "generation_notice"):
            self._state.pop(key, None)
        # Dictionary-derived state.
        self._state["dictionary"] = None
        self._state["processed_dict_name"] = None
        self._state["input_dictionary"] = None
        self._state["pending_extra_columns_warning"] = None
        self._state["type_mismatches"] = {}
        self._state["description_baseline"] = None
        # Global settings back to their defaults — the checkbox widget keys
        # must be cleared too, or the widgets re-overwrite the flags on the
        # next render (see GLOBAL_SETTINGS).
        for setting in GLOBAL_SETTINGS:
            self.set_global_setting(setting, False)
        # Per-column accordion widgets and preview pagination.
        self._reset_column_context_widgets()
        self._reset_pagination_state()

    def mark_upload_failed(self) -> None:
        """Record that reading the uploaded file failed; nothing is in play."""
        self._state["df"] = None
        self._state["loaded_data_file_name"] = None

    def set_dictionary(self, dictionary: DataDictionary) -> bool:
        """Store a freshly profiled dictionary as the current one.

        Captures its descriptions as the edit-audit baseline and populates
        auto-coercion transformations when the setting is enabled. Returns
        True when coercion transformations were added.
        """
        self._state["dictionary"] = dictionary
        self._capture_description_baseline()
        if self._state.get("auto_type_coercion", False):
            populate_coercion_transformations(dictionary)
            return True
        return False

    def apply_dictionary_load(
        self,
        uploaded: DataDictionary,
        source_columns: list[str],
        processed_name: str,
    ) -> DictionaryLoadResult:
        """Apply an uploaded dictionary file — the dictionary-load transition.

        The model merges the uploaded profiles under its one apply policy
        (`DataDictionary.apply_upload`, ADR 0007); this transition owns the
        bookkeeping around it: re-detects each column's raw type from the
        live data (the raw type describes the loaded file, never the upload),
        captures the uploaded descriptions as the baseline (uploads are the
        starting state, not edits), clears the per-column widgets so they
        re-seed, applies the uploaded global settings, and detects type
        mismatches against the live data. The app renders the result
        (success/toast/rerun).
        """
        dictionary = (
            self.dictionary if self.dictionary is not None else DataDictionary()
        )
        extra_columns = dictionary.apply_upload(uploaded, source_columns=source_columns)
        self._state["dictionary"] = dictionary
        self._capture_description_baseline()
        self._reset_column_context_widgets()
        self._state["processed_dict_name"] = processed_name
        # Keep the parsed dictionary: downloaded files compare against it to
        # stamp dictionary_status.
        self._state["input_dictionary"] = uploaded
        if extra_columns:
            self._state["pending_extra_columns_warning"] = extra_columns
        self._state["type_mismatches"] = self._reconcile_with_live_types(dictionary)
        # Apply global settings from the uploaded dictionary.
        self.set_global_setting("deduplicate", uploaded.config.remove_duplicates)
        self.set_global_setting(
            "standardize_columns", uploaded.config.standardize_column_names
        )
        self.set_global_setting(
            "auto_type_coercion", uploaded.config.auto_type_coercion
        )
        coercion_applied = False
        if self._state.get("auto_type_coercion", False):
            populate_coercion_transformations(dictionary)
            coercion_applied = True
        return DictionaryLoadResult(
            extra_columns=extra_columns,
            type_mismatches=self.type_mismatches,
            coercion_applied=coercion_applied,
        )

    def store_results(
        self,
        *,
        cleaned: pd.DataFrame,
        report: Any,
        audit_trail: Any,
        warnings: list[dict[str, Any]],
        timestamp: str,
        metadata: RunMetadata,
    ) -> None:
        """Store a completed run's outputs and snapshot the definitions signature.

        The signature is stored AFTER the run: the pipeline may add
        transformations itself (e.g. convert_type for statistic fill_null),
        which must not read as a later definitions change.
        """
        self._state["cleaned"] = cleaned
        self._state["report"] = report
        self._state["audit_trail"] = audit_trail
        self._state["pipeline_warnings"] = warnings
        self._state["artifact_timestamp"] = timestamp
        self._state["run_metadata"] = metadata
        self._state["results_signature"] = definitions_signature(
            self.dictionary, state=self._state
        )
        self._state["generation_notice"] = True

    # -- reads -------------------------------------------------------------------

    @property
    def df(self) -> pd.DataFrame | None:
        return self._state.get("df")

    @property
    def dictionary(self) -> DataDictionary | None:
        return self._state.get("dictionary")

    @property
    def loaded_file_name(self) -> str | None:
        """Name of the currently loaded source file (session key
        ``loaded_data_file_name``)."""
        return self._state.get("loaded_data_file_name")

    @property
    def dict_uploader_key(self) -> int:
        return int(self._state.get("dict_uploader_key", 0))

    @dict_uploader_key.setter
    def dict_uploader_key(self, value: int) -> None:
        self._state["dict_uploader_key"] = value

    @property
    def processed_dict_name(self) -> str | None:
        return self._state.get("processed_dict_name")

    @property
    def input_dictionary(self) -> DataDictionary | None:
        return self._state.get("input_dictionary")

    @property
    def pending_extra_columns_warning(self) -> list[str] | None:
        return self._state.get("pending_extra_columns_warning")

    @property
    def type_mismatches(self) -> dict[str, tuple[str, str]]:
        """Per-column (dictionary type, detected type) pairs from the last load."""
        return self._state.get("type_mismatches") or {}

    @property
    def preview_stats(self) -> Any:
        """The preview's RunStats (session key ``preview_summary``), or None."""
        return self._state.get("preview_summary")

    @preview_stats.setter
    def preview_stats(self, stats: Any) -> None:
        self._state["preview_summary"] = stats

    @property
    def cleaned(self) -> pd.DataFrame | None:
        return self._state.get("cleaned")

    @property
    def report(self) -> Any:
        return self._state.get("report")

    @property
    def audit_trail(self) -> Any:
        return self._state.get("audit_trail")

    @property
    def pipeline_warnings(self) -> list[dict[str, Any]]:
        return self._state.get("pipeline_warnings") or []

    @property
    def artifact_timestamp(self) -> str | None:
        return self._state.get("artifact_timestamp")

    @property
    def run_metadata(self) -> RunMetadata | None:
        return self._state.get("run_metadata")

    def results_exist(self) -> bool:
        """Return True when a previous results-generation run is in session state."""
        return (
            self._state.get("cleaned") is not None
            and self._state.get("report") is not None
            and self._state.get("audit_trail") is not None
        )

    def results_are_stale(self) -> bool:
        """Return True when results exist but definitions changed since generation.

        Always False when there are no results yet (the button is enabled for
        the other reason: nothing has been generated).
        """
        if not self.results_exist():
            return False
        stored: str | None = self._state.get("results_signature")
        current = definitions_signature(self.dictionary, state=self._state)
        if stored is None or current is None:
            # Unknown snapshot (or unserializable definitions): fail safe as stale.
            return True
        return stored != current

    def clear_generation_notice(self) -> bool:
        """Pop the one-shot generation toast flag; True when it was set."""
        return bool(self._state.pop("generation_notice", False))

    def dismiss_extra_columns_warning(self) -> None:
        self._state["pending_extra_columns_warning"] = None

    # -- global settings -----------------------------------------------------------

    @property
    def deduplicate(self) -> bool:
        return bool(self._state.get("deduplicate", False))

    @property
    def standardize_columns(self) -> bool:
        return bool(self._state.get("standardize_columns", False))

    @property
    def auto_type_coercion(self) -> bool:
        return bool(self._state.get("auto_type_coercion", False))

    def set_global_setting(self, name: str, value: bool) -> None:
        """Write one global setting to its flag key AND its checkbox widget key."""
        self._state[name] = value
        self._state[GLOBAL_SETTINGS[name]] = value

    def sync_global_settings(self) -> None:
        """Copy every checkbox widget value into its flag key.

        The body of the checkboxes' ``on_change`` callback: the widget key
        already holds the new value; the flag follows.
        """
        for name, widget_key in GLOBAL_SETTINGS.items():
            if widget_key in self._state:
                self._state[name] = self._state[widget_key]

    def pipeline_settings(self) -> PipelineSettings:
        """The session values that shape which pipeline steps run."""
        return PipelineSettings(
            standardize_columns=self.standardize_columns,
            deduplicate=self.deduplicate,
            description_baseline=self._state.get("description_baseline"),
        )

    # -- internal helpers -----------------------------------------------------------

    def _capture_description_baseline(self) -> None:
        """Snapshot the current descriptions as the baseline for edit auditing.

        Descriptions present when the dictionary is auto-profiled or loaded
        from a file are the starting state; only edits made afterwards are
        flagged as "edit_descriptions" transformations (see ``EditDescriptions``).
        """
        dictionary = self.dictionary
        if dictionary is None:
            self._state["description_baseline"] = None
            return
        self._state["description_baseline"] = {
            name: profile.description for name, profile in dictionary.profiles.items()
        }

    def _reconcile_with_live_types(
        self, dictionary: DataDictionary
    ) -> dict[str, tuple[str, str]]:
        """Refresh raw types from the live data and report type mismatches.

        One live re-profile serves both purposes: each profile whose column
        the live data has gets its ``source_data_type`` re-stamped from that
        data — the raw type always describes the currently loaded file, never
        an uploaded dictionary (ADR 0007) — and profiles whose set type
        differs from the live detected type are reported for the load toast.
        Runs before coercion population so freshly added columns are
        coercion candidates too.
        """
        type_mismatches: dict[str, tuple[str, str]] = {}
        df = self.df
        if df is None:
            return type_mismatches
        try:
            live_profiler = ColumnProfilingStep()
            live_dict = live_profiler.profile(df)
            for col_name, prof in dictionary.profiles.items():
                detected = live_dict.profiles.get(col_name)
                if detected is None:
                    continue
                prof.source_data_type = detected.source_data_type
                detected_type = detected.metadata.data_type
                if prof.data_type and detected_type and prof.data_type != detected_type:
                    type_mismatches[col_name] = (prof.data_type, detected_type)
        except Exception:  # noqa: BLE001, S110 - live-type reconciliation is best-effort
            pass
        return type_mismatches

    def _reset_column_context_widgets(self) -> None:
        """Clear the per-column accordion widget keys (owned by transforms_ui)."""
        # Imported here: transforms_ui imports this module for `current()`, so a
        # module-level import in both directions would be a cycle.
        from datacleaner.ui.transforms_ui import reset_column_context_widgets

        reset_column_context_widgets(self._state)

    def _reset_pagination_state(self) -> None:
        """Delete the preview pagination widget keys for both previews."""
        for prefix in PAGINATION_KEY_PREFIXES:
            for key in list(self._state.keys()):
                # Only process string keys to avoid AttributeError on non-string keys
                if isinstance(key, str) and key.startswith(f"{prefix}_"):
                    del self._state[key]


def current() -> DefinitionsSession:
    """A session bound to ``st.session_state`` — for callbacks and render helpers.

    The instance is a cheap stateless view; constructing one per access is fine.
    """
    return DefinitionsSession()
