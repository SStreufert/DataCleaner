"""Unit tests for DefinitionsSession (ui/session.py) — no Streamlit runtime needed.

The session is exercised over a plain dict holding the same keys the app stores
in st.session_state, so the transitions (new upload, dictionary load, results
generated) and the global-settings pairing can be verified directly.
"""

from __future__ import annotations

import pandas as pd

from datacleaner.core.column_profiling import ColumnProfilingStep
from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary
from datacleaner.ui.session import (
    GLOBAL_SETTINGS,
    DefinitionsSession,
    definitions_signature,
)


def _session() -> DefinitionsSession:
    session = DefinitionsSession({})
    session.ensure_defaults()
    return session


def _sample_dictionary() -> DataDictionary:
    """A minimal two-column dictionary built the hand-authored way."""
    dictionary = DataDictionary()
    dictionary.add_profile(
        ColumnProfile(source_name="Name", standardized_name="name", data_type="string")
    )
    dictionary.add_profile(
        ColumnProfile(source_name="Age", standardized_name="age", data_type="integer")
    )
    return dictionary


def _small_df() -> pd.DataFrame:
    return pd.DataFrame({"Name": ["a", "b"], "Age": [1, 2]})


class TestEnsureDefaults:
    def test_all_domain_keys_initialized(self) -> None:
        state: dict = {}
        DefinitionsSession(state).ensure_defaults()
        for key in (
            "df",
            "dictionary",
            "cleaned",
            "report",
            "audit_trail",
            "deduplicate",
            "standardize_columns",
            "auto_type_coercion",
            "artifact_timestamp",
            "processed_dict_name",
            "input_dictionary",
            "run_metadata",
            "pending_extra_columns_warning",
            "dict_uploader_key",
            "loaded_data_file_name",
            "type_mismatches",
            "results_signature",
            "description_baseline",
        ):
            assert key in state, f"missing default for {key!r}"

    def test_existing_values_are_not_overwritten(self) -> None:
        state: dict = {"deduplicate": True}
        DefinitionsSession(state).ensure_defaults()
        assert state["deduplicate"] is True

    def test_idempotent(self) -> None:
        session = _session()
        session.ensure_defaults()
        assert session.df is None


class TestNewUpload:
    def test_records_file_and_frame(self) -> None:
        session = _session()
        df = _small_df()
        session.new_upload("beta.csv", df)
        assert session.df is df
        assert session.loaded_file_name == "beta.csv"

    def test_clears_results_and_provenance(self) -> None:
        session = _session()
        session._state.update(
            {
                "cleaned": object(),
                "report": object(),
                "audit_trail": object(),
                "artifact_timestamp": "2026-01-01-00-00-00",
                "run_metadata": {"run_timestamp": "x"},
                "results_signature": "abc",
                "pipeline_warnings": [{"column": "A"}],
                "preview_summary": object(),
                "generation_notice": True,
            }
        )
        session.new_upload("beta.csv", _small_df())
        assert session.cleaned is None
        assert session.report is None
        assert session.audit_trail is None
        assert session.artifact_timestamp is None
        assert session.run_metadata is None
        assert session._state["results_signature"] is None
        assert "pipeline_warnings" not in session._state
        assert "preview_summary" not in session._state
        assert "generation_notice" not in session._state

    def test_clears_dictionary_derived_state(self) -> None:
        session = _session()
        session._state.update(
            {
                "dictionary": _sample_dictionary(),
                "processed_dict_name": "dict.json",
                "input_dictionary": _sample_dictionary(),
                "pending_extra_columns_warning": ["Extra"],
                "type_mismatches": {"Age": ("string", "integer")},
                "description_baseline": {"Age": "years"},
            }
        )
        session.new_upload("beta.csv", _small_df())
        assert session.dictionary is None
        assert session.processed_dict_name is None
        assert session.input_dictionary is None
        assert session.pending_extra_columns_warning is None
        assert session.type_mismatches == {}
        assert session._state["description_baseline"] is None

    def test_resets_global_settings_flag_and_widget_keys(self) -> None:
        session = _session()
        session.set_global_setting("deduplicate", True)
        session.set_global_setting("standardize_columns", True)
        session.set_global_setting("auto_type_coercion", True)
        session.new_upload("beta.csv", _small_df())
        for name, widget_key in GLOBAL_SETTINGS.items():
            assert session._state[name] is False, name
            assert session._state[widget_key] is False, widget_key

    def test_clears_column_widget_and_pagination_keys(self) -> None:
        session = _session()
        session._state.update(
            {
                "std_Name": "name",
                "add_p_min_Age": "0",
                "tf_edit_Name": 0,
                "source_preview_page": 3,
                "source_preview_page_size": 50,
                "cleaned_preview_page": 1,
            }
        )
        session.new_upload("beta.csv", _small_df())
        for key in (
            "std_Name",
            "add_p_min_Age",
            "tf_edit_Name",
            "source_preview_page",
            "source_preview_page_size",
            "cleaned_preview_page",
        ):
            assert key not in session._state, key

    def test_upload_failed_clears_frame_and_name(self) -> None:
        session = _session()
        session.new_upload("beta.csv", _small_df())
        session.mark_upload_failed()
        assert session.df is None
        assert session.loaded_file_name is None


