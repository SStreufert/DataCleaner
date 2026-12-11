"""RunStats: run statistics computed once, from audit-entry fixtures.

``RunStats.from_run`` is the single reader of the audit trail's entry schema.
These tests feed it hand-written audit entries — no pipelines, no DataFrames —
and pin the numbers the Report and the UI display.
"""

from __future__ import annotations

from typing import Any, cast

from datacleaner.core.data_dictionary import (
    ColumnConstraints,
    ColumnMetadata,
    ColumnProfile,
    DataDictionary,
    Transformation,
)
from datacleaner.core.run_stats import ColumnImpact, ColumnRename, RunStats, Violation
from datacleaner.core.steps import AuditTrail, AuditTrailRow


def _entry(**overrides: Any) -> AuditTrailRow:
    """One audit entry with sensible defaults; override any field."""
    entry: dict[str, Any] = {
        "input_row_index": 0,
        "step": "apply_transformations",
        "action": "transformed",
        "column": "age",
        "original_value": None,
        "new_value": None,
        "reason": "",
        "transformation": None,
    }
    entry.update(overrides)
    return cast(AuditTrailRow, entry)


def _profile(name: str, transformations: list[Transformation] | None = None) -> ColumnProfile:
    """Build a ColumnProfile with sensible defaults for testing."""
    return ColumnProfile(
        source_name=name,
        data_type="string",
        source_data_type="",
        constraints=ColumnConstraints(),
        transformations=transformations or [],
        metadata=ColumnMetadata(data_type="string"),
    )


def _stats(
    entries: list[AuditTrailRow] | None = None,
    dictionary: DataDictionary | None = None,
    *,
    input_columns: list[str] | None = None,
    output_columns: list[str] | None = None,
    input_rows: int = 3,
    applied_steps: list[dict[str, Any]] | None = None,
) -> RunStats:
    """Build RunStats from an audit-entry fixture (no frames, no pipeline)."""
    columns = input_columns if input_columns is not None else ["age", "status"]
    return RunStats.from_run(
        cast(AuditTrail, {"entries": entries or []}),
        applied_steps or [],
        dictionary if dictionary is not None else DataDictionary(),
        input_columns=columns,
        input_rows=input_rows,
        output_columns=(
            output_columns if output_columns is not None else list(columns)
        ),
    )


class TestViolations:
    def test_flag_and_drop_policies_both_surface(self) -> None:
        entries = [
            _entry(
                input_row_index=0,
                column="status",
                original_value="bogus",
                transformation="validate_values",
            ),
            _entry(
                input_row_index=2,
                column="status",
                action="dropped",
                original_value="junk",
                transformation="validate_values",
            ),
            # Not a validate_* rule: never a violation.
            _entry(input_row_index=1, column="status", original_value="ACTIVE", transformation="lowercase"),
        ]

        stats = _stats(entries)

        assert stats.violations == (
            Violation(column="status", value="bogus", constraint="validate_values"),
            Violation(column="status", value="junk", constraint="validate_values"),
        )
        assert stats.columns_with_violations == ("status",)

    def test_reported_under_standardized_names_via_renamed_entries(self) -> None:
        entries = [
            _entry(
                input_row_index=-1,
                action="renamed",
                column="Status",
                original_value="Status",
                new_value="status",
            ),
            _entry(
                input_row_index=0,
                column="Status",
                original_value="bogus",
                transformation="validate_regex",
            ),
        ]

        stats = _stats(entries)

        assert stats.violations == (
            Violation(column="status", value="bogus", constraint="validate_regex"),
        )


class TestImpact:
    def test_keyed_by_source_column_row_level_drops_separate(self) -> None:
        entries = [
            _entry(input_row_index=0, column="age", transformation="trim"),
            _entry(
                input_row_index=1,
                column="age",
                action="dropped",
                transformation="drop_null",
            ),
            # Duplicate removal: column is empty -> row-level drop.
            _entry(
                input_row_index=2,
                column="",
                action="dropped",
                step="drop_duplicates",
                reason="Duplicate row",
            ),
        ]

        stats = _stats(entries)

        assert stats.impact["age"] == ColumnImpact(dropped=1, transformed=1)
        assert stats.impact["status"] == ColumnImpact()
        assert stats.row_drops.dropped == 1
        assert stats.total_rows_dropped == 2  # unique input row indices {1, 2}

    def test_no_row_level_drops(self) -> None:
        stats = _stats([_entry(input_row_index=0, column="age", transformation="trim")])

        assert stats.row_drops == ColumnImpact()


