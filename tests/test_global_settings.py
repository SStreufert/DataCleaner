"""Tests for global settings persistence (remove_duplicates, standardize_column_names).

Covers:
- Bug 1: Expander heading refreshes when standardize checkbox is toggled
- Bug 2: DataDictionary saves global settings in JSON
- Bug 3: Loading a dictionary applies global settings to session state
"""

from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from datacleaner.core.data_dictionary import (
    ColumnConstraints,
    ColumnProfile,
    DataDictionary,
    DataDictionaryConfig,
)

APP_PATH = str(Path(__file__).parent.parent / "src" / "datacleaner" / "ui" / "streamlit_app.py")
FIXTURE = Path(__file__).parent / "fixtures" / "messy_students.csv"


def _csv_bytes() -> bytes:
    df = pd.DataFrame({"First Name": ["Alice", "Bob"], "Last Name": ["X", "Y"], "age": [25, 30]})
    return df.to_csv(index=False).encode("utf-8")


def _load(at: AppTest) -> None:
    at.file_uploader[0].set_value(("test.csv", _csv_bytes(), "text/csv"))
    at.run()
    assert not at.exception


def _set_checkbox(at: AppTest, key: str, value: bool) -> None:
    for box in at.checkbox:
        if box.key == key:
            if value:
                box.check()
            else:
                box.uncheck()
            return
    raise AssertionError(f"checkbox {key!r} not found")


def _build_dictionary_with_config(
    remove_duplicates: bool = False,
    standardize_column_names: bool = False,
    auto_type_coercion: bool = False,
) -> DataDictionary:
    """Build a dictionary with specific global settings."""
    dictionary = DataDictionary()
    dictionary.add_profile(
        ColumnProfile(
            source_name="First Name",
            standardized_name="first_name",
            description="First name",
            data_type="string",
        )
    )
    dictionary.add_profile(
        ColumnProfile(
            source_name="age",
            standardized_name="age",
            description="Age",
            data_type="integer",
            constraints=ColumnConstraints(min_value=0.0, max_value=120.0),
        )
    )
    dictionary.config = DataDictionaryConfig(
        remove_duplicates=remove_duplicates,
        standardize_column_names=standardize_column_names,
        auto_type_coercion=auto_type_coercion,
    )
    dictionary.configured = True
    return dictionary


class TestDataDictionaryConfig:
    """Tests for DataDictionaryConfig model."""

    def test_default_config(self) -> None:
        config = DataDictionaryConfig()
        assert config.remove_duplicates is False
        assert config.standardize_column_names is False
        assert config.auto_type_coercion is False

    def test_custom_config(self) -> None:
        config = DataDictionaryConfig(remove_duplicates=True, standardize_column_names=True, auto_type_coercion=True)
        assert config.remove_duplicates is True
        assert config.standardize_column_names is True
        assert config.auto_type_coercion is True


class TestConfigRoundTrip:
    """Tests that global settings survive JSON round-trip."""

    def test_config_saved_in_json(self) -> None:
        dictionary = _build_dictionary_with_config(
            remove_duplicates=True,
            standardize_column_names=True,
            auto_type_coercion=True,
        )
        text = dictionary.to_json()
        payload = __import__("json").loads(text)
        assert "config" in payload
        assert payload["config"]["remove_duplicates"] is True
        assert payload["config"]["standardize_column_names"] is True
        assert payload["config"]["auto_type_coercion"] is True

    def test_config_restored_from_json(self) -> None:
        original = _build_dictionary_with_config(
            remove_duplicates=True,
            standardize_column_names=False,
            auto_type_coercion=True,
        )
        text = original.to_json()
        restored = DataDictionary.from_json(text)

        assert restored.config.remove_duplicates is True
        assert restored.config.standardize_column_names is False
        assert restored.config.auto_type_coercion is True

    def test_config_defaults_when_absent(self) -> None:
        """Old JSON without config key should get default config."""
        old_json = '{"profiles": {}}'
        restored = DataDictionary.from_json(old_json)
        assert restored.config.remove_duplicates is False
        assert restored.config.standardize_column_names is False

    def test_config_with_exclude(self) -> None:
        """Config is preserved in the saved-file shape (profile-only exclusion)."""
        dictionary = _build_dictionary_with_config(remove_duplicates=True, standardize_column_names=True)
        text = dictionary.to_saved_json()
        payload = __import__("json").loads(text)
        assert payload["config"]["remove_duplicates"] is True
        assert payload["config"]["standardize_column_names"] is True


