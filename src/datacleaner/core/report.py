"""Report generator for the DataCleaner pipeline."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from datacleaner.core.data_dictionary import DataDictionary
from datacleaner.core.run_stats import RunStats

__all__ = ["Report"]


class _NumpyEncoder(json.JSONEncoder):
    """JSON encoder that converts numpy types to native Python types."""

    def default(self, obj: Any) -> Any:
        """Convert numpy scalars/arrays and pandas timestamps to JSON-safe natives."""
        if isinstance(obj, (np.integer, np.floating)):
            return obj.item()
        if isinstance(obj, np.ndarray):
            return obj.tolist()
        if isinstance(obj, pd.Timestamp):
            return obj.isoformat()
        return super().default(obj)


@dataclass
class Report:
    """Dual-format report: human-readable text and machine-readable JSON."""

    human_readable: str
    machine_readable: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def generate(
        cls,
        cleaned: pd.DataFrame,
        dictionary: DataDictionary,
        stats: RunStats,
        metadata: Mapping[str, Any] | None = None,
    ) -> "Report":
        """Generate a report from the cleaned data, dictionary, and run statistics.

        Args:
            cleaned: The cleaned DataFrame output from the pipeline.
            dictionary: The DataDictionary with column profiles and metadata.
            stats: The run's statistics (``core.run_stats.RunStats``), built
                once from the run's audit trail, applied steps, and
                dictionary. Carries the rule violations, the dropped rows,
                and the applied step names.
            metadata: Optional run provenance (source file, run timestamp,
                input/output data dictionary file names) written as the first
                "metadata" section of the machine-readable payload.
        Returns:
            A Report with human_readable text and machine_readable JSON.
        """
        # The applied steps, with the run's own labels (TransformationStep
        # renders as "drop_missing_values" when it dropped null columns;
        # a no-op edit_descriptions step is omitted).
        transformations = list(stats.applied_step_names)

        # Rule violations come from the run statistics (extracted there from
        # the audit trail's validate_values / validate_regex entries).
        warnings = [
            {"column": v.column, "value": v.value, "constraint": v.constraint}
            for v in stats.violations
        ]

        # Dropped rows grouped by the step that performed the drop.
        dropped_rows = [
            {"step": d.step, "count": d.count, "indices": list(d.indices)}
            for d in stats.drops_by_step
        ]

        # Compute column statistics
        column_stats = {}
        for column in cleaned.columns:
            series = cleaned[column]
            col_stats = {
                "row_count": len(series),
                "distinct_count": int(series.nunique()),
                "dtype": str(series.dtype),
            }
            # Add min/max/mean/median/mode for numeric columns
            if pd.api.types.is_numeric_dtype(series):
                non_null = series.dropna()
                if not non_null.empty:
                    col_stats["min_value"] = float(non_null.min())
                    col_stats["max_value"] = float(non_null.max())
                    col_stats["mean_value"] = float(non_null.mean())
                    col_stats["median_value"] = float(non_null.median())
                    modes = non_null.mode()
                    if not modes.empty:
                        col_stats["mode_value"] = float(modes.iloc[0])
            column_stats[column] = col_stats

        machine_readable = {
            "transformations": transformations,
            "column_stats": column_stats,
            "warnings": warnings,
            "dropped_rows": dropped_rows,
        }

        # Run provenance goes first so exported files open with a Metadata section.
        if metadata is not None:
            machine_readable = {"metadata": metadata, **machine_readable}

        # Generate human-readable text from the same data
        human_readable = cls._render_human_readable(
            cleaned=cleaned,
            dictionary=dictionary,
            machine_readable=machine_readable,
            input_rows=stats.input_rows,
        )

        return cls(human_readable=human_readable, machine_readable=machine_readable)

    @staticmethod
    def _render_human_readable(
        cleaned: pd.DataFrame,
        dictionary: DataDictionary,
        machine_readable: dict[str, Any],
        input_rows: int = 0,
    ) -> str:
        """Render a human-readable report from the machine-readable data."""
        lines = []
        lines.append("DataCleaner Report")
        lines.append("=" * 50)
        lines.append("")

        # Summary
        lines.append(f"Input rows: {input_rows}")
        lines.append(f"Input columns profiled: {sum(1 for _ in dictionary.profiles)}")
        lines.append(f"Output rows: {len(cleaned)}")
        lines.append(f"Output columns: {len(cleaned.columns)}")
        lines.append("")

        # Transformations
        lines.append("Transformations Applied:")
        lines.append("-" * 30)
        for step_name in machine_readable["transformations"]:
            lines.append(f"  • {step_name}")
        lines.append("")

        # Column Statistics
        lines.append("Column Statistics:")
        lines.append("-" * 30)
        for col_name, stats in machine_readable["column_stats"].items():
            lines.append(f"  {col_name}:")
            lines.append(f"    Rows: {stats['row_count']}")
            lines.append(f"    Distinct: {stats['distinct_count']}")
            lines.append(f"    Type: {stats['dtype']}")
            if "min_value" in stats:
                lines.append(f"    Range: {stats['min_value']} – {stats['max_value']}")
        lines.append("")

        # Warnings
        warnings = machine_readable["warnings"]
        if warnings:
            lines.append("Warnings (Constraint Violations):")
            lines.append("-" * 30)
            for warning in warnings:
                lines.append(
                    f"  • Column '{warning['column']}': value {warning['value']!r} "
                    f"violates {warning['constraint']}"
                )
        # Dropped Rows
        dropped_rows = machine_readable.get("dropped_rows", [])
        if dropped_rows:
            lines.append("Dropped Rows:")
            lines.append("-" * 30)
            for drop in dropped_rows:
                lines.append(f"  Step: {drop['step']}")
                lines.append(f"    Count: {drop['count']}")
                if drop['indices']:
                    lines.append(f"    Indices: {', '.join(map(str, drop['indices']))}")
                lines.append("")
        else:
            lines.append("Dropped Rows: None")
        lines.append("")

        return "\n".join(lines)

    def to_json(self) -> str:
        """Serialize the machine-readable report to JSON."""
        return json.dumps(self.machine_readable, indent=2, cls=_NumpyEncoder)