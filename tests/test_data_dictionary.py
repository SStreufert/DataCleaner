"""Tests for DataDictionary, ColumnProfile, and the derived constraints summary."""

import json

import numpy as np
import pytest
from pydantic import ValidationError

from datacleaner.core.data_dictionary import (
    SAVED_DICTIONARY_EXCLUDE,
    ColumnConstraints,
    ColumnMetadata,
    ColumnProfile,
    DataDictionary,
)
from datacleaner.core.transformations import (
    set_range_transformation,
    validate_values_transformation,
)


def build_profile(**overrides: str) -> ColumnProfile:
    """Build a ColumnProfile with sensible defaults for testing."""
    fields: dict[str, str] = {
        "source_name": "age",
        "description": "Age of the person",
        "unit": "years",
        "data_type": "integer",
    }
    fields.update(overrides)
    return ColumnProfile(**fields)


class TestColumnConstraints:
    def test_default_constraints_are_unrestricted(self) -> None:
        constraints = ColumnConstraints()
        assert constraints.min_value is None
        assert constraints.max_value is None
        assert constraints.regex is None
        assert constraints.allowed_values is None

    def test_rejects_min_greater_than_max(self) -> None:
        with pytest.raises(ValidationError):
            ColumnConstraints(min_value=10.0, max_value=5.0)

    def test_accepts_min_less_than_max(self) -> None:
        constraints = ColumnConstraints(min_value=0.0, max_value=4.0)
        assert constraints.min_value == 0.0
        assert constraints.max_value == 4.0

    def test_rejects_invalid_regex(self) -> None:
        with pytest.raises(ValidationError):
            ColumnConstraints(regex="(")

    def test_accepts_valid_regex(self) -> None:
        constraints = ColumnConstraints(regex=r"^\+?\d{1,3}[\s-]?\d{3,14}$")
        assert constraints.regex == r"^\+?\d{1,3}[\s-]?\d{3,14}$"

    def test_accepts_allowed_values(self) -> None:
        constraints = ColumnConstraints(allowed_values=["freshman", "sophomore"])
        assert constraints.allowed_values == ["freshman", "sophomore"]


class TestColumnProfile:
    def test_requires_non_blank_name(self) -> None:
        with pytest.raises(ValidationError):
            ColumnProfile(source_name="")

    def test_holds_description_unit_and_data_type(self) -> None:
        profile = build_profile(
            source_name="phone",
            description="Contact phone number",
            unit="",
            data_type="string",
        )
        assert profile.source_name == "phone"
        assert profile.description == "Contact phone number"
        assert profile.data_type == "string"

    def test_constraints_default_to_unrestricted(self) -> None:
        profile = build_profile()
        assert profile.constraints == ColumnConstraints()

    def test_constraints_are_derived_from_transformations(self) -> None:
        profile = ColumnProfile(
            source_name="age",
            transformations=[set_range_transformation(minimum=0.0, maximum=120.0)],
        )
        assert profile.constraints == ColumnConstraints(min_value=0.0, max_value=120.0)

    def test_constraints_property_is_read_only(self) -> None:
        profile = build_profile()
        with pytest.raises(AttributeError):
            profile.constraints = ColumnConstraints(min_value=1.0)  # type: ignore[misc]


class TestDataTypeNormalization:
    def test_legacy_name_is_normalized(self) -> None:
        profile = ColumnProfile(source_name="age", data_type="int")
        assert profile.data_type == "integer"

    def test_canonical_name_passes_through(self) -> None:
        profile = ColumnProfile(source_name="age", data_type="boolean")
        assert profile.data_type == "boolean"

    def test_numpy_dtype_is_normalized(self) -> None:
        profile = ColumnProfile(source_name="age", data_type=np.dtype("int64"))
        assert profile.data_type == "integer"

    def test_numpy_scalar_type_is_normalized(self) -> None:
        profile = ColumnProfile(source_name="score", data_type=np.float64)
        assert profile.data_type == "float"

    def test_numpy_datetime_kind_is_normalized(self) -> None:
        profile = ColumnProfile(source_name="created", data_type=np.dtype("datetime64[ns]"))
        assert profile.data_type == "datetime"

    def test_unknown_data_type_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            ColumnProfile(source_name="age", data_type="banana")


class TestColumnProfileStandardizedName:
    def test_standardized_name_defaults_to_empty(self) -> None:
        profile = build_profile()
        assert profile.standardized_name == ""

    def test_holds_standardized_name(self) -> None:
        profile = build_profile(source_name="First Name", standardized_name="first_name")
        assert profile.standardized_name == "first_name"


class TestColumnProfileRules:
    def test_identical_rule_fields_are_equal(self) -> None:
        a = ColumnProfile(
            source_name="Age",
            description="Age",
            data_type="integer",
        )
        b = ColumnProfile(
            source_name="Age",
            description="Age",
            data_type="integer",
        )

        assert a.has_same_rules_as(b)

    def test_name_and_standardized_name_are_ignored(self) -> None:
        a = ColumnProfile(source_name="Age", standardized_name="age", data_type="integer")
        b = ColumnProfile(source_name="Age", standardized_name="renamed", data_type="integer")

        assert a.has_same_rules_as(b)

    def test_description_difference_breaks_equality(self) -> None:
        a = ColumnProfile(source_name="Age", description="Age", data_type="integer")
        b = ColumnProfile(source_name="Age", description="Age in years", data_type="integer")

        assert not a.has_same_rules_as(b)

    def test_data_type_difference_breaks_equality(self) -> None:
        a = ColumnProfile(source_name="Age", data_type="integer")
        b = ColumnProfile(source_name="Age", data_type="float")

        assert not a.has_same_rules_as(b)

    def test_transformation_difference_breaks_equality(self) -> None:
        a = ColumnProfile(
            source_name="GPA",
            data_type="float",
            transformations=[set_range_transformation(maximum=4.0)],
        )
        b = ColumnProfile(
            source_name="GPA",
            data_type="float",
            transformations=[set_range_transformation(maximum=5.0)],
        )

        assert not a.has_same_rules_as(b)


class TestDataDictionary:
    def test_get_profile_returns_profile_for_known_column(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(build_profile(source_name="age"))

        profile = dictionary.get_profile("age")

        assert profile.source_name == "age"

    def test_get_profile_raises_for_unknown_column(self) -> None:
        dictionary = DataDictionary()
        with pytest.raises(KeyError):
            dictionary.get_profile("missing")

    def test_json_round_trip_preserves_profiles(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(
            build_profile(source_name="age", unit="years", standardized_name="age")
        )
        dictionary.add_profile(
            ColumnProfile(
                source_name="GPA",
                standardized_name="gpa",
                description="Grade point average",
                data_type="float",
                transformations=[set_range_transformation(minimum=0.0, maximum=4.0)],
            )
        )

        restored = DataDictionary.from_json(dictionary.to_json())

        age = restored.get_profile("age")
        assert age.unit == "years"
        assert age.standardized_name == "age"
        gpa = restored.get_profile("GPA")
        assert gpa.description == "Grade point average"
        assert gpa.standardized_name == "gpa"
        # Constraints re-derive from the restored transformations.
        assert gpa.constraints.min_value == 0.0
        assert gpa.constraints.max_value == 4.0

    def test_from_json_rejects_invalid_profile(self) -> None:
        payload = '{"profiles": {"": {"constraints": {}}}}'
        with pytest.raises(ValidationError):
            DataDictionary.from_json(payload)

    def test_from_json_rejects_missing_profiles_key(self) -> None:
        with pytest.raises(ValueError):
            DataDictionary.from_json('{"columns": []}')

    def test_from_json_rejects_unknown_profile_keys(self) -> None:
        payload = '{"profiles": {"age": {"description": "x", "typo_field": 1}}}'
        with pytest.raises(ValueError):
            DataDictionary.from_json(payload)

    def test_from_json_ignores_stored_constraints(self) -> None:
        """Legacy files may carry a stored constraints section; it is a derived
        summary, so loading tolerates any shape and discards it."""
        payload = (
            '{"profiles": {"age": {"data_type": "integer", '
            '"constraints": {"min_val": 0}}}}'
        )
        restored = DataDictionary.from_json(payload)
        assert restored.get_profile("age").constraints == ColumnConstraints()

    def test_from_json_accepts_null_constraints(self) -> None:
        payload = '{"profiles": {"age": {"data_type": "integer", "constraints": null}}}'
        restored = DataDictionary.from_json(payload)
        assert restored.get_profile("age").constraints == ColumnConstraints()


class TestToJsonExcludesMetadataAndUnit:
    def test_to_json_keeps_unit_and_metadata_by_default(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="age",
                unit="years",
                data_type="integer",
                metadata=ColumnMetadata(data_type="integer", distinct_count=50),
            )
        )

        payload = json.loads(dictionary.to_json())

        for profile in payload["profiles"].values():
            assert "unit" in profile
            assert "metadata" in profile

    def test_to_saved_json_omits_unit_and_metadata(self) -> None:
        """The saved-file shape lives once: to_saved_json drops unit and metadata."""
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="age",
                unit="years",
                data_type="integer",
                metadata=ColumnMetadata(data_type="integer", distinct_count=50),
            )
        )

        payload = json.loads(dictionary.to_saved_json())

        for profile in payload["profiles"].values():
            assert "metadata" not in profile
            assert "unit" not in profile

    def test_to_saved_json_matches_manual_exclusion(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="age",
                unit="years",
                data_type="integer",
                metadata=ColumnMetadata(data_type="integer", distinct_count=50),
            )
        )

        assert dictionary.to_saved_json() == dictionary.to_json(
            exclude=SAVED_DICTIONARY_EXCLUDE
        )

    def test_to_json_excluding_keeps_other_fields(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="age",
                description="Age",
                standardized_name="age",
                data_type="integer",
                transformations=[set_range_transformation(minimum=0, maximum=120)],
            )
        )

        payload = json.loads(dictionary.to_saved_json())
        profile = payload["profiles"]["age"]

        assert profile["description"] == "Age"
        assert profile["standardized_name"] == "age"
        assert profile["data_type"] == "integer"
        # The derived constraints summary is still injected for consumers.
        assert profile["constraints"]["min_value"] == 0
        assert profile["constraints"]["max_value"] == 120

    def test_from_json_accepts_metadata_and_unit_for_backward_compat(self) -> None:
        payload = (
            '{"profiles": {"age": {'
            '"unit": "years", "data_type": "integer", '
            '"metadata": {"data_type": "integer", "distinct_count": 5}}}}'
        )

        restored = DataDictionary.from_json(payload)

        age = restored.get_profile("age")
        assert age.unit == "years"
        assert age.metadata.distinct_count == 5


