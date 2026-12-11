"""Tests for the Transformation / Condition data model (ticket #49)."""

import pytest
from pydantic import ValidationError

from datacleaner.core.data_dictionary import (
    ColumnProfile,
    DataDictionary,
)
from datacleaner.core.transformations import (
    CASE_MODES,
    CONDITION_OPERATORS,
    TRANSFORMATION_TYPES,
    Condition,
    Transformation,
    convert_type_transformation,
    map_values_transformation,
    set_range_transformation,
    validate_values_transformation,
)
from datacleaner.ui.transformation_forms import ACTION_FORMS


class TestCondition:
    @staticmethod
    def _valid_value_for(operator: str) -> object:
        if operator in {"is_null", "is_not_null"}:
            return None
        if operator == "in":
            return ["a", "b"]
        return 0

    def test_accepts_known_operators(self) -> None:
        for op in CONDITION_OPERATORS:
            Condition(operator=op, value=self._valid_value_for(op))

    def test_rejects_unknown_operator(self) -> None:
        with pytest.raises(ValidationError):
            Condition(operator="some_day")

    def test_nullary_operators_take_no_value(self) -> None:
        with pytest.raises(ValidationError):
            Condition(operator="is_null", value="ignored")
        with pytest.raises(ValidationError):
            Condition(operator="is_not_null", value="ignored")
        # No value is accepted.
        assert Condition(operator="is_null").value is None
        assert Condition(operator="is_not_null").value is None

    def test_in_requires_list_value(self) -> None:
        with pytest.raises(ValidationError):
            Condition(operator="in", value="not-a-list")

    def test_in_accepts_list_value(self) -> None:
        cond = Condition(operator="in", value=["a", "b"])
        assert cond.value == ["a", "b"]

    def test_comparison_operator_accepts_scalar_value(self) -> None:
        cond = Condition(operator=">", value=5)
        assert cond.value == 5

    def test_value_required_operators_reject_none(self) -> None:
        for op in ["<", "<=", "==", "!=", "matches_regex"]:
            with pytest.raises(ValidationError):
                Condition(operator=op, value=None)

    def test_comparison_operators_accept_value(self) -> None:
        for op in ["<", "<=", "==", "!=", "matches_regex"]:
            assert Condition(operator=op, value="x").value == "x"


class TestTransformation:
    def test_accepts_known_types(self) -> None:
        for t in TRANSFORMATION_TYPES:
            params: dict[str, object]
            if t == "convert_type":
                params = {"data_type": "integer"}
            elif t == "map_values":
                params = {"mapping": {}}
            elif t == "extract_regex":
                params = {"pattern": "x"}
            elif t == "change_case":
                params = {"mode": "lower"}
            elif t == "regex_replace":
                params = {"pattern": "x"}
            elif t == "fill_null":
                params = {"value": "x"}
            elif t == "set_range":
                params = {"min": 0, "max": 100, "min_policy": "clip", "max_policy": "clip"}
            elif t == "validate_regex":
                params = {"pattern": "x", "on_mismatch": "flag"}
            elif t == "validate_values":
                params = {"allowed": ["a", "b"], "on_mismatch": "flag"}
            else:
                params = {}
            Transformation(type=t, params=params)

    def test_ui_actions_are_exactly_the_action_forms_vocabulary(self) -> None:
        # The UI vocabulary lives in ACTION_FORMS (one row per action); it must
        # stay a subset of the model's validator superset, which also accepts
        # the legacy lowercase/uppercase/extract_regex types.
        assert set(ACTION_FORMS) == {
            "trim",
            "change_case",
            "drop_column",
            "drop_null",
            "fill_null",
            "round",
            "set_range",
            "regex_replace",
            "validate_regex",
            "validate_values",
            "convert_type",
            "map_values",
        }
        assert set(ACTION_FORMS) <= TRANSFORMATION_TYPES

    def test_rejects_unknown_type(self) -> None:
        with pytest.raises(ValidationError):
            Transformation(type="frobnicate")

    def test_defaults_params_to_empty_and_no_condition(self) -> None:
        t = Transformation(type="trim")
        assert t.params == {}
        assert t.conditions == []

    def test_convert_type_requires_data_type_param(self) -> None:
        with pytest.raises(ValidationError):
            Transformation(type="convert_type")

    def test_convert_type_validates_canonical_data_type(self) -> None:
        with pytest.raises(ValidationError):
            Transformation(type="convert_type", params={"data_type": "banana"})

    def test_convert_type_accepts_canonical_data_type(self) -> None:
        t = Transformation(type="convert_type", params={"data_type": "int"})
        assert t.params["data_type"] == "integer"

    def test_map_values_requires_mapping_dict(self) -> None:
        with pytest.raises(ValidationError):
            Transformation(type="map_values", params={"mapping": ["a", "b"]})

    def test_map_values_accepts_mapping(self) -> None:
        t = Transformation(type="map_values", params={"mapping": {"a": "1"}})
        assert t.params["mapping"] == {"a": "1"}

    def test_extract_regex_requires_pattern(self) -> None:
        with pytest.raises(ValidationError):
            Transformation(type="extract_regex", params={})

    def test_change_case_requires_known_mode(self) -> None:
        with pytest.raises(ValidationError):
            Transformation(type="change_case", params={"mode": "weird"})

    def test_change_case_accepts_known_modes(self) -> None:
        for mode in CASE_MODES:
            t = Transformation(type="change_case", params={"mode": mode})
            assert t.params["mode"] == mode

    def test_fill_null_requires_value_when_strategy_is_value(self) -> None:
        with pytest.raises(ValidationError):
            Transformation(type="fill_null", params={"strategy": "value"})

    def test_fill_null_accepts_statistic_strategies(self) -> None:
        for strategy in ("mean", "median", "mode"):
            t = Transformation(type="fill_null", params={"strategy": strategy})
            assert t.params["strategy"] == strategy

    def test_fill_null_rejects_unknown_strategy(self) -> None:
        with pytest.raises(ValidationError):
            Transformation(type="fill_null", params={"strategy": "bogus", "value": 0})

    def test_round_accepts_decimals(self) -> None:
        t = Transformation(type="round", params={"decimals": 2})
        assert t.params["decimals"] == 2

    def test_optional_conditions_are_accepted(self) -> None:
        cond = Condition(operator="is_not_null")
        t = Transformation(type="change_case", params={"mode": "lower"}, conditions=[cond])
        assert t.conditions == [cond]