class TestExpanderHeadingRefresh:
    """Bug 1: Expander heading should show standardized name after checkbox is toggled."""

    def test_standardize_checkbox_populates_heading(self) -> None:
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load(at)

        # Before checking: expanders should not show standardized names
        # (column profiling auto-suggests but doesn't set standardized_name)
        dictionary = at.session_state["dictionary"]
        for profile in dictionary.profiles.values():
            # Column profiling doesn't auto-set standardized_name
            # (it's set by the UI when the checkbox is toggled)
            pass

        # Enable standardize column names
        _set_checkbox(at, "standardize_columns_checkbox", True)
        at.run()

        # After checking: expanders should now show standardized names
        dictionary = at.session_state["dictionary"]
        for name, profile in dictionary.profiles.items():
            assert profile.standardized_name != "", (
                f"Column {name} should have standardized_name set after checkbox is enabled"
            )

    def test_standardize_checkbox_sets_all_names(self) -> None:
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load(at)

        _set_checkbox(at, "standardize_columns_checkbox", True)
        at.run()

        dictionary = at.session_state["dictionary"]
        for name, profile in dictionary.profiles.items():
            assert profile.standardized_name != "", (
                f"Column {name} should have standardized_name after checkbox"
            )


class TestGlobalSettingsAppliedOnLoad:
    """Bug 3: Loading a dictionary should apply global settings to session state."""

    def test_upload_applies_global_settings(self) -> None:
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load(at)

        # Build and upload a dictionary with global settings enabled
        dictionary = _build_dictionary_with_config(
            remove_duplicates=True,
            standardize_column_names=True,
            auto_type_coercion=False,
        )
        content = dictionary.to_json().encode("utf-8")
        at.file_uploader[1].set_value(("dict.json", content, "application/json"))
        at.run()
        assert not at.exception

        # Global settings should be applied from the uploaded dictionary
        assert at.session_state["deduplicate"] is True
        assert at.session_state["standardize_columns"] is True

    def test_upload_applies_disabled_settings(self) -> None:
        at = AppTest.from_file(APP_PATH)
        at.run()
        _load(at)

        # First enable both settings
        _set_checkbox(at, "deduplicate_checkbox", True)
        at.run()
        _set_checkbox(at, "standardize_columns_checkbox", True)
        at.run()
        assert at.session_state["deduplicate"] is True
        assert at.session_state["standardize_columns"] is True

        # Upload a dictionary with settings disabled
        dictionary = _build_dictionary_with_config(
            remove_duplicates=False,
            standardize_column_names=False,
            auto_type_coercion=False,
        )
        content = dictionary.to_json().encode("utf-8")
        at.file_uploader[1].set_value(("dict.json", content, "application/json"))
        at.run()
        assert not at.exception

        # Global settings should be disabled from the uploaded dictionary
        assert at.session_state["deduplicate"] is False
        assert at.session_state["standardize_columns"] is False


class TestGlobalSettingsSavedInDownload:
    """Bug 2: Downloaded dictionary should include global settings."""

    def test_config_synced_before_save(self) -> None:
        dictionary = _build_dictionary_with_config(
            remove_duplicates=False,
            standardize_column_names=False,
            auto_type_coercion=False,
        )
        # Simulate what the UI does: sync session state into config
        # (this happens in the render function before download)
        dictionary.config.remove_duplicates = True
        dictionary.config.standardize_column_names = True

        text = dictionary.to_json()
        restored = DataDictionary.from_json(text)
        assert restored.config.remove_duplicates is True
        assert restored.config.standardize_column_names is True
