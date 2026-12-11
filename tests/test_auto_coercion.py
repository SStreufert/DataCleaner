"""Tests for automatic type coercion as explicit transformations (Plan A)."""


from datacleaner.core.data_dictionary import (
    ColumnMetadata,
    ColumnProfile,
    DataDictionary,
    DataDictionaryConfig,
)
from datacleaner.core.suggestions import (
    natural_canonical_type,
    needs_coercion,
    populate_coercion_transformations,
    remove_coercion_transformations,
)
from datacleaner.core.transformations import (
    Transformation,
    convert_type_transformation,
)


def _build_profile(
    source_name: str,
    data_type: str,
    source_data_type: str,
    transformations: list[Transformation] | None = None,
) -> ColumnProfile:
    """Build a ColumnProfile with sensible defaults for testing."""
    return ColumnProfile(
        source_name=source_name,
        data_type=data_type,
        source_data_type=source_data_type,
        transformations=transformations or [],
        metadata=ColumnMetadata(data_type=data_type),
    )


def _build_dictionary() -> DataDictionary:
    """Build a basic dictionary for testing."""
    dictionary = DataDictionary(configured=False)
    return dictionary


class TestNaturalCanonicalType:
    """Tests for natural_canonical_type function."""

    def test_object_maps_to_string(self) -> None:
        assert natural_canonical_type("object") == "string"
        assert natural_canonical_type("string") == "string"
        assert natural_canonical_type("str") == "string"

    def test_integer_types_map_to_integer(self) -> None:
        assert natural_canonical_type("int64") == "integer"
        assert natural_canonical_type("int32") == "integer"
        assert natural_canonical_type("long") == "integer"
        assert natural_canonical_type("int") == "integer"
        assert natural_canonical_type("integer") == "integer"

    def test_float_types_map_to_float(self) -> None:
        assert natural_canonical_type("float64") == "float"
        assert natural_canonical_type("float32") == "float"
        assert natural_canonical_type("double") == "float"
        assert natural_canonical_type("float") == "float"

    def test_datetime_types_map_to_datetime(self) -> None:
        assert natural_canonical_type("datetime64") == "datetime"
        assert natural_canonical_type("datetime64[ns]") == "datetime"
        assert natural_canonical_type("timestamp") == "datetime"
        assert natural_canonical_type("datetime") == "datetime"

    def test_boolean_types_map_to_boolean(self) -> None:
        assert natural_canonical_type("bool") == "boolean"
        assert natural_canonical_type("boolean") == "boolean"

    def test_empty_source_type_defaults_to_string(self) -> None:
        assert natural_canonical_type("") == "string"
        assert natural_canonical_type("unknown_type") == "string"  # falls back on ValueError


class TestNeedsCoercion:
    """Tests for needs_coercion function - the core decision logic."""

    def test_object_to_datetime_needs_coercion(self) -> None:
        """object source with datetime detected needs coercion."""
        profile = _build_profile("col", "datetime", "object")
        assert needs_coercion(profile) is True

    def test_object_to_integer_needs_coercion(self) -> None:
        """object source with integer detected needs coercion."""
        profile = _build_profile("col", "integer", "object")
        assert needs_coercion(profile) is True

    def test_object_to_float_needs_coercion(self) -> None:
        """object source with float detected needs coercion."""
        profile = _build_profile("col", "float", "object")
        assert needs_coercion(profile) is True

    def test_object_to_boolean_needs_coercion(self) -> None:
        """object source with boolean detected needs coercion."""
        profile = _build_profile("col", "boolean", "object")
        assert needs_coercion(profile) is True

    def test_object_to_string_no_coercion(self) -> None:
        """object source with string detected - no coercion (no-op)."""
        profile = _build_profile("col", "string", "object")
        assert needs_coercion(profile) is False

    def test_datetime64_to_datetime_no_coercion(self) -> None:
        """datetime64 source with datetime detected - no coercion."""
        profile = _build_profile("col", "datetime", "datetime64")
        assert needs_coercion(profile) is False
        
        profile2 = _build_profile("col", "datetime", "datetime64[ns]")
        assert needs_coercion(profile2) is False

    def test_int64_to_integer_no_coercion(self) -> None:
        """int64 source with integer detected - no coercion."""
        profile = _build_profile("col", "integer", "int64")
        assert needs_coercion(profile) is False

    def test_float64_to_float_no_coercion(self) -> None:
        """float64 source with float detected - no coercion."""
        profile = _build_profile("col", "float", "float64")
        assert needs_coercion(profile) is False

    def test_float64_to_integer_needs_coercion(self) -> None:
        """float64 source with integer detected - needs coercion (all-integral promotion)."""
        profile = _build_profile("col", "integer", "float64")
        assert needs_coercion(profile) is True

    def test_string_to_string_no_coercion(self) -> None:
        """string source with string detected - no coercion."""
        profile = _build_profile("col", "string", "string")
        assert needs_coercion(profile) is False

    def test_empty_data_type_no_coercion(self) -> None:
        """Empty data_type means no detection - no coercion."""
        profile = _build_profile("col", "", "object")
        assert needs_coercion(profile) is False
        
        profile2 = _build_profile("col", None, "object")  # type: ignore
        assert needs_coercion(profile2) is False

    def test_bool_to_boolean_no_coercion(self) -> None:
        """bool source with boolean detected - no coercion."""
        profile = _build_profile("col", "boolean", "bool")
        assert needs_coercion(profile) is False


