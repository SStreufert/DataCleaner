"""DataDictionary, ColumnProfile, and ColumnConstraints with validation and JSON IO."""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import asdict, field
from typing import Any, Literal

from pydantic import field_validator, model_validator
from pydantic.dataclasses import dataclass

from datacleaner.core.transformations import (
    Condition,
    Transformation,
)

__all__ = [
    "CANONICAL_TYPES",
    "SAVED_DICTIONARY_EXCLUDE",
    "ColumnConstraints",
    "ColumnMetadata",
    "ColumnProfile",
    "Condition",
    "DataDictionary",
    "DataDictionaryConfig",
    "Transformation",
    "UploadPolicy",
    "canonical_data_type",
    "derive_constraints",
]

CANONICAL_TYPES = ("integer", "float", "string", "datetime", "boolean")

# The fields a saved data dictionary file leaves out: the unit label and the
# per-column statistics (they describe the data file a run loaded, not the
# reusable rules). The one copy of that knowledge — see DataDictionary.to_saved_json.
SAVED_DICTIONARY_EXCLUDE = ("unit", "metadata")

# The named behaviors of DataDictionary.apply_upload. One today; a second
# behavior later is a new value plus test rows, not a new function.
UploadPolicy = Literal["replace_matching"]

_TYPE_ALIASES = {
    "int": "integer",
    "integer": "integer",
    "int64": "integer",
    "int32": "integer",
    "long": "integer",
    "float": "float",
    "float64": "float",
    "float32": "float",
    "double": "float",
    "str": "string",
    "string": "string",
    "text": "string",
    "object": "string",
    "bool": "boolean",
    "boolean": "boolean",
    "datetime": "datetime",
    "datetime64": "datetime",
    "timestamp": "datetime",
}

_NUMPY_KIND_TO_CANONICAL = {
    "b": "boolean",
    "i": "integer",
    "u": "integer",
    "f": "float",
    "M": "datetime",
    "O": "string",
    "S": "string",
    "U": "string",
    "V": "string",
}

_PROFILE_KEYS = {
    "description",
    "unit",
    "data_type",
    "source_data_type",
    "constraints",
    "source_name",
    "standardized_name",
    "metadata",
    "transformations",
}
_METADATA_KEYS = {
    "data_type",
    "distinct_count",
    "missing_count",
    "null_ratio",
    "min_value",
    "max_value",
    "pattern",
    "mean_value",
    "median_value",
    "mode_value",
    "type_distribution",
}

_CONFIG_KEYS = {
    "remove_duplicates",
    "standardize_column_names",
    "auto_type_coercion",
}


def canonical_data_type(value: object) -> str:
    """Map a type name, numpy dtype, or pandas extension dtype to a canonical DataType."""
    if isinstance(value, str):
        name = value.strip().lower()
        if name in _TYPE_ALIASES:
            return _TYPE_ALIASES[name]
        base = name.split("[")[0]
        if base in _TYPE_ALIASES:
            return _TYPE_ALIASES[base]
        raise ValueError(f"unknown data_type: {value!r}")
    kind = getattr(value, "kind", None)
    if isinstance(kind, str) and kind in _NUMPY_KIND_TO_CANONICAL:
        return _NUMPY_KIND_TO_CANONICAL[kind]
    ext_name = getattr(value, "name", None)
    if isinstance(ext_name, str):
        return canonical_data_type(ext_name.lower())
    class_name = getattr(value, "__name__", None)
    if isinstance(class_name, str):
        return canonical_data_type(class_name.lower())
    raise ValueError(f"unknown data_type: {value!r}")


@dataclass
class DataDictionaryConfig:
    """Global settings that apply to the entire data dictionary."""

    remove_duplicates: bool = False
    standardize_column_names: bool = False
    auto_type_coercion: bool = False