class TestCanonicalDataType:
    def test_bracketed_alias_parsing(self) -> None:
        """Test canonical_data_type with bracketed alias like 'float64[pyarrow]'."""
        from datacleaner.core.data_dictionary import canonical_data_type
        assert canonical_data_type('float64[pyarrow]') == 'float'
        assert canonical_data_type('int64[nullable]') == 'integer'
        assert canonical_data_type('string[python]') == 'string'

    def test_extension_dtype_name_fallback(self) -> None:
        """Test canonical_data_type with extension dtype .name attribute."""
        from datacleaner.core.data_dictionary import canonical_data_type
        
        # Create a mock extension dtype with .name attribute
        class MockExtensionDtype:
            def __init__(self, name: str) -> None:
                self.name = name
        
        # Test with known type name
        dtype = MockExtensionDtype('Int64')
        assert canonical_data_type(dtype) == 'integer'
        
        # Test with unknown type name (should raise ValueError)
        dtype_unknown = MockExtensionDtype('UnknownType')
        try:
            canonical_data_type(dtype_unknown)
            assert False, "Expected ValueError"
        except ValueError:
            pass  # Expected

    def test_unknown_object_value_error(self) -> None:
        """Test canonical_data_type raises ValueError for unknown objects."""
        from datacleaner.core.data_dictionary import canonical_data_type
        
        # Test with object that has no recognizable attributes
        class UnknownObject:
            pass
        
        try:
            canonical_data_type(UnknownObject())
            assert False, "Expected ValueError"
        except ValueError as e:
            assert "unknown data_type" in str(e)


class TestValidatedFields:
    def test_type_error_for_non_dict(self) -> None:
        """Test _validated_fields raises TypeError for non-dict input."""
        from datacleaner.core.data_dictionary import _validated_fields
        
        # Test with constraints
        try:
            _validated_fields("test_col", "not_a_dict", {"min_value", "max_value"}, "constraints")
            assert False, "Expected TypeError"
        except TypeError as e:
            assert "constraints for 'test_col' must be an object or null" in str(e)
        
        # Test with metadata
        try:
            _validated_fields("test_col", ["not", "a", "dict"], {"data_type", "distinct_count"}, "metadata")
            assert False, "Expected TypeError"
        except TypeError as e:
            assert "metadata for 'test_col' must be an object or null" in str(e)

    def test_value_error_for_unknown_keys(self) -> None:
        """Test _validated_fields raises ValueError for unknown keys."""
        from datacleaner.core.data_dictionary import _validated_fields
        
        # Test with constraints
        try:
            _validated_fields("test_col", {"unknown_key": "value"}, {"min_value", "max_value"}, "constraints")
            assert False, "Expected ValueError"
        except ValueError as e:
            assert "unknown keys in constraints for 'test_col': ['unknown_key']" in str(e)
        
        # Test with metadata
        try:
            _validated_fields("test_col", {"another_unknown": 123}, {"data_type", "distinct_count"}, "metadata")
            assert False, "Expected ValueError"
        except ValueError as e:
            assert "unknown keys in metadata for 'test_col': ['another_unknown']" in str(e)