class TestPopulateCoercionTransformations:
    """Tests for populate_coercion_transformations function."""

    def test_populates_for_object_to_datetime(self) -> None:
        dictionary = _build_dictionary()
        profile = _build_profile("date_col", "datetime", "object")
        dictionary.add_profile(profile)
        
        count = populate_coercion_transformations(dictionary)
        
        assert count == 1
        assert dictionary.configured is True
        assert len(profile.transformations) == 1
        tf = profile.transformations[0]
        assert tf.type == "convert_type"
        assert tf.params["data_type"] == "datetime"
        assert tf.origin == "auto_coercion"

    def test_populates_for_object_to_integer(self) -> None:
        dictionary = _build_dictionary()
        profile = _build_profile("age_col", "integer", "object")
        dictionary.add_profile(profile)
        
        count = populate_coercion_transformations(dictionary)
        
        assert count == 1
        tf = profile.transformations[0]
        assert tf.type == "convert_type"
        assert tf.params["data_type"] == "integer"
        assert tf.origin == "auto_coercion"

    def test_populates_for_float64_to_integer(self) -> None:
        dictionary = _build_dictionary()
        profile = _build_profile("score_col", "integer", "float64")
        dictionary.add_profile(profile)
        
        count = populate_coercion_transformations(dictionary)
        
        assert count == 1
        tf = profile.transformations[0]
        assert tf.type == "convert_type"
        assert tf.params["data_type"] == "integer"
        assert tf.origin == "auto_coercion"

    def test_skips_no_op_coercions(self) -> None:
        """object→string, datetime64→datetime, int64→integer should not be populated."""
        dictionary = _build_dictionary()
        
        # These should NOT get transformations
        dictionary.add_profile(_build_profile("str_col", "string", "object"))
        dictionary.add_profile(_build_profile("date_col", "datetime", "datetime64"))
        dictionary.add_profile(_build_profile("int_col", "integer", "int64"))
        dictionary.add_profile(_build_profile("float_col", "float", "float64"))
        dictionary.add_profile(_build_profile("bool_col", "boolean", "bool"))
        
        count = populate_coercion_transformations(dictionary)
        
        assert count == 0
        for profile in dictionary.profiles.values():
            assert len(profile.transformations) == 0

    def test_idempotent_multiple_calls(self) -> None:
        """Calling populate multiple times doesn't create duplicates."""
        dictionary = _build_dictionary()
        profile = _build_profile("date_col", "datetime", "object")
        dictionary.add_profile(profile)
        
        # First call
        count1 = populate_coercion_transformations(dictionary)
        # Second call
        count2 = populate_coercion_transformations(dictionary)
        # Third call
        count3 = populate_coercion_transformations(dictionary)
        
        assert count1 == 1
        assert count2 == 1
        assert count3 == 1
        assert len(profile.transformations) == 1
        assert profile.transformations[0].origin == "auto_coercion"

    def test_replaces_existing_auto_coercion(self) -> None:
        """Re-toggling on replaces prior auto transformations (no duplicates)."""
        dictionary = _build_dictionary()
        profile = _build_profile("date_col", "datetime", "object")
        dictionary.add_profile(profile)
        
        # Add an old auto_coercion transformation
        old_tf = convert_type_transformation("string")  # Wrong type!
        old_tf.origin = "auto_coercion"
        profile.transformations = [old_tf]
        
        # Populate should replace it
        populate_coercion_transformations(dictionary)
        
        assert len(profile.transformations) == 1
        tf = profile.transformations[0]
        assert tf.params["data_type"] == "datetime"  # Correct type now
        assert tf.origin == "auto_coercion"

    def test_preserves_user_transformations(self) -> None:
        """User-created transformations (origin="") are never touched."""
        dictionary = _build_dictionary()
        profile = _build_profile("date_col", "datetime", "object")
        # User added a trim transformation
        user_tf = Transformation(type="trim", origin="")
        profile.transformations = [user_tf]
        dictionary.add_profile(profile)
        
        populate_coercion_transformations(dictionary)
        
        assert len(profile.transformations) == 2
        # User transformation should be first (auto_coercion now appends at end)
        assert profile.transformations[0].type == "trim"
        assert profile.transformations[0].origin == ""
        # Auto coercion should be at index 1 (runs last)
        assert profile.transformations[1].type == "convert_type"
        assert profile.transformations[1].origin == "auto_coercion"
        assert profile.transformations[1].params["data_type"] == "datetime"

    def test_appends_at_end(self) -> None:
        """Auto coercion transformations are appended at the end (run last)."""
        dictionary = _build_dictionary()
        profile = _build_profile("date_col", "datetime", "object")
        # User added transformations before auto population
        user_tf1 = Transformation(type="trim", origin="")
        user_tf2 = Transformation(type="change_case", params={"mode": "lower"}, origin="")
        profile.transformations = [user_tf1, user_tf2]
        dictionary.add_profile(profile)
        
        populate_coercion_transformations(dictionary)
        
        assert len(profile.transformations) == 3
        # User transformations first, auto_coercion last
        assert profile.transformations[0].type == "trim"
        assert profile.transformations[0].origin == ""
        assert profile.transformations[1].type == "change_case"
        assert profile.transformations[1].origin == ""
        assert profile.transformations[2].type == "convert_type"
        assert profile.transformations[2].origin == "auto_coercion"

    def test_multiple_columns(self) -> None:
        """Populate works correctly across multiple columns."""
        dictionary = _build_dictionary()
        dictionary.add_profile(_build_profile("date_col", "datetime", "object"))
        dictionary.add_profile(_build_profile("age_col", "integer", "object"))
        dictionary.add_profile(_build_profile("name_col", "string", "object"))  # no coercion
        
        count = populate_coercion_transformations(dictionary)
        
        assert count == 2
        assert len(dictionary.profiles["date_col"].transformations) == 1
        assert len(dictionary.profiles["age_col"].transformations) == 1
        assert len(dictionary.profiles["name_col"].transformations) == 0


class TestRemoveCoercionTransformations:
    """Tests for remove_coercion_transformations function."""

    def test_removes_auto_coercion_only(self) -> None:
        """Removes only origin='auto_coercion', leaves others."""
        dictionary = _build_dictionary()
        profile = _build_profile("date_col", "datetime", "object")
        
        # Add mixed transformations
        auto_tf = convert_type_transformation("datetime")
        auto_tf.origin = "auto_coercion"
        user_tf = Transformation(type="trim", origin="")
        plan_b_tf = Transformation(type="validate_regex", params={"pattern": r"\d+"}, origin="auto_constraint")
        profile.transformations = [auto_tf, user_tf, plan_b_tf]
        dictionary.add_profile(profile)
        
        count = remove_coercion_transformations(dictionary)
        
        assert count == 1
        assert len(profile.transformations) == 2
        assert profile.transformations[0].type == "trim"
        assert profile.transformations[0].origin == ""
        assert profile.transformations[1].type == "validate_regex"
        assert profile.transformations[1].origin == "auto_constraint"

    def test_returns_count_removed(self) -> None:
        """Returns the number of transformations removed."""
        dictionary = _build_dictionary()
        profile = _build_profile("date_col", "datetime", "object")
        
        auto_tf1 = convert_type_transformation("datetime")
        auto_tf1.origin = "auto_coercion"
        auto_tf2 = convert_type_transformation("integer")
        auto_tf2.origin = "auto_coercion"
        user_tf = Transformation(type="trim", origin="")
        profile.transformations = [auto_tf1, auto_tf2, user_tf]
        dictionary.add_profile(profile)
        
        count = remove_coercion_transformations(dictionary)
        
        assert count == 2
        assert len(profile.transformations) == 1

    def test_noop_when_none_exist(self) -> None:
        """No error when no auto_coercion transformations exist."""
        dictionary = _build_dictionary()
        profile = _build_profile("name_col", "string", "object")
        user_tf = Transformation(type="trim", origin="")
        profile.transformations = [user_tf]
        dictionary.add_profile(profile)
        
        count = remove_coercion_transformations(dictionary)
        
        assert count == 0
        assert len(profile.transformations) == 1

    def test_multiple_columns(self) -> None:
        """Remove works across multiple columns."""
        dictionary = _build_dictionary()
        
        p1 = _build_profile("date_col", "datetime", "object")
        p1.transformations = [convert_type_transformation("datetime")]
        p1.transformations[0].origin = "auto_coercion"
        
        p2 = _build_profile("age_col", "integer", "object")
        p2.transformations = [convert_type_transformation("integer")]
        p2.transformations[0].origin = "auto_coercion"
        
        p3 = _build_profile("name_col", "string", "object")
        p3.transformations = [Transformation(type="trim", origin="")]
        
        dictionary.add_profile(p1)
        dictionary.add_profile(p2)
        dictionary.add_profile(p3)
        
        count = remove_coercion_transformations(dictionary)
        
        assert count == 2
        assert len(dictionary.profiles["date_col"].transformations) == 0
        assert len(dictionary.profiles["age_col"].transformations) == 0
        assert len(dictionary.profiles["name_col"].transformations) == 1


class TestIntegrationPopulateRemovePopulate:
    """Integration tests for the full toggle cycle."""

    def test_toggle_off_then_on_preserves_user_changes(self) -> None:
        """Toggling off then on preserves user transformations."""
        dictionary = _build_dictionary()
        profile = _build_profile("date_col", "datetime", "object")
        user_tf = Transformation(type="trim", origin="")
        profile.transformations = [user_tf]
        dictionary.add_profile(profile)
        
        # Toggle on
        populate_coercion_transformations(dictionary)
        assert len(profile.transformations) == 2
        
        # Toggle off
        remove_coercion_transformations(dictionary)
        assert len(profile.transformations) == 1
        assert profile.transformations[0].type == "trim"
        
        # Toggle on again
        populate_coercion_transformations(dictionary)
        assert len(profile.transformations) == 2
        # User transformation first, auto_coercion last
        assert profile.transformations[0].type == "trim"
        assert profile.transformations[0].origin == ""
        assert profile.transformations[1].type == "convert_type"
        assert profile.transformations[1].origin == "auto_coercion"

    def test_user_deleted_auto_returns_on_repopulate(self) -> None:
        """A user-deleted auto transformation returns on next populate trigger."""
        dictionary = _build_dictionary()
        profile = _build_profile("date_col", "datetime", "object")
        dictionary.add_profile(profile)
        
        # Populate adds auto transformation
        populate_coercion_transformations(dictionary)
        assert len(profile.transformations) == 1
        
        # User deletes the auto transformation
        profile.transformations = []
        
        # Repopulate (e.g., re-upload, or toggle off/on)
        populate_coercion_transformations(dictionary)
        
        # Auto transformation returns
        assert len(profile.transformations) == 1
        assert profile.transformations[0].origin == "auto_coercion"
        assert profile.transformations[0].params["data_type"] == "datetime"


class TestDataDictionaryConfigRoundTrip:
    """Tests for auto_type_coercion in DataDictionaryConfig."""

    def test_auto_type_coercion_in_config(self) -> None:
        """DataDictionaryConfig accepts and stores auto_type_coercion."""
        config = DataDictionaryConfig(auto_type_coercion=True)
        assert config.auto_type_coercion is True
        
        config2 = DataDictionaryConfig(auto_type_coercion=False)
        assert config2.auto_type_coercion is False
        
        # Default
        config3 = DataDictionaryConfig()
        assert config3.auto_type_coercion is False

    def test_config_json_round_trip(self) -> None:
        """auto_type_coercion survives JSON serialization."""
        dictionary = DataDictionary()
        dictionary.add_profile(ColumnProfile(source_name="col", data_type="integer"))
        dictionary.config.auto_type_coercion = True
        
        text = dictionary.to_json()
        restored = DataDictionary.from_json(text)
        
        assert restored.config.auto_type_coercion is True

    def test_old_json_without_key_defaults_to_false(self) -> None:
        """Old JSON without auto_type_coercion key loads with default False."""
        old_json = '{"profiles": {"col": {"source_name": "col", "data_type": "integer"}}, "config": {"remove_duplicates": false, "standardize_column_names": false}}'
        restored = DataDictionary.from_json(old_json)
        assert restored.config.auto_type_coercion is False


class TestTransformationOriginSerialization:
    """Tests for origin field serialization."""

    def test_origin_round_trip_in_json(self) -> None:
        """origin field survives JSON round-trip."""
        dictionary = DataDictionary()
        tf = convert_type_transformation("datetime")
        tf.origin = "auto_coercion"
        dictionary.add_profile(ColumnProfile(
            source_name="col",
            data_type="datetime",
            transformations=[tf],
        ))
        
        text = dictionary.to_json()
        restored = DataDictionary.from_json(text)
        
        restored_tf = restored.get_profile("col").transformations[0]
        assert restored_tf.origin == "auto_coercion"
        assert restored_tf.type == "convert_type"
        assert restored_tf.params["data_type"] == "datetime"

    def test_empty_origin_round_trip(self) -> None:
        """Empty origin (default) survives JSON round-trip."""
        dictionary = DataDictionary()
        tf = Transformation(type="trim")
        dictionary.add_profile(ColumnProfile(
            source_name="col",
            data_type="string",
            transformations=[tf],
        ))
        
        text = dictionary.to_json()
        restored = DataDictionary.from_json(text)
        
        restored_tf = restored.get_profile("col").transformations[0]
        assert restored_tf.origin == ""