class TestSummaryCounts:
    def test_transformed_then_dropped_rows_are_excluded(self) -> None:
        entries = [
            # Every row transformed by convert_type...
            _entry(input_row_index=0, column="amount", transformation="convert_type"),
            _entry(input_row_index=1, column="amount", transformation="convert_type"),
            _entry(input_row_index=2, column="amount", transformation="convert_type"),
            # ...then row 1 dropped by a later drop-policy pass.
            _entry(
                input_row_index=1,
                column="amount",
                action="dropped",
                transformation="validate_values",
            ),
            # A dropped column's header-level entry.
            _entry(
                input_row_index=-1,
                column="junk",
                action="transformed",
                transformation="drop_column",
            ),
        ]
        dictionary = DataDictionary()
        dictionary.add_profile(_profile("amount"))
        dictionary.add_profile(_profile("junk"))

        stats = _stats(
            entries,
            dictionary,
            input_columns=["amount", "junk"],
            output_columns=["amount"],  # junk dropped, row 1 gone
        )

        assert stats.total_rows_dropped == 1
        assert stats.total_rows_transformed == 2  # transformed-then-dropped row excluded
        assert stats.columns_transformed == ("amount",)  # dropped column excluded
        assert stats.columns_modified == 1
        # The panels still see drop_column as applied for the dropped column.
        assert stats.transformations_applied["junk"] == ("drop_column",)

    def test_header_level_entries_never_count_as_rows(self) -> None:
        entries = [
            _entry(
                input_row_index=-1,
                column="age",
                action="transformed",
                transformation="convert_type",
            ),
        ]

        stats = _stats(entries)

        assert stats.total_rows_transformed == 0
        assert stats.total_rows_dropped == 0

    def test_type_conversions_detected_by_identity_not_reason_text(self) -> None:
        entries = [
            _entry(
                input_row_index=0,
                column="age",
                reason="Converted to float",
                transformation="convert_type",
            ),
            # The fill_null statistic promotion's reason text never contained
            # the word "Converted"; the transformation identity catches it.
            _entry(
                input_row_index=-1,
                column="n",
                action="transformed",
                reason="Column type promoted from int64 to float64 due to fractional mean",
                transformation="convert_type",
            ),
            # A changed cell without a conversion identity: not counted.
            _entry(input_row_index=1, column="age", reason="Applied trim", transformation="trim"),
        ]

        stats = _stats(entries)

        assert stats.columns_type_converted == ("age", "n")

    def test_configured_transformations_from_dictionary(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(_profile("age", [Transformation(type="trim", params={})]))

        stats = _stats([], dictionary)

        assert stats.transformations_configured == {"age": ("trim",)}
        assert stats.transformations_applied == {}


class TestRenames:
    def test_pairs_only_when_standardized_name_reached_output(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(_profile("age"))
        dictionary.profiles["age"].standardized_name = "years"
        dictionary.add_profile(_profile("status"))
        dictionary.profiles["status"].standardized_name = "status"  # unchanged
        dictionary.add_profile(_profile("ghost"))
        dictionary.profiles["ghost"].standardized_name = "vanished"  # not in output

        stats = _stats(
            [],
            dictionary,
            input_columns=["age", "status", "ghost"],
            output_columns=["years", "status"],
        )

        assert stats.renames == (ColumnRename(source="age", standardized="years"),)


class TestColumnsModified:
    def test_renamed_and_transformed_sources_count_once(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(_profile("age"))
        dictionary.profiles["age"].standardized_name = "years"
        dictionary.add_profile(_profile("status"))
        entries = [
            _entry(input_row_index=0, column="status", transformation="trim"),
        ]

        stats = _stats(entries, dictionary, output_columns=["years", "status"])

        assert stats.columns_modified == 2  # age (renamed) + status (transformed)

        # The same column renamed *and* transformed still counts once.
        entries.append(_entry(input_row_index=0, column="age", transformation="trim"))
        stats = _stats(entries, dictionary, output_columns=["years", "status"])

        assert stats.columns_modified == 2


class TestAppliedStepNames:
    def test_drop_null_columns_renders_as_drop_missing_values(self) -> None:
        applied_steps = [
            {"step": "standardize_column_names", "params": {}},
            {"step": "apply_transformations", "params": {"drop_null_columns": ["age"]}},
            {"step": "drop_duplicates", "params": {}},
        ]

        stats = _stats(applied_steps=applied_steps)

        assert stats.applied_step_names == (
            "standardize_column_names",
            "drop_missing_values",
            "drop_duplicates",
        )

    def test_no_op_edit_descriptions_is_omitted(self) -> None:
        no_edits = [{"step": "edit_descriptions", "params": {"description_edits": []}}]
        with_edits = [
            {
                "step": "edit_descriptions",
                "params": {"description_edits": [{"column": "age", "original": "", "new": "x"}]},
            }
        ]

        assert _stats(applied_steps=no_edits).applied_step_names == ()
        assert _stats(applied_steps=with_edits).applied_step_names == ("edit_descriptions",)


class TestDropsByStep:
    def test_grouped_by_step_with_indices(self) -> None:
        entries = [
            _entry(input_row_index=5, column="", action="dropped", step="drop_duplicates"),
            _entry(input_row_index=9, column="", action="dropped", step="drop_duplicates"),
            _entry(input_row_index=1, column="age", action="dropped", step="apply_transformations"),
        ]

        stats = _stats(entries)

        assert len(stats.drops_by_step) == 2
        assert stats.drops_by_step[0].step == "drop_duplicates"
        assert stats.drops_by_step[0].count == 2
        assert stats.drops_by_step[0].indices == (5, 9)
        assert stats.drops_by_step[1].step == "apply_transformations"
        assert stats.drops_by_step[1].indices == (1,)


class TestEmpty:
    def test_empty_is_all_zeros(self) -> None:
        stats = RunStats.empty()

        assert stats.input_rows == 0
        assert stats.applied_step_names == ()
        assert stats.violations == ()
        assert stats.drops_by_step == ()
        assert stats.impact == {}
        assert stats.row_drops == ColumnImpact()
        assert stats.total_rows_dropped == 0
        assert stats.total_rows_transformed == 0
        assert stats.renames == ()
        assert stats.columns_type_converted == ()
        assert stats.columns_transformed == ()
        assert stats.columns_with_violations == ()
        assert stats.transformations_applied == {}
        assert stats.transformations_configured == {}
        assert stats.columns_modified == 0
