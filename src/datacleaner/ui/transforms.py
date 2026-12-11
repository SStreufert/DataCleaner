"""Per-column transformation list operations (append / remove / move / replace,
column selection, bulk apply). The pure transformation factories live beside
the model in ``core/transformations.py``."""

from __future__ import annotations

import re

from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary
from datacleaner.core.transformations import Condition, Transformation


def append_transformation(profile: ColumnProfile, transformation: Transformation) -> None:
    """Append a transformation to a column profile's ordered list (no UI)."""
    profile.transformations.append(transformation)


def remove_transformation(profile: ColumnProfile, index: int) -> None:
    """Remove the transformation at ``index`` from a column profile (no UI)."""
    if 0 <= index < len(profile.transformations):
        profile.transformations.pop(index)


def move_transformation(profile: ColumnProfile, index: int, delta: int) -> None:
    """Reorder a transformation by ``delta`` positions within the profile (no UI)."""
    target = index + delta
    if 0 <= index < len(profile.transformations) and 0 <= target < len(profile.transformations):
        profile.transformations[index], profile.transformations[target] = (
            profile.transformations[target],
            profile.transformations[index],
        )


def replace_transformation(
    profile: ColumnProfile, index: int, transformation: Transformation
) -> None:
    """Replace the transformation at ``index`` in a column profile (no UI)."""
    if 0 <= index < len(profile.transformations):
        profile.transformations[index] = transformation


def select_columns_by_type(dictionary: DataDictionary, data_type: str) -> list[str]:
    """Return column names whose ``data_type`` matches *data_type*."""
    return [name for name, p in dictionary.profiles.items() if p.data_type == data_type]


def select_columns_by_pattern(dictionary: DataDictionary, pattern: str) -> list[str]:
    """Return column names matching a regex *pattern* against their name."""
    try:
        compiled = re.compile(pattern)
    except re.error:
        return []
    return [name for name in dictionary.profiles if compiled.search(name)]


def bulk_apply_transformation(
    dictionary: DataDictionary,
    columns: list[str],
    transformation: Transformation,
) -> None:
    """Copy *transformation* to every column in *columns*.

    The transformation is appended to each column's existing list, so callers
    can stack multiple bulk operations. The dictionary is marked as configured
    so the pipeline will run.
    """
    for col in columns:
        if col in dictionary.profiles:
            dictionary.profiles[col].transformations.append(
                Transformation(
                    type=transformation.type,
                    params=dict(transformation.params),
                    conditions=[
                        Condition(operator=c.operator, value=c.value)
                        for c in transformation.conditions
                    ],
                )
            )
    dictionary.configured = True
