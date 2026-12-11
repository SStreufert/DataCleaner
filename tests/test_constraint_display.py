"""Tests for constraint display: only derived constraints are reported.

The dictionary must not present observed data statistics as constraints. A
min/max value is reported only when a ``set_range`` transformation specifies
it; regex/allowed-values mirror the matching validate transformations. The
summary is always derived from the profile's transformations (see
``derive_constraints``), never stored.
"""

from datacleaner.core.data_dictionary import (
    ColumnProfile,
    DataDictionary,
    derive_constraints,
)
from datacleaner.core.transformations import (
    convert_type_transformation,
    set_range_transformation,
    validate_regex_transformation,
    validate_values_transformation,
)
from datacleaner.ui.dictionary_views import (
    format_constraints,
    profile_rows,
)


class TestDeriveConstraints:
    def test_no_transformations_yields_empty_summary(self) -> None:
        constraints = derive_constraints([])

        assert constraints.min_value is None
        assert constraints.max_value is None
        assert constraints.regex is None
        assert constraints.allowed_values is None

    def test_reads_min_and_max_params_from_set_range(self) -> None:
        tf = set_range_transformation(minimum=0, maximum=120)

        constraints = derive_constraints([tf])

        assert (constraints.min_value, constraints.max_value) == (0, 120)

    def test_last_set_range_wins_per_side(self) -> None:
        first = set_range_transformation(minimum=0, maximum=100)
        second = set_range_transformation(maximum=120)

        constraints = derive_constraints([first, second])

        assert (constraints.min_value, constraints.max_value) == (0, 120)

    def test_unbounded_side_stays_none(self) -> None:
        tf = set_range_transformation(minimum=0)

        constraints = derive_constraints([tf])

        assert constraints.min_value == 0
        assert constraints.max_value is None

    def test_non_set_range_transformations_are_ignored(self) -> None:
        tf = convert_type_transformation("integer")

        constraints = derive_constraints([tf])

        assert constraints.min_value is None
        assert constraints.max_value is None

    def test_datetime_string_bounds_kept_as_strings(self) -> None:
        tf = set_range_transformation(minimum="2022-01-01", maximum="2024-12-31")

        constraints = derive_constraints([tf])

        assert constraints.min_value == "2022-01-01"
        assert constraints.max_value == "2024-12-31"

    def test_validate_regex_and_values_are_mirrored(self) -> None:
        tfs = [
            validate_regex_transformation(r"^\d+$", on_mismatch="flag"),
            validate_values_transformation(["a", "b"], on_mismatch="flag"),
        ]

        constraints = derive_constraints(tfs)

        assert constraints.regex == r"^\d+$"
        assert constraints.allowed_values == ["a", "b"]

    def test_last_validate_wins_per_kind(self) -> None:
        tfs = [
            validate_values_transformation(["a"], on_mismatch="flag"),
            validate_values_transformation(["a", "b"], on_mismatch="flag"),
        ]

        constraints = derive_constraints(tfs)

        assert constraints.allowed_values == ["a", "b"]


class TestFormatConstraints:
    def test_derived_bounds_displayed_compactly(self) -> None:
        constraints = derive_constraints([set_range_transformation(minimum=0.0, maximum=4.0)])

        assert format_constraints(constraints) == "[0.0, 4.0]"

    def test_no_constraints_shows_none(self) -> None:
        assert format_constraints(derive_constraints([])) == "none"

    def test_single_sided_bound(self) -> None:
        constraints = derive_constraints([set_range_transformation(minimum=0.0)])

        assert format_constraints(constraints) == "min 0.0"

    def test_datetime_string_bounds_displayed(self) -> None:
        constraints = derive_constraints(
            [set_range_transformation(minimum="2022-01-01", maximum="2024-12-31")]
        )

        assert format_constraints(constraints) == "[2022-01-01, 2024-12-31]"

    def test_regex_and_allowed_values_displayed(self) -> None:
        constraints = derive_constraints(
            [
                validate_regex_transformation(r"^\d+$", on_mismatch="flag"),
                validate_values_transformation(["a", "b"], on_mismatch="flag"),
            ]
        )

        assert (
            format_constraints(constraints)
            == "regex: ^\\d+$; allowed: a, b"
        )


class TestProfileRowsConstraints:
    def test_profiled_column_without_rules_shows_none(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(ColumnProfile(source_name="Age", data_type="integer"))

        row = profile_rows(dictionary)[0]

        assert row["Constraints"] == "none"

    def test_set_range_bounds_shown_in_constraints_column(self) -> None:
        dictionary = DataDictionary()
        profile = ColumnProfile(source_name="Age", data_type="integer")
        profile.transformations.append(
            set_range_transformation(minimum=0, maximum=120)
        )
        dictionary.add_profile(profile)

        row = profile_rows(dictionary)[0]

        assert row["Constraints"] == "[0, 120]"
