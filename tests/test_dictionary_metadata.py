"""Provenance metadata for saved data dictionary files (metadata section + status)."""

import json

from datacleaner.core.data_dictionary import (
    ColumnConstraints,
    ColumnProfile,
    DataDictionary,
    DataDictionaryConfig,
)
from datacleaner.ui.artifacts import (
    dictionary_metadata,
    run_metadata,
)

TIMESTAMP = "2026-12-04-10-30-00"


def _dictionary() -> DataDictionary:
    """A small but complete dictionary (rules, config, two profiles)."""
    dictionary = DataDictionary(
        config=DataDictionaryConfig(remove_duplicates=True, standardize_column_names=True)
    )
    dictionary.add_profile(
        ColumnProfile(
            source_name="Age",
            standardized_name="age_years",
            description="Student age in years",
            data_type="integer",
            constraints=ColumnConstraints(min_value=16, max_value=90),
        )
    )
    dictionary.add_profile(
        ColumnProfile(
            source_name="GPA",
            standardized_name="gpa",
            data_type="float",
            constraints=ColumnConstraints(min_value=0.0, max_value=4.0),
        )
    )
    return dictionary


class TestDictionaryMetadataStatus:
    def test_new_when_no_input_dictionary_loaded(self) -> None:
        """No uploaded input dictionary → status 'new' with the run fields carried over."""
        run = run_metadata("students.csv", TIMESTAMP)
        meta = dictionary_metadata(run, _dictionary(), None)

        assert meta == {
            "source_data_file": "students.csv",
            "run_timestamp": TIMESTAMP,
            "input_data_dictionary_file": "",
            "output_data_dictionary_file": f"data_dictionary_{TIMESTAMP}.json",
            "dictionary_status": "new",
        }

    def test_identical_round_trip(self) -> None:
        """A dictionary reloaded from its own saved file compares as 'identical'."""
        dictionary = _dictionary()
        input_dictionary = DataDictionary.from_json(
            dictionary.to_saved_json()
        )

        meta = dictionary_metadata(
            run_metadata("students.csv", TIMESTAMP, "seed_rules.json"),
            dictionary,
            input_dictionary,
        )

        assert meta["input_data_dictionary_file"] == "seed_rules.json"
        assert meta["dictionary_status"] == "identical"

    def test_modified_after_rule_edit(self) -> None:
        """Editing a saved rule field (a description) marks the dictionary 'modified'."""
        dictionary = _dictionary()
        input_dictionary = DataDictionary.from_json(
            dictionary.to_saved_json()
        )
        dictionary.get_profile("Age").description = "Edited description"

        meta = dictionary_metadata(
            run_metadata("students.csv", TIMESTAMP, "seed_rules.json"),
            dictionary,
            input_dictionary,
        )

        assert meta["dictionary_status"] == "modified"

    def test_modified_when_config_differs(self) -> None:
        """A changed global setting also counts as 'modified'."""
        dictionary = _dictionary()
        input_dictionary = DataDictionary.from_json(
            dictionary.to_saved_json()
        )
        dictionary.config.remove_duplicates = False

        meta = dictionary_metadata(
            run_metadata("students.csv", TIMESTAMP, "seed_rules.json"),
            dictionary,
            input_dictionary,
        )

        assert meta["dictionary_status"] == "modified"

    def test_profile_insertion_order_does_not_affect_status(self) -> None:
        """Upload/merge can reorder profiles; the same content stays 'identical'."""
        reordered = DataDictionary(config=DataDictionaryConfig(remove_duplicates=True, standardize_column_names=True))
        for profile in reversed(list(_dictionary().profiles.values())):
            reordered.add_profile(profile)

        meta = dictionary_metadata(
            run_metadata("students.csv", TIMESTAMP, "seed_rules.json"),
            _dictionary(),
            reordered,
        )

        assert meta["dictionary_status"] == "identical"

    def test_statistical_metadata_does_not_affect_status(self) -> None:
        """Saved files drop per-column statistics, so refreshed stats stay 'identical'."""
        dictionary = _dictionary()
        input_dictionary = DataDictionary.from_json(
            dictionary.to_saved_json()
        )
        dictionary.get_profile("Age").metadata.distinct_count = 42

        meta = dictionary_metadata(
            run_metadata("students.csv", TIMESTAMP, "seed_rules.json"),
            dictionary,
            input_dictionary,
        )

        assert meta["dictionary_status"] == "identical"


class TestDictionaryFileMetadata:
    def test_metadata_written_first(self) -> None:
        """The exported file opens with the metadata section, like report/audit files."""
        dictionary = _dictionary()
        meta = dictionary_metadata(
            run_metadata("students.csv", TIMESTAMP, "seed_rules.json"),
            dictionary,
            dictionary,
        )

        parsed = json.loads(dictionary.to_saved_json(metadata=meta))

        assert next(iter(parsed.keys())) == "metadata"
        assert parsed["metadata"] == meta
        # Profiles/config still carry the saved rules, without unit or statistics
        assert parsed["profiles"]["Age"]["description"] == "Student age in years"
        assert "unit" not in parsed["profiles"]["Age"]
        assert "metadata" not in parsed["profiles"]["Age"]
        assert parsed["config"]["remove_duplicates"] is True

    def test_without_metadata_output_unchanged(self) -> None:
        """Omitting metadata keeps the historical two-section file shape."""
        parsed = json.loads(_dictionary().to_saved_json())

        assert list(parsed.keys()) == ["profiles", "config"]

    def test_saved_file_with_metadata_reloads(self) -> None:
        """Exported files with a metadata section re-upload cleanly (it is ignored)."""
        dictionary = _dictionary()
        meta = dictionary_metadata(
            run_metadata("students.csv", TIMESTAMP, "seed_rules.json"),
            dictionary,
            dictionary,
        )

        restored = DataDictionary.from_json(dictionary.to_saved_json(metadata=meta))

        assert set(restored.profiles) == {"Age", "GPA"}
        assert restored.get_profile("Age").description == "Student age in years"
        assert restored.config.remove_duplicates is True