@dataclass
class ColumnConstraints:
    """Derived summary of the constraint rules a column's transformations institute.

    Not stored on profiles: :func:`derive_constraints` computes it from the
    profile's ordered ``set_range`` / ``validate_regex`` / ``validate_values``
    transformations, so the summary can never drift from the rules that
    produce it. Bounds may be numeric or ISO datetime strings (set_range
    accepts both); ``regex`` and ``allowed_values`` mirror the matching
    validate transformation's params.
    """

    min_value: float | str | None = None
    max_value: float | str | None = None
    regex: str | None = None
    allowed_values: list[str] | None = None

    @field_validator("regex")
    @classmethod
    def _regex_must_compile(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                re.compile(value)
            except re.error as exc:
                raise ValueError(f"invalid regex: {exc}") from exc
        return value

    @model_validator(mode="after")
    def _range_must_be_ordered(self) -> "ColumnConstraints":
        if (
            isinstance(self.min_value, (int, float))
            and isinstance(self.max_value, (int, float))
            and self.min_value > self.max_value
        ):
            raise ValueError("min_value must not be greater than max_value")
        return self


def derive_constraints(transformations: Iterable[Transformation]) -> ColumnConstraints:
    """Summarize the constraint-type transformations into a ColumnConstraints.

    Transformations apply in order, so the last ``set_range`` bound per side,
    the last ``validate_regex`` pattern, and the last ``validate_values``
    allowed list win. Kinds without a corresponding transformation stay None.
    """
    constraints = ColumnConstraints()
    for tf in transformations:
        if tf.type == "set_range":
            if "min" in tf.params:
                constraints.min_value = tf.params["min"]
            if "max" in tf.params:
                constraints.max_value = tf.params["max"]
        elif tf.type == "validate_regex":
            constraints.regex = tf.params.get("pattern")
        elif tf.type == "validate_values":
            constraints.allowed_values = tf.params.get("allowed")
    return constraints


@dataclass
class ColumnMetadata:
    """Per-column information captured during profiling (type, counts, range, pattern)."""

    data_type: str = ""
    distinct_count: int | None = None
    missing_count: int | None = None
    null_ratio: float | None = None
    min_value: float | None = None
    max_value: float | None = None
    pattern: str | None = None
    mean_value: float | None = None
    median_value: float | None = None
    mode_value: float | None = None
    # Type distribution counts for string-typed columns (shows what types of values are actually present)
    type_distribution: dict[str, int] | None = None

    @field_validator("data_type", mode="before")
    @classmethod
    def _normalize_data_type(cls, value: object) -> str:
        if value is None or value == "":
            return ""
        return canonical_data_type(value)

    @property
    def is_empty(self) -> bool:
        """True when no statistical value has been recorded on this metadata.

        Saved dictionary files carry empty metadata (statistics describe the
        data file a run loaded and are never saved), so this is how an
        uploaded profile is told apart from a freshly profiled one.
        """
        return (
            (self.data_type is None or self.data_type == "")
            and self.distinct_count is None
            and self.missing_count is None
            and self.null_ratio is None
            and self.min_value is None
            and self.max_value is None
            and self.pattern is None
            and self.mean_value is None
            and self.median_value is None
            and self.mode_value is None
            and (self.type_distribution is None or not self.type_distribution)
        )


@dataclass
class ColumnProfile:
    """Semantic description and validation rules for a single column.

    ``constraints`` is derived: a read-only summary computed from this
    profile's constraint-type transformations (see :func:`derive_constraints`).
    Rules are authored exclusively as transformations.
    """

    source_name: str
    standardized_name: str = ""
    description: str = ""
    unit: str = ""
    data_type: str = ""
    source_data_type: str = ""
    metadata: ColumnMetadata = field(default_factory=ColumnMetadata)
    transformations: list[Transformation] = field(default_factory=list)

    @property
    def constraints(self) -> ColumnConstraints:
        """Derived summary of the constraints instituted by this profile's transformations."""
        return derive_constraints(self.transformations)

    @field_validator("source_name")
    @classmethod
    def _source_name_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_name must not be blank")
        return value

    @field_validator("data_type", mode="before")
    @classmethod
    def _normalize_data_type(cls, value: object) -> str:
        if value is None or value == "":
            return ""
        return canonical_data_type(value)

    def has_same_rules_as(self, other: "ColumnProfile") -> bool:
        """Return True when the two profiles carry identical user-editable rule fields."""
        if self.description != other.description or self.data_type != other.data_type:
            return False
        # source_data_type is not user-editable (set during profiling), exclude from comparison
        return self.transformations == other.transformations


def _validated_fields(
    name: str, raw: object, allowed_keys: set[str], label: str
) -> dict[str, Any]:
    """Return a nested object's fields after checking it is an object with only allowed keys."""
    if raw is not None and not isinstance(raw, dict):
        raise TypeError(f"{label} for '{name}' must be an object or null")
    data = {} if raw is None else raw
    unknown = set(data) - allowed_keys
    if unknown:
        raise ValueError(f"unknown keys in {label} for '{name}': {sorted(unknown)}")
    return data


def _insert_before(
    fields: dict[str, Any], anchor: str, key: str, value: Any
) -> dict[str, Any]:
    """Return a copy of ``fields`` with ``key`` inserted before ``anchor`` (or appended)."""
    result: dict[str, Any] = {}
    inserted = False
    for existing_key, existing_value in fields.items():
        if existing_key == anchor:
            result[key] = value
            inserted = True
        result[existing_key] = existing_value
    if not inserted:
        result[key] = value
    return result


@dataclass
class DataDictionary:
    """A structured description of each column in the input data.

    `configured` distinguishes an auto-profiled draft (False) from rules the
    user has explicitly configured by editing the table or loading an external
    dictionary (True). Cleaning steps only run against configured dictionaries.
    """

    profiles: dict[str, ColumnProfile] = field(default_factory=dict)
    configured: bool = True
    config: DataDictionaryConfig = field(default_factory=DataDictionaryConfig)

    def add_profile(self, profile: ColumnProfile) -> None:
        """Add or replace the profile for ``profile.source_name``."""
        self.profiles[profile.source_name] = profile

    def get_profile(self, col_name: str) -> ColumnProfile:
        """Return the profile stored under exactly ``col_name`` (KeyError if absent).

        For a lookup that also matches a profile's standardized name, use
        :meth:`get_profile_for_column` instead.
        """
        return self.profiles[col_name]

    def get_profile_for_column(self, column_name: str) -> ColumnProfile | None:
        """Look up a profile by DataFrame column name.

        Tries the source_name key first, then falls back to matching on
        standardized_name.  Returns ``None`` when no profile matches.
        """
        profile = self.profiles.get(column_name)
        if profile is not None:
            return profile
        for p in self.profiles.values():
            if p.standardized_name == column_name:
                return p
        return None

    def apply_upload(
        self,
        uploaded: "DataDictionary",
        *,
        source_columns: Iterable[str],
        policy: UploadPolicy = "replace_matching",
    ) -> list[str]:
        """Apply an uploaded dictionary to this one — the one apply policy.

        The ``replace_matching`` policy (the only one today):

        - keeps only the columns present in ``source_columns`` (the columns
          of the data file currently loaded); the upload's other columns are
          reported back, not applied;
        - overwrites every user-editable field of a matching column
          (standardized_name, description, unit, data_type, transformations)
          even when the uploaded value is blank — the upload wins;
        - refreshes the measured statistics (metadata) only when the upload
          carries any; saved files carry none, so the statistics measured
          from the current data file survive an upload;
        - never takes ``source_data_type`` from the upload: it is a fact
          about the currently loaded data file, not part of the reusable
          rules (the session re-detects it from the live data after applying);
        - adds columns that are new to this dictionary with the uploaded
          settings;
        - marks this dictionary ``configured`` so cleaning steps run.

        Returns the sorted names of the uploaded columns that were ignored
        (the "extra columns" warning's input). Global settings stay with the
        session (ADR 0005); this method only merges profiles.
        """
        allowed = set(source_columns)
        extra_cols = sorted(set(uploaded.profiles) - allowed)

        for name, src_profile in uploaded.profiles.items():
            if name not in allowed:
                continue
            tgt = self.profiles.get(name)
            if tgt is None:
                # New column from the upload. The raw type stays blank: it
                # would describe the data file the upload was saved from,
                # not this one (the session re-detects it from the live data).
                self.add_profile(
                    ColumnProfile(
                        source_name=src_profile.source_name,
                        standardized_name=src_profile.standardized_name,
                        description=src_profile.description,
                        unit=src_profile.unit,
                        data_type=src_profile.data_type,
                        metadata=src_profile.metadata,
                        transformations=src_profile.transformations,
                    )
                )
                continue
            # Always overwrite the user-editable fields (even when blank).
            tgt.standardized_name = src_profile.standardized_name
            tgt.description = src_profile.description
            tgt.unit = src_profile.unit
            tgt.data_type = src_profile.data_type
            # Refresh the measured statistics only when the upload carries any.
            if not src_profile.metadata.is_empty:
                tgt.metadata = src_profile.metadata
            # The single source of constraint rules.
            tgt.transformations = src_profile.transformations
            # source_data_type: a fact about the currently loaded data file —
            # never taken from the upload.
        self.configured = True
        return extra_cols

    def to_json(
        self,
        exclude: Iterable[str] = (),
        metadata: Mapping[str, Any] | None = None,
    ) -> str:
        """Serialize the dictionary as JSON text.

        `exclude` names top-level profile fields (e.g. "unit", "metadata")
        to omit from the output — used when writing saved data dictionary
        files, which drop the metadata section and the unit field.

        `metadata` optionally carries run provenance (source data file, run
        timestamp, input/output dictionary file names, dictionary status);
        when given it is written as the file's first "metadata" section,
        mirroring the report and audit trail files.
        """
        payload: dict[str, object] = {}
        if metadata is not None:
            payload["metadata"] = dict(metadata)
        profiles: dict[str, dict[str, object]] = {}
        for name, profile in self.profiles.items():
            fields = asdict(profile)
            for key in exclude:
                fields.pop(key, None)
            # Re-inject the derived constraints summary where the stored field
            # used to sit (between source_data_type and metadata/transformations)
            # so exported files keep their historical shape.
            derived = asdict(derive_constraints(profile.transformations))
            anchor = "metadata" if "metadata" in fields else "transformations"
            fields = _insert_before(fields, anchor, "constraints", derived)
            profiles[name] = fields
        payload["profiles"] = profiles
        payload["config"] = asdict(self.config)
        return json.dumps(payload, indent=2)

    def to_saved_json(self, metadata: Mapping[str, Any] | None = None) -> str:
        """Serialize the dictionary in the shape the app's saved files use.

        Saved data dictionary files omit each profile's unit and metadata
        sections (see SAVED_DICTIONARY_EXCLUDE) and, when ``metadata`` is
        given, open with that provenance section. This is the one copy of the
        saved-file shape; the download path and the saved-form comparison
        both read it.
        """
        return self.to_json(exclude=SAVED_DICTIONARY_EXCLUDE, metadata=metadata)

    @classmethod
    def from_json(cls, text: str) -> "DataDictionary":
        """Rebuild a DataDictionary from :meth:`to_json` text.

        Raises ``ValueError`` or ``TypeError`` when the JSON is structurally
        invalid (missing 'profiles', unknown keys, wrong element types) so
        corrupted dictionary files fail loudly instead of silently dropping
        rules.

        A top-level "metadata" section (run provenance written on export)
        is tolerated and ignored: provenance is re-stamped on each export
        and never part of the model. Each profile's "constraints" section is
        likewise tolerated but ignored — it is a derived summary of the
        transformations, recomputed on export, so legacy files' stored
        constraints are discarded rather than resurrected.

        Unknown ``config`` keys (e.g. ``constraint_transformations`` from
        pre-refactor files) fail loudly.
        """
        payload = json.loads(text)
        if not isinstance(payload, dict) or "profiles" not in payload:
            raise ValueError("DataDictionary JSON must contain a 'profiles' object")
        profiles = {}
        for name, data in payload["profiles"].items():
            if not isinstance(data, dict):
                raise TypeError(f"profile for '{name}' must be an object")
            unknown_profile = set(data) - _PROFILE_KEYS
            if unknown_profile:
                raise ValueError(f"unknown keys in profile '{name}': {sorted(unknown_profile)}")
            metadata = ColumnMetadata(**_validated_fields(name, data.get("metadata"), _METADATA_KEYS, "metadata"))
            transformations = [
                Transformation(**item)
                for item in (data.get("transformations") or [])
            ]
            profile = ColumnProfile(
                source_name=data.get("source_name", name),
                standardized_name=data.get("standardized_name", ""),
                description=data.get("description", ""),
                unit=data.get("unit", ""),
                data_type=data.get("data_type", ""),
                source_data_type=data.get("source_data_type", ""),
                metadata=metadata,
                transformations=transformations,
            )
            profiles[name] = profile
        config_data = payload.get("config", {})
        if config_data and not isinstance(config_data, dict):
            raise TypeError("config must be an object or null")
        unknown_config = set(config_data or {}) - _CONFIG_KEYS
        if unknown_config:
            raise ValueError(f"unknown keys in config: {sorted(unknown_config)}")
        config = DataDictionaryConfig(
            remove_duplicates=(config_data or {}).get("remove_duplicates", False),
            standardize_column_names=(config_data or {}).get("standardize_column_names", False),
            auto_type_coercion=(config_data or {}).get("auto_type_coercion", False),
        )
        return cls(profiles=profiles, config=config)
