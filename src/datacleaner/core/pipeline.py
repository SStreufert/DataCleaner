"""Object-oriented cleaning pipeline: CleaningPipeline class."""

from __future__ import annotations

import copy
from typing import Any

import pandas as pd

from datacleaner.core.data_dictionary import DataDictionary
from datacleaner.core.execution import EngineAdapter
from datacleaner.core.steps import (
    AuditTrail,
    AuditTrailRow,
    Duplicate,
    EditDescriptions,
    PipelineStep,
    StandardizedColumnName,
    TypeConversion,
    aggregate_audit_trail,
)

CleanedData = pd.DataFrame


class CleaningPipeline:
    """A reusable sequence of cleaning steps applied to an input DataFrame."""

    def __init__(
        self, dictionary: DataDictionary, adapter: EngineAdapter | None = None
    ) -> None:
        # Imported lazily: pandas_adapter transitively imports this package
        # (core), so a module-level import here would be circular.
        from datacleaner.adapters.pandas_adapter import PandasAdapter

        self.dictionary = dictionary
        self.adapter = adapter if adapter is not None else PandasAdapter()
        self._steps: list[PipelineStep] = []
        self.applied_steps: list[dict[str, Any]] = []
        self.audit_trail: list[AuditTrailRow] = []
        self.warnings: list[dict[str, Any]] = []

    def add_step(self, step: PipelineStep) -> None:
        """Append a :class:`PipelineStep` to the ordered cleaning sequence."""
        self._steps.append(step)

    def run(self, input_df: pd.DataFrame) -> CleanedData:
        """Run every step over ``input_df`` and return the cleaned DataFrame.

        Resets per-run state (applied steps, audit trail, warnings) first, so
        repeated ``run`` calls reflect only the latest run. Each step's audit
        entries and warnings are collected onto the pipeline as it executes,
        and the pipeline's engine (``self.adapter``) is handed to every step.
        """
        self.applied_steps = []
        self.audit_trail = []
        self.warnings = []
        result = input_df
        for step in self._steps:
            step.warnings = []
            result = step.apply(result, self.dictionary, self.adapter)
            self.applied_steps.append({"step": step.name, "params": step.params})
            # Collect audit trail entries from this step
            self.audit_trail.extend(step.audit_entries)
            self.warnings.extend(step.warnings)
        return result

    def get_audit_trail(
        self, verbose: bool = True, max_samples: int = 5
    ) -> AuditTrail:
        """Return the audit trail for the last run.

        When ``verbose`` is True (the default) the per-cell ``entries`` are
        returned. When False, an ``aggregated`` summary keyed by
        (column, transformation) is added alongside the entries so the AuditFile
        stays reproducible without exploding at scale for large datasets.
        """
        result: AuditTrail = {"entries": self.audit_trail}
        if not verbose:
            result["aggregated"] = aggregate_audit_trail(self.audit_trail, max_samples)
        return result

    def get_warnings(self) -> list[dict[str, Any]]:
        """Return the transformation warnings collected during the last run."""
        return self.warnings

    def clone(self) -> CleaningPipeline:
        """Return a deep copy of the pipeline with fresh step instances and dictionary."""
        cloned = CleaningPipeline(copy.deepcopy(self.dictionary), adapter=self.adapter)
        for step in self._steps:
            # Create a new instance of the same step class
            cloned.add_step(step.__class__())
        return cloned


__all__ = [
    "AuditTrail",
    "AuditTrailRow",
    "CleanedData",
    "CleaningPipeline",
    "Duplicate",
    "EditDescriptions",
    "PipelineStep",
    "StandardizedColumnName",
    "TypeConversion",
]