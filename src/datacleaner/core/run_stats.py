"""Run statistics: what did one cleaning run change?

Built once per run from the run's audit trail, the applied steps, and the
data dictionary. This is the only module outside ``core/steps.py`` that reads
audit entry fields, so the audit schema is known in one place. The Report and
the UI read typed values from here instead of re-deriving them from raw
entries and string conventions.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from datacleaner.core.data_dictionary import DataDictionary
from datacleaner.core.steps import AuditTrail


@dataclass(frozen=True)
class Violation:
    """One validate_* rule violation, shaped for the report's warnings."""

    column: str
    value: Any
    constraint: str  # "validate_values" | "validate_regex"


@dataclass(frozen=True)
class ColumnImpact:
    """Per-column counts of dropped and transformed rows."""

    dropped: int = 0
    transformed: int = 0


@dataclass(frozen=True)
class ColumnRename:
    """A column's source name and the standardized name it became."""

    source: str
    standardized: str


@dataclass(frozen=True)
class StepDrops:
    """Rows removed by one step, with their input row indices."""

    step: str
    indices: tuple[int, ...]

    @property
    def count(self) -> int:
        return len(self.indices)


@dataclass(frozen=True)
class RunStats:
    """What one cleaning run changed, computed once from the run's records."""

    input_rows: int
    applied_step_names: tuple[str, ...]  # the report's "transformations" list
    violations: tuple[Violation, ...]
    drops_by_step: tuple[StepDrops, ...]
    impact: Mapping[str, ColumnImpact]  # per source column
    row_drops: ColumnImpact  # drops not tied to one column (e.g. duplicates)
    total_rows_dropped: int
    total_rows_transformed: int
    renames: tuple[ColumnRename, ...]
    columns_type_converted: tuple[str, ...]
    columns_transformed: tuple[str, ...]  # output-side names, survivor-based
    columns_with_violations: tuple[str, ...]
    transformations_applied: Mapping[str, tuple[str, ...]]  # source column -> types
    transformations_configured: Mapping[str, tuple[str, ...]]  # source column -> types
    columns_modified: int  # renamed ∪ transformed source columns

    @classmethod
    def from_run(
        cls,
        audit: AuditTrail,
        applied_steps: list[dict[str, Any]],
        dictionary: DataDictionary,
        *,
        input_columns: list[str],
        input_rows: int,
        output_columns: list[str],
    ) -> RunStats:
        """Compute the run's statistics from its records.

        Args:
            audit: The run's audit trail (verbose or aggregated; only the
                per-cell ``entries`` are read).
            applied_steps: The pipeline's applied-step records, each with a
                ``step`` name and ``params``.
            dictionary: The DataDictionary the run was driven by.
            input_columns: The input frame's column names (source names).
            input_rows: The input frame's row count.
            output_columns: The cleaned frame's column names.
        """
        entries = audit["entries"]

        # Rule violations (validate_* flag/drop policies). Audit entries carry
        # the dictionary's source column names; the report describes the
        # cleaned output, so violations are reported under the standardized
        # (output) name, mapped via the audit trail's own ``renamed`` entries.
        renamed_to: dict[str, str] = {}
        for entry in entries:
            if entry.get("action") == "renamed" and entry.get("new_value"):
                renamed_to[entry.get("column", "")] = entry["new_value"]

        violations: list[Violation] = []
        for entry in entries:
            tf_type = entry.get("transformation")
            if tf_type not in ("validate_values", "validate_regex"):
                continue
            if entry.get("action") not in ("transformed", "dropped"):
                continue
            column = entry.get("column", "")
            violations.append(
                Violation(
                    column=renamed_to.get(column, column),
                    value=entry.get("original_value"),
                    constraint=tf_type,
                )
            )

        # Per-column impact: dropped/transformed counts keyed by source
        # column. Row-level drops (e.g. duplicates) are not tied to one
        # column and land in ``row_drops`` instead.
        dropped_by_col: dict[str, int] = {col: 0 for col in input_columns}
        transformed_by_col: dict[str, int] = {col: 0 for col in input_columns}
        row_dropped = 0
        for entry in entries:
            col = entry["column"]
            action = entry["action"]
            if action == "dropped":
                if col in dropped_by_col:
                    dropped_by_col[col] += 1
                else:
                    row_dropped += 1
            elif action == "transformed" and col in dropped_by_col:
                transformed_by_col[col] += 1
        impact = {
            col: ColumnImpact(
                dropped=dropped_by_col[col], transformed=transformed_by_col[col]
            )
            for col in input_columns
        }

        # Total rows dropped: every row the audit trail recorded as removed.
        # The audit trail is the single channel for row drops, so this covers
        # every step (drop_null, drop policies, deduplication) without reading
        # step params.
        dropped_indices = {
            entry["input_row_index"]
            for entry in entries
            if entry["action"] == "dropped"
        }

        # Total rows transformed: unique rows with any "transformed" action
        # that survive in the output. A row can be transformed and then
        # dropped by a later drop-policy pass (violation markers are audited
        # as "transformed" before the row is dropped), so dropped rows are
        # excluded — the count can never exceed the net row count. Likewise,
        # a column counts as transformed only when at least one surviving row
        # was transformed in it.
        transformed_indices: set[int] = set()
        columns_type_converted: set[str] = set()
        transformed_columns: set[str] = set()
        transformations_applied: dict[str, set[str]] = {}
        for entry in entries:
            if entry["action"] != "transformed":
                continue
            if entry["column"]:
                tf_type = entry.get("transformation")
                if tf_type:
                    # Recorded for every column, including dropped ones, so
                    # the column panels can still mark transformations as
                    # applied.
                    transformations_applied.setdefault(entry["column"], set()).add(tf_type)
                # Type conversions are identified by the entry's transformation
                # identity — not by parsing the free-text reason.
                if tf_type == "convert_type":
                    columns_type_converted.add(entry["column"])
            if entry["input_row_index"] >= 0:  # Skip header-level changes (e.g., column drops)
                if entry["input_row_index"] in dropped_indices:
                    continue  # transformed, then dropped — not part of the output
                transformed_indices.add(entry["input_row_index"])
                if entry["column"]:
                    transformed_columns.add(entry["column"])

        # Dropped columns (drop_column) are absent from the output and must
        # not count as modified columns. Audit entries (and thus
        # transformed_columns) carry source column names; the output frame
        # carries standardized names when the StandardizedColumnName step ran,
        # so map source -> standardized for the membership test and report
        # the output-side name.
        def _output_name(col: str) -> str:
            profile = dictionary.profiles.get(col)
            if profile and profile.standardized_name:
                return profile.standardized_name
            return col

        output_set = set(output_columns)
        columns_transformed = sorted(
            _output_name(col)
            for col in transformed_columns
            if _output_name(col) in output_set
        )

        # Transformations configured (from dictionary profiles) - includes
        # those with 0 violations.
        transformations_configured: dict[str, set[str]] = {}
        for source_name in input_columns:
            profile = dictionary.profiles.get(source_name)
            if profile and profile.transformations:
                for tf in profile.transformations:
                    transformations_configured.setdefault(source_name, set()).add(tf.type)

        # Columns renamed: use the DataDictionary to map source names to
        # standardized names, counting only renames that reached the output.
        renames: list[ColumnRename] = []
        for source_name in input_columns:
            profile = dictionary.profiles.get(source_name)
            if (
                profile
                and profile.standardized_name
                and profile.standardized_name != source_name
                and profile.standardized_name in output_set
            ):
                renames.append(ColumnRename(source_name, profile.standardized_name))

        # The app's "Columns transformed" metric: source columns that were
        # renamed or transformed (union, so a renamed-and-transformed column
        # counts once).
        std_to_source = {
            p.standardized_name: s
            for s, p in dictionary.profiles.items()
            if p.standardized_name
        }
        transformed_sources = {
            std_to_source.get(out_col, out_col) for out_col in columns_transformed
        }
        columns_modified = len({r.source for r in renames} | transformed_sources)

        # Dropped rows grouped by the step that performed the drop.
        indices_by_step: dict[str, list[int]] = {}
        for entry in entries:
            if entry.get("action") == "dropped":
                indices_by_step.setdefault(entry.get("step", ""), []).append(
                    entry["input_row_index"]
                )
        drops_by_step = tuple(
            StepDrops(step=step, indices=tuple(indices))
            for step, indices in indices_by_step.items()
        )

        # The report's transformations list, from the applied steps.
        applied_step_names: list[str] = []
        for step in applied_steps:
            step_name = step.get("step", "")
            params = step.get("params", {})
            if step_name == "apply_transformations" and "drop_null_columns" in params:
                applied_step_names.append("drop_missing_values")
            elif step_name == "edit_descriptions" and not params.get("description_edits"):
                # Nothing changed: the report only indicates edits that happened.
                continue
            else:
                applied_step_names.append(step_name)

        return cls(
            input_rows=input_rows,
            applied_step_names=tuple(applied_step_names),
            violations=tuple(violations),
            drops_by_step=drops_by_step,
            impact=impact,
            row_drops=ColumnImpact(dropped=row_dropped),
            total_rows_dropped=len(dropped_indices),
            total_rows_transformed=len(transformed_indices),
            renames=tuple(renames),
            columns_type_converted=tuple(sorted(columns_type_converted)),
            columns_transformed=tuple(columns_transformed),
            columns_with_violations=tuple(sorted({v.column for v in violations})),
            transformations_applied={
                col: tuple(sorted(types))
                for col, types in transformations_applied.items()
            },
            transformations_configured={
                col: tuple(sorted(types))
                for col, types in transformations_configured.items()
            },
            columns_modified=columns_modified,
        )

    @classmethod
    def empty(cls) -> RunStats:
        """Zero statistics, for a degenerate report where no steps ran."""
        return cls(
            input_rows=0,
            applied_step_names=(),
            violations=(),
            drops_by_step=(),
            impact={},
            row_drops=ColumnImpact(),
            total_rows_dropped=0,
            total_rows_transformed=0,
            renames=(),
            columns_type_converted=(),
            columns_transformed=(),
            columns_with_violations=(),
            transformations_applied={},
            transformations_configured={},
            columns_modified=0,
        )
