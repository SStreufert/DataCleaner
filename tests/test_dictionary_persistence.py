"""Persistence of transformations (ticket #51).

Guarantees that a DataDictionary serialized with ``to_saved_json`` reloads
identically via ``from_json``: every v1 Transformation type survives (with its
params and Conditions). ``to_saved_json`` is the exact shape the UI writes
when saving a data dictionary (it drops ``unit`` and ``metadata``), so the
round-trip mirrors real persistence.
"""

import json

from datacleaner.core.data_dictionary import (
    ColumnProfile,
    DataDictionary,
)
from datacleaner.core.transformations import (
    Condition,
    Transformation,
    convert_type_transformation,
)


def _all_v1_transformations() -> list[Transformation]:
    """One Transformation per v1 action type, plus gated-condition variants."""
    return [
        convert_type_transformation("integer"),
        Transformation(type="trim"),
        Transformation(type="change_case", params={"mode": "lower"}, conditions=[Condition(operator="is_not_null")]),
        Transformation(type="uppercase"),
        Transformation(type="extract_regex", params={"pattern": r"(\d+)"}),
        Transformation(type="map_values", params={"mapping": {"a": "1", "b": "2"}}),
        Transformation(type="fill_null", params={"value": "MISSING"}),
        Transformation(type="round", params={"decimals": 2}),
        Transformation(type="set_range", params={"min": 0, "max": 100, "min_policy": "clip", "max_policy": "clip"}),
        # Gated variant exercising a list-valued Condition.
        Transformation(type="change_case", params={"mode": "lower"}, conditions=[Condition(operator="in", value=["x", "y"])]),
    ]


def _build_dictionary() -> DataDictionary:
    dictionary = DataDictionary()
    dictionary.add_profile(
        ColumnProfile(
            source_name="all_actions",
            standardized_name="all_actions",
            description="column exercising every v1 action type",
            data_type="string",
            transformations=_all_v1_transformations(),
        )
    )
    # A column with no transformations must round-trip to an empty list.
    dictionary.add_profile(
        ColumnProfile(source_name="plain", data_type="integer", transformations=[])
    )
    return dictionary


def _round_trip(dictionary: DataDictionary) -> DataDictionary:
    """Serialize in the saved-file shape, then deserialize."""
    return DataDictionary.from_json(dictionary.to_saved_json())


def _find(transformation: list[Transformation], type_: str, condition_operator: str | None = None) -> Transformation:
    for t in transformation:
        if t.type != type_:
            continue
        if condition_operator is None and not t.conditions:
            return t
        if condition_operator is not None and t.conditions and t.conditions[0].operator == condition_operator:
            return t
    raise AssertionError(f"no transformation of type {type_!r} (condition={condition_operator!r})")


class TestToJsonEmitsModel:
    def test_to_json_emits_transformations(self) -> None:
        text = _build_dictionary().to_saved_json()
        profile = json.loads(text)["profiles"]["all_actions"]
        assert "transformations" in profile
        assert len(profile["transformations"]) == len(_all_v1_transformations())

    def test_to_json_injects_derived_constraints(self) -> None:
        text = _build_dictionary().to_saved_json()
        constraints = json.loads(text)["profiles"]["all_actions"]["constraints"]
        # The derived summary mirrors the set_range transformation; only set
        # kinds appear with values.
        assert constraints["min_value"] == 0
        assert constraints["max_value"] == 100
        assert constraints["regex"] is None
        assert constraints["allowed_values"] is None

    def test_convert_type_absent_from_profile_on_both_sides(self) -> None:
        # convert_type lives in the transformations list, never as a profile key.
        original = _build_dictionary()
        text = original.to_saved_json()
        assert "convert_type" not in json.loads(text)["profiles"]["all_actions"]

        # And it must stay absent after a round-trip through from_json.
        restored = _round_trip(original)
        re_emitted = restored.to_saved_json()
        assert "convert_type" not in json.loads(re_emitted)["profiles"]["all_actions"]


class TestAllV1ActionTypesRoundTrip:
    def test_round_trip_is_identical(self) -> None:
        original = _build_dictionary()
        restored = _round_trip(original)

        # Full-object identity: nothing outside the excluded unit/metadata drifted.
        assert restored == original
        # And the project's rule-equality agrees.
        assert restored.get_profile("all_actions").has_same_rules_as(
            original.get_profile("all_actions")
        )

    def test_round_trip_preserves_params_and_conditions(self) -> None:
        restored = _round_trip(_build_dictionary())
        transformations = restored.get_profile("all_actions").transformations

        # convert_type canonicalizes its data_type param.
        assert _find(transformations, "convert_type").params == {"data_type": "integer"}
        # regex pattern with backslashes survives JSON escaping.
        assert _find(transformations, "extract_regex").params == {"pattern": r"(\d+)"}
        # map_values mapping dict survives.
        assert _find(transformations, "map_values").params == {"mapping": {"a": "1", "b": "2"}}
        # gated conditions survive, including the list-valued Condition.
        assert _find(
            transformations, "change_case", condition_operator="is_not_null"
        ).conditions == [Condition(operator="is_not_null")]
        assert _find(
            transformations, "change_case", condition_operator="in"
        ).conditions == [Condition(operator="in", value=["x", "y"])]

    def test_round_trip_rederives_constraints(self) -> None:
        restored = _round_trip(_build_dictionary())
        constraints = restored.get_profile("all_actions").constraints
        # Constraints re-derive from the restored set_range transformation.
        assert constraints.min_value == 0
        assert constraints.max_value == 100
        assert constraints.regex is None
        assert constraints.allowed_values is None

    def test_round_trip_preserves_empty_transformations(self) -> None:
        restored = _round_trip(_build_dictionary())
        assert restored.get_profile("plain").transformations == []
