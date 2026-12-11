"""Display-row builders from a cleaning Report."""

from __future__ import annotations

from datacleaner.core.report import Report
from datacleaner.ui.dictionary_views import _format_stat


def column_stats_rows(report: Report) -> list[dict[str, str]]:
    """Render the report's column stats as display rows for the results table."""
    rows: list[dict[str, str]] = []
    for name, stats in report.machine_readable["column_stats"].items():
        row = {
            "Column": name,
            "Rows": str(stats["row_count"]),
            "Distinct": str(stats["distinct_count"]),
            "Type": stats["dtype"],
        }
        if "min_value" in stats and "max_value" in stats:
            row["Range"] = f"{stats['min_value']} – {stats['max_value']}"
        else:
            row["Range"] = ""
        # Add mean, median, mode for numeric columns if present
        row["Mean"] = _format_stat(stats["mean_value"]) if "mean_value" in stats else ""
        row["Median"] = _format_stat(stats["median_value"]) if "median_value" in stats else ""
        row["Mode"] = _format_stat(stats["mode_value"]) if "mode_value" in stats else ""
        rows.append(row)
    return rows


def dropped_rows_detail(report: Report) -> list[dict[str, str]]:
    """Extract dropped rows detail from report, preserving per-step breakdown."""
    rows = []
    for drop in report.machine_readable.get("dropped_rows", []):
        rows.append({
            "Step": drop["step"],
            "Rows Dropped": str(drop["count"]),
            "Indices": ", ".join(map(str, drop["indices"])) if drop["indices"] else "",
        })
    return rows