class TestDataDictionaryFromJson:
    def test_type_error_for_non_dict_profile_value(self) -> None:
        """Test DataDictionary.from_json raises TypeError when profile value is not a dict."""
        # Profile value is a string instead of dict
        payload = '{"profiles": {"age": "not_a_dict"}}'
        try:
            DataDictionary.from_json(payload)
            assert False, "Expected TypeError"
        except TypeError as e:
            assert "profile for 'age' must be an object" in str(e)
        
        # Profile value is a list instead of dict
        payload = '{"profiles": {"age": ["not", "a", "dict"]}}'
        try:
            DataDictionary.from_json(payload)
            assert False, "Expected TypeError"
        except TypeError as e:
            assert "profile for 'age' must be an object" in str(e)


class TestColumnMetadata:
    def test_normalize_data_type_with_valid_value(self) -> None:
        """Test ColumnMetadata._normalize_data_type with valid data_type value."""
        from datacleaner.core.data_dictionary import ColumnMetadata
        # This should hit line 130: return canonical_data_type(value)
        metadata = ColumnMetadata()
        result = metadata._normalize_data_type("int64")
        assert result == "integer"
        
    def test_normalize_data_type_with_empty_value(self) -> None:
        """Test ColumnMetadata._normalize_data_type with empty value."""
        from datacleaner.core.data_dictionary import ColumnMetadata
        metadata = ColumnMetadata()
        # Should hit the if condition and return "" (line 129)
        result = metadata._normalize_data_type("")
        assert result == ""
        result = metadata._normalize_data_type(None)
        assert result == ""


class TestColumnMetadataIsEmpty:
    def test_default_metadata_is_empty(self) -> None:
        """A fresh ColumnMetadata (what saved files parse back to) is empty."""
        assert ColumnMetadata().is_empty is True

    def test_empty_data_type_variants_are_empty(self) -> None:
        assert ColumnMetadata(data_type="").is_empty is True
        assert ColumnMetadata(data_type=None).is_empty is True

    @pytest.mark.parametrize(
        "field, value",
        [
            ("data_type", "integer"),
            ("distinct_count", 3),
            ("missing_count", 1),
            ("null_ratio", 0.5),
            ("min_value", 0.0),
            ("max_value", 10.0),
            ("pattern", r"\d+"),
            ("mean_value", 5.0),
            ("median_value", 5.0),
            ("mode_value", 5),
            ("type_distribution", {"integer": 3}),
        ],
    )
    def test_any_recorded_statistic_is_not_empty(self, field: str, value: object) -> None:
        metadata = ColumnMetadata(**{field: value})
        assert metadata.is_empty is False

    def test_empty_type_distribution_dict_is_empty(self) -> None:
        assert ColumnMetadata(type_distribution={}).is_empty is True


class TestApplyUpload:
    """The one policy for applying an uploaded dictionary (replace_matching).

    These tests are the policy's single test matrix; the UI-level flows that
    exercise it live in tests/test_data_dictionary_upload.py.
    """

    @staticmethod
    def _draft() -> DataDictionary:
        """A freshly auto-profiled-style dictionary (configured=False)."""
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="Age",
                standardized_name="age",
                description="Auto Age",
                unit="years",
                data_type="integer",
                source_data_type="object",
                transformations=[set_range_transformation(minimum=0.0, maximum=120.0)],
                metadata=ColumnMetadata(data_type="integer", distinct_count=12),
            )
        )
        dictionary.add_profile(
            ColumnProfile(
                source_name="GPA",
                standardized_name="gpa",
                description="Auto GPA",
                data_type="float",
            )
        )
        dictionary.configured = False
        return dictionary

    @staticmethod
    def _uploaded() -> DataDictionary:
        """An external dictionary uploaded by the user."""
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="Age",
                standardized_name="age_years",
                description="Uploaded Age",
                data_type="integer",
                transformations=[set_range_transformation(minimum=5.0, maximum=90.0)],
            )
        )
        dictionary.add_profile(
            ColumnProfile(
                source_name="Status",
                standardized_name="status",
                description="Uploaded Status",
                data_type="string",
                transformations=[
                    validate_values_transformation(["active", "inactive"], on_mismatch="flag")
                ],
            )
        )
        return dictionary

    def test_filters_to_source_columns_and_reports_extra_sorted(self) -> None:
        draft = self._draft()
        uploaded = self._uploaded()
        uploaded.add_profile(ColumnProfile(source_name="NoSuchColumn", data_type="string"))
        uploaded.add_profile(ColumnProfile(source_name="AnotherMissing", data_type="float"))

        extra = draft.apply_upload(uploaded, source_columns=["Age", "GPA", "Status"])

        assert extra == ["AnotherMissing", "NoSuchColumn"]
        assert set(draft.profiles) == {"Age", "GPA", "Status"}

    def test_matching_column_overwrites_user_fields_even_blank(self) -> None:
        draft = self._draft()
        uploaded = DataDictionary()
        uploaded.add_profile(
            ColumnProfile(
                source_name="Age",
                standardized_name="",  # blank — must overwrite "age"
                description="",  # blank — must overwrite "Auto Age"
                unit="",  # blank — must overwrite "years"
                data_type="",  # blank — must overwrite "integer"
            )
        )

        draft.apply_upload(uploaded, source_columns=["Age", "GPA"])

        age = draft.get_profile("Age")
        assert age.standardized_name == ""
        assert age.description == ""
        assert age.unit == ""
        assert age.data_type == ""

    def test_matching_column_takes_upload_transformations(self) -> None:
        draft = self._draft()
        uploaded = self._uploaded()

        draft.apply_upload(uploaded, source_columns=["Age", "GPA"])

        age = draft.get_profile("Age")
        assert [tf.type for tf in age.transformations] == ["set_range"]
        assert age.constraints.min_value == 5.0
        assert age.constraints.max_value == 90.0

    def test_matching_column_keeps_metadata_when_upload_metadata_empty(self) -> None:
        """Saved uploads carry no statistics; the draft's own statistics survive."""
        draft = self._draft()
        uploaded = self._uploaded()

        draft.apply_upload(uploaded, source_columns=["Age", "GPA"])

        age = draft.get_profile("Age")
        assert age.metadata.distinct_count == 12
        assert age.metadata.data_type == "integer"

    def test_matching_column_refreshes_metadata_when_upload_has_any(self) -> None:
        """An upload that carries real statistics (e.g. a live re-profile) replaces them."""
        draft = self._draft()
        uploaded = DataDictionary()
        uploaded.add_profile(
            ColumnProfile(
                source_name="Age",
                standardized_name="age_years",
                data_type="integer",
                metadata=ColumnMetadata(data_type="integer", distinct_count=99),
            )
        )

        draft.apply_upload(uploaded, source_columns=["Age"])

        assert draft.get_profile("Age").metadata.distinct_count == 99

    def test_matching_column_never_takes_raw_type_from_upload(self) -> None:
        """The raw type describes the loaded data file — the upload never wins."""
        draft = self._draft()  # Age.source_data_type == "object"
        uploaded = self._uploaded()
        uploaded.get_profile("Age").source_data_type = "int64"

        draft.apply_upload(uploaded, source_columns=["Age", "GPA"])

        assert draft.get_profile("Age").source_data_type == "object"

    def test_new_column_added_with_uploaded_settings_and_blank_raw_type(self) -> None:
        draft = self._draft()
        uploaded = self._uploaded()  # Status is in source_columns but not in the draft

        draft.apply_upload(uploaded, source_columns=["Age", "GPA", "Status"])

        status = draft.get_profile("Status")
        assert status.standardized_name == "status"
        assert status.description == "Uploaded Status"
        assert status.constraints.allowed_values == ["active", "inactive"]
        assert status.source_data_type == ""  # the session re-detects it from the live data

    def test_columns_upload_doesnt_mention_are_untouched(self) -> None:
        draft = self._draft()
        uploaded = self._uploaded()  # no GPA profile

        draft.apply_upload(uploaded, source_columns=["Age", "GPA", "Status"])

        gpa = draft.get_profile("GPA")
        assert gpa.standardized_name == "gpa"
        assert gpa.description == "Auto GPA"

    def test_empty_target_adopts_uploaded_columns(self) -> None:
        """The session's no-current-dictionary path: an empty base adopts the upload."""
        draft = DataDictionary()

        extra = draft.apply_upload(self._uploaded(), source_columns=["Age", "Status"])

        assert extra == []
        assert set(draft.profiles) == {"Age", "Status"}
        assert draft.configured is True

    def test_marks_dictionary_configured(self) -> None:
        draft = self._draft()
        assert draft.configured is False

        draft.apply_upload(self._uploaded(), source_columns=["Age", "GPA"])

        assert draft.configured is True

    def test_policy_parameter_accepts_replace_matching(self) -> None:
        draft = self._draft()

        extra = draft.apply_upload(
            self._uploaded(), source_columns=["Age", "GPA"], policy="replace_matching"
        )

        assert extra == ["Status"]