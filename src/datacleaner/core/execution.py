"""Engine adapter and audit recorder protocols.

These Protocols are the extension seams of the pipeline: an alternative
processing engine (e.g. DuckDB) implements :class:`EngineAdapter`, and any
audit destination implements :class:`AuditRecorder`. The pipeline holds the
chosen engine and hands it to every step's ``apply`` call; there is no
module-level adapter instance.
"""

from __future__ import annotations

from typing import Any, Protocol

import pandas as pd


# EngineAdapter protocol for abstracting pandas/engine operations.
class EngineAdapter(Protocol):
    """Engine-agnostic primitives the cleaning steps are written against."""

    def is_missing(self, series: pd.Series) -> pd.Series:
        """Return a boolean mask of missing (null or placeholder) values."""
        ...
    def convert_column(self, series: pd.Series, data_type: str) -> pd.Series:
        """Convert ``series`` to the canonical ``data_type``."""
        ...
    def parse_boolean(self, value: object) -> bool:
        """Parse a single cell value as a boolean."""
        ...


class AuditRecorder(Protocol):
    """Protocol for recording audit trail entries."""
    def record(
        self,
        row_index: int,
        action: str,
        column: str,
        original_value: Any,
        new_value: Any,
        reason: str,
        transformation: str | None = None,
    ) -> None:
        """Record a cell-level change (or row/column-level action) in the audit trail."""
        ...

    def warn(
        self,
        column: str,
        row_index: int,
        transformation: str,
        original_value: Any,
        reason: str,
    ) -> None:
        """Record a non-fatal transformation warning for later reporting."""
        ...