class TestMapValuesHelper:
    def test_builds_map_values_transformation(self) -> None:
        t = map_values_transformation({"9": None, "999": "missing"})
        assert t.type == "map_values"
        assert t.params == {"mapping": {"9": None, "999": "missing"}}

    def test_builds_with_conditions(self) -> None:
        cond = Condition(operator="is_not_null")
        t = map_values_transformation({"a": "b"}, conditions=[cond])
        assert t.conditions == [cond]


class TestConvertTypeHelper:
    def test_builds_convert_type_transformation(self) -> None:
        t = convert_type_transformation("float")
        assert t.type == "convert_type"
        assert t.params == {"data_type": "float"}

    def test_builds_with_conditions(self) -> None:
        cond = Condition(operator="is_not_null")
        t = convert_type_transformation("integer", conditions=[cond])
        assert t.conditions == [cond]


class TestColumnProfileTransformations:
    def test_holds_ordered_transformations(self) -> None:
        t1 = convert_type_transformation("integer")
        t2 = Transformation(type="trim")
        profile = ColumnProfile(source_name="age", transformations=[t1, t2])
        assert profile.transformations == [t1, t2]

    def test_defaults_to_empty_transformations(self) -> None:
        profile = ColumnProfile(source_name="age")
        assert profile.transformations == []

    def test_has_same_rules_as_considers_transformations(self) -> None:
        base = ColumnProfile(source_name="age", data_type="integer")
        same = ColumnProfile(
            source_name="age",
            data_type="integer",
            transformations=[convert_type_transformation("integer")],
        )
        different = ColumnProfile(
            source_name="age",
            data_type="integer",
            transformations=[convert_type_transformation("float")],
        )
        assert base.has_same_rules_as(same) is False
        assert same.has_same_rules_as(different) is False

    def test_constraints_are_derived_not_stored(self) -> None:
        """The constraints summary is a read-only property over transformations."""
        profile = ColumnProfile(
            source_name="age",
            transformations=[set_range_transformation(minimum=0, maximum=120)],
        )

        assert profile.constraints.min_value == 0
        assert profile.constraints.max_value == 120

        # Adding a rule updates the summary; there is no stored state to drift.
        profile.transformations.append(
            validate_values_transformation(["a"], on_mismatch="flag")
        )
        assert profile.constraints.allowed_values == ["a"]


class TestTransformationOrigin:
    """Tests for the origin field on Transformation (Plan A)."""

    def test_origin_defaults_to_empty_string(self) -> None:
        """User-created transformations have empty origin by default."""
        t = Transformation(type="trim")
        assert t.origin == ""

    def test_origin_can_be_set_explicitly(self) -> None:
        """Transformation can be created with explicit origin."""
        t = Transformation(type="trim", origin="auto_coercion")
        assert t.origin == "auto_coercion"
        
    def test_origin_equality(self) -> None:
        """Transformations with different origins are not equal."""
        t1 = Transformation(type="trim", origin="")
        t2 = Transformation(type="trim", origin="auto_coercion")
        t3 = Transformation(type="trim", origin="")
        assert t1 != t2
        assert t1 == t3
        
    def test_origin_in_asdict(self) -> None:
        """origin field is included in asdict serialization."""
        from dataclasses import asdict
        t = Transformation(type="convert_type", params={"data_type": "integer"}, origin="auto_coercion")
        d = asdict(t)
        assert d["origin"] == "auto_coercion"
        
        # Also test default empty string
        t2 = Transformation(type="trim")
        d2 = asdict(t2)
        assert d2["origin"] == ""


class TestTransformationSerialization:
    def test_round_trip_preserves_transformations(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="age",
                data_type="integer",
                transformations=[
                    convert_type_transformation("integer"),
                    Transformation(type="trim"),
                ],
            )
        )

        restored = DataDictionary.from_json(dictionary.to_json())
        age = restored.get_profile("age")

        assert len(age.transformations) == 2
        assert age.transformations[0].type == "convert_type"
        assert age.transformations[0].params == {"data_type": "integer"}
        assert age.transformations[1].type == "trim"

    def test_round_trip_preserves_condition(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="name",
                data_type="string",
                transformations=[
                    Transformation(
                        type="change_case",
                        params={"mode": "lower"},
                        conditions=[Condition(operator="is_not_null")],
                    )
                ],
            )
        )

        restored = DataDictionary.from_json(dictionary.to_json())
        transform = restored.get_profile("name").transformations[0]

        assert transform.conditions is not None
        assert transform.conditions[0].operator == "is_not_null"

    def test_round_trip_without_transformations_is_empty(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(ColumnProfile(source_name="age", data_type="integer"))

        restored = DataDictionary.from_json(dictionary.to_json())
        assert restored.get_profile("age").transformations == []