class TestSetDictionary:
    def test_captures_description_baseline(self) -> None:
        session = _session()
        dictionary = _sample_dictionary()
        dictionary.profiles["Age"].description = "Age in years"
        session.set_dictionary(dictionary)
        assert session._state["description_baseline"] == {
            "Name": "",
            "Age": "Age in years",
        }

    def test_coercion_off_by_default(self) -> None:
        session = _session()
        dictionary = ColumnProfilingStep().profile(_small_df())
        assert session.set_dictionary(dictionary) is False

    def test_coercion_applied_when_flag_set(self) -> None:
        session = _session()
        session._state["auto_type_coercion"] = True
        df = pd.DataFrame({"Amount": ["1", "2", "3"]})
        dictionary = ColumnProfilingStep().profile(df)
        assert session.set_dictionary(dictionary) is True


class TestApplyDictionaryLoad:
    def _uploaded(self, **config) -> DataDictionary:
        dictionary = _sample_dictionary()
        dictionary.profiles["Age"].description = "From uploaded file"
        dictionary.profiles["Age"].data_type = "string"  # differs from detected int
        for name, value in config.items():
            setattr(dictionary.config, name, value)
        return dictionary

    def test_applies_upload_and_reports_extra_columns(self) -> None:
        session = _session()
        session.new_upload("data.csv", _small_df())
        uploaded = self._uploaded()
        result = session.apply_dictionary_load(
            uploaded, session.df.columns.tolist(), "dict.json"
        )
        assert result.extra_columns == []
        assert session.dictionary is not None
        assert session.dictionary.profiles["Age"].description == "From uploaded file"
        assert session.dictionary.configured is True
        assert session.processed_dict_name == "dict.json"
        assert session.input_dictionary is uploaded

    def test_pending_warning_set_for_extra_columns(self) -> None:
        session = _session()
        session.new_upload("data.csv", _small_df())
        uploaded = self._uploaded()
        uploaded.add_profile(ColumnProfile(source_name="Extra", data_type="string"))
        result = session.apply_dictionary_load(
            uploaded, session.df.columns.tolist(), "dict.json"
        )
        assert result.extra_columns == ["Extra"]
        assert session.pending_extra_columns_warning == ["Extra"]

    def test_detects_type_mismatches(self) -> None:
        session = _session()
        session.new_upload("data.csv", _small_df())
        result = session.apply_dictionary_load(
            self._uploaded(), session.df.columns.tolist(), "dict.json"
        )
        assert result.type_mismatches == {"Age": ("string", "integer")}

    def test_refreshes_raw_type_from_live_data_not_upload(self) -> None:
        """The raw type is re-detected from the loaded file, never taken from the upload."""
        session = _session()
        session.new_upload("data.csv", _small_df())
        uploaded = self._uploaded()
        uploaded.profiles["Age"].source_data_type = "float64"  # describes the older file

        session.apply_dictionary_load(uploaded, session.df.columns.tolist(), "dict.json")

        assert session.dictionary.profiles["Age"].source_data_type == str(session.df["Age"].dtype)
        assert session.dictionary.profiles["Name"].source_data_type == str(session.df["Name"].dtype)

    def test_new_column_gets_raw_type_and_coercion(self) -> None:
        """A column newly added by the upload is re-detected and becomes a coercion candidate."""
        session = _session()
        session.new_upload("data.csv", _small_df())
        only_name = DataDictionary()
        only_name.add_profile(
            ColumnProfile(source_name="Name", standardized_name="name", data_type="string")
        )
        session.set_dictionary(only_name)  # Age is unknown to it
        uploaded = self._uploaded(auto_type_coercion=True)  # Age typed "string"

        result = session.apply_dictionary_load(
            uploaded, session.df.columns.tolist(), "dict.json"
        )

        age = session.dictionary.profiles["Age"]
        assert age.source_data_type == str(session.df["Age"].dtype)  # re-detected, not blank
        assert result.coercion_applied is True
        coercions = [tf for tf in age.transformations if tf.origin == "auto_coercion"]
        assert coercions and coercions[0].type == "convert_type"

    def test_applies_uploaded_global_settings_to_both_keys(self) -> None:
        session = _session()
        session.new_upload("data.csv", _small_df())
        session.apply_dictionary_load(
            self._uploaded(
                remove_duplicates=True,
                standardize_column_names=True,
                auto_type_coercion=False,
            ),
            session.df.columns.tolist(),
            "dict.json",
        )
        assert session._state["deduplicate"] is True
        assert session._state["deduplicate_checkbox"] is True
        assert session._state["standardize_columns"] is True
        assert session._state["standardize_columns_checkbox"] is True
        assert session._state["auto_type_coercion"] is False

    def test_coercion_applied_from_uploaded_config(self) -> None:
        session = _session()
        session.new_upload("data.csv", _small_df())
        result = session.apply_dictionary_load(
            self._uploaded(auto_type_coercion=True),
            session.df.columns.tolist(),
            "dict.json",
        )
        assert result.coercion_applied is True

    def test_captures_uploaded_descriptions_as_baseline(self) -> None:
        session = _session()
        session.new_upload("data.csv", _small_df())
        session.apply_dictionary_load(
            self._uploaded(), session.df.columns.tolist(), "dict.json"
        )
        assert session._state["description_baseline"] == {
            "Name": "",
            "Age": "From uploaded file",
        }

    def test_column_widget_keys_cleared(self) -> None:
        session = _session()
        session.new_upload("data.csv", _small_df())
        session._state["std_Age"] = "stale"
        session.apply_dictionary_load(
            self._uploaded(), session.df.columns.tolist(), "dict.json"
        )
        assert "std_Age" not in session._state


class TestStoreResults:
    def test_stores_everything_and_snapshot(self) -> None:
        session = _session()
        session.set_dictionary(_sample_dictionary())
        cleaned = _small_df()
        session.store_results(
            cleaned=cleaned,
            report=object(),
            audit_trail={"entries": []},
            warnings=[{"column": "A"}],
            timestamp="2026-12-09-10-00-00",
            metadata={"run_timestamp": "2026-12-09-10-00-00"},
        )
        assert session.cleaned is cleaned
        assert session.audit_trail == {"entries": []}
        assert session.pipeline_warnings == [{"column": "A"}]
        assert session.artifact_timestamp == "2026-12-09-10-00-00"
        assert session._state["generation_notice"] is True
        assert session.results_exist() is True
        assert session.results_are_stale() is False

    def test_definitions_edit_makes_results_stale(self) -> None:
        session = _session()
        dictionary = _sample_dictionary()
        session.set_dictionary(dictionary)
        session.store_results(
            cleaned=_small_df(),
            report=object(),
            audit_trail={"entries": []},
            warnings=[],
            timestamp="t",
            metadata={"run_timestamp": "t"},
        )
        assert session.results_are_stale() is False
        dictionary.profiles["Age"].description = "Changed"
        assert session.results_are_stale() is True

    def test_results_exist_requires_all_three(self) -> None:
        session = _session()
        session._state["cleaned"] = object()
        assert session.results_exist() is False
        session._state["report"] = object()
        assert session.results_exist() is False
        session._state["audit_trail"] = object()
        assert session.results_exist() is True

    def test_stale_fails_safe_without_snapshot(self) -> None:
        session = _session()
        session._state.update(
            {"cleaned": object(), "report": object(), "audit_trail": object()}
        )
        session._state["results_signature"] = None
        assert session.results_are_stale() is True


class TestGlobalSettings:
    def test_set_writes_flag_and_widget_key(self) -> None:
        session = _session()
        session.set_global_setting("deduplicate", True)
        assert session._state["deduplicate"] is True
        assert session._state["deduplicate_checkbox"] is True

    def test_sync_copies_widget_values_into_flags(self) -> None:
        session = _session()
        session._state["standardize_columns_checkbox"] = True
        session.sync_global_settings()
        assert session._state["standardize_columns"] is True

    def test_sync_ignores_unset_widget_keys(self) -> None:
        session = _session()
        session._state["deduplicate"] = True
        session.sync_global_settings()
        assert session._state["deduplicate"] is True

    def test_pipeline_settings_reflects_flags_and_baseline(self) -> None:
        session = _session()
        session.set_global_setting("deduplicate", True)
        session._state["description_baseline"] = {"Age": "x"}
        settings = session.pipeline_settings()
        assert settings.deduplicate is True
        assert settings.standardize_columns is False
        assert settings.description_baseline == {"Age": "x"}


class TestNoticeAndWarnings:
    def test_clear_generation_notice(self) -> None:
        session = _session()
        assert session.clear_generation_notice() is False
        session._state["generation_notice"] = True
        assert session.clear_generation_notice() is True
        assert "generation_notice" not in session._state

    def test_pipeline_warnings_defaults_to_empty(self) -> None:
        session = _session()
        assert session.pipeline_warnings == []


class TestDefinitionsSignature:
    def test_signature_uses_session_state_mapping(self) -> None:
        dictionary = _sample_dictionary()
        state: dict = {"deduplicate": False}
        with_flag: dict = {"deduplicate": True}
        assert definitions_signature(dictionary, state=state) is not None
        assert definitions_signature(dictionary, state=state) != definitions_signature(
            dictionary, state=with_flag
        )

    def test_signature_none_for_missing_dictionary(self) -> None:
        assert definitions_signature(None) is None


def test_session_over_plain_dict_holds_defaults() -> None:
    """The session works over any MutableMapping (Streamlit's included)."""
    session = _session()
    session.set_global_setting("auto_type_coercion", True)
    assert session.auto_type_coercion is True
    assert session._state["auto_type_coercion_checkbox"] is True
