"""Tests for the aggregated audit trail (ticket #52)."""

import pandas as pd

from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary
from datacleaner.core.pipeline import CleaningPipeline
from datacleaner.core.steps import (
    AuditTrailRow,
    TransformationStep,
    aggregate_audit_trail,
)
from datacleaner.core.transformations import (
    Transformation,
    convert_type_transformation,
    set_range_transformation,
    validate_regex_transformation,
)


def _build_dictionary() -> DataDictionary:
    dictionary = DataDictionary()
    dictionary.add_profile(
        ColumnProfile(
            source_name="name",
            transformations=[
                convert_type_transformation("integer"),
            ],
        )
    )
    dictionary.add_profile(
        ColumnProfile(
            source_name="label",
            transformations=[
                Transformation(type="trim"),
                Transformation(type="lowercase"),
            ],
        )
    )
    dictionary.add_profile(
        ColumnProfile(
            source_name="score",
            transformations=[
                # Replace out-of-range values with 0 (mirrors the old
                # constraint remediation via transformation policies).
                set_range_transformation(
                    minimum=0, maximum=100, max_policy="value", max_value=0
                ),
            ],
        )
    )
    dictionary.add_profile(
        ColumnProfile(
            source_name="code",
            transformations=[
                validate_regex_transformation(
                    pattern=r"^\d+$", on_mismatch="replace", replacement="0000"
                ),
            ],
        )
    )
    dictionary.configured = True
    return dictionary


def _run(df: pd.DataFrame) -> CleaningPipeline:
    pipeline = CleaningPipeline(_build_dictionary())
    pipeline.add_step(TransformationStep())
    pipeline.run(df)
    return pipeline


class TestAggregateAuditTrail:
    def test_groups_by_column_and_transformation(self) -> None:
        df = pd.DataFrame(
            {"name": [" 42 ", "7"], "label": ["  Alice ", "BOB"], "score": [50, 150], "code": ["1234", "abcd"]}
        )
        pipeline = _run(df)
        aggregated = pipeline.get_audit_trail(verbose=False)["aggregated"]

        by_key = {(a["column"], a["transformation"]): a for a in aggregated}
        # convert_type fires per changed cell (both rows change type).
        assert by_key[("name", "convert_type")]["count"] == 2
        # trim changes only the row with surrounding whitespace; lowercase changes both.
        assert by_key[("label", "trim")]["count"] == 1
        assert by_key[("label", "lowercase")]["count"] == 2
        # Out-of-range remediation (set_range value policy) and regex
        # replacement each count one changed cell.
        assert by_key[("score", "set_range")]["count"] == 1
        assert by_key[("code", "validate_regex")]["count"] == 1
        # The originating step is recorded so the chain is reproducible.
        assert by_key[("label", "lowercase")]["step"] == "apply_transformations"
        assert by_key[("score", "set_range")]["step"] == "apply_transformations"

    def test_samples_capture_before_and_after(self) -> None:
        df = pd.DataFrame({"name": [" 42 "], "label": ["BOB"], "score": [150], "code": ["abcd"]})
        pipeline = _run(df)
        aggregated = pipeline.get_audit_trail(verbose=False)["aggregated"]

        lowercase = next(a for a in aggregated if a["column"] == "label" and a["transformation"] == "lowercase")
        assert lowercase["samples"][0]["original"] == "BOB"
        assert lowercase["samples"][0]["new"] == "bob"

        replaced = next(a for a in aggregated if a["transformation"] == "validate_regex")
        assert replaced["samples"][0]["original"] == "abcd"
        assert replaced["samples"][0]["new"] == "0000"

    def test_max_samples_limits_sample_count(self) -> None:
        entries = [
            AuditTrailRow(
                input_row_index=i,
                step="apply_transformations",
                action="transformed",
                column="c",
                original_value=str(i),
                new_value="x",
                reason="Applied lowercase",
                transformation="lowercase",
            )
            for i in range(10)
        ]
        aggregated = aggregate_audit_trail(entries, max_samples=3)
        assert len(aggregated) == 1
        assert aggregated[0]["count"] == 10
        assert len(aggregated[0]["samples"]) == 3

    def test_only_transformed_entries_are_aggregated(self) -> None:
        entries = [
            AuditTrailRow(
                input_row_index=0, step="x", action="kept", column="c",
                original_value=None, new_value=None, reason="kept", transformation=None,
            ),
            AuditTrailRow(
                input_row_index=1, step="x", action="dropped", column="c",
                original_value="a", new_value=None, reason="dropped", transformation=None,
            ),
            AuditTrailRow(
                input_row_index=2, step="x", action="transformed", column="c",
                original_value="A", new_value="a", reason="Applied lowercase", transformation="lowercase",
            ),
        ]
        aggregated = aggregate_audit_trail(entries)
        assert len(aggregated) == 1
        assert aggregated[0]["transformation"] == "lowercase"
        assert aggregated[0]["count"] == 1


class TestVerboseToggle:
    def test_verbose_true_omits_aggregated(self) -> None:
        df = pd.DataFrame({"name": [" 42 "], "label": ["BOB"], "score": [150], "code": ["abcd"]})
        pipeline = _run(df)
        audit = pipeline.get_audit_trail(verbose=True)
        assert "aggregated" not in audit
        assert len(audit["entries"]) > 0

    def test_verbose_false_includes_aggregated(self) -> None:
        df = pd.DataFrame({"name": [" 42 "], "label": ["BOB"], "score": [150], "code": ["abcd"]})
        pipeline = _run(df)
        audit = pipeline.get_audit_trail(verbose=False)
        assert "aggregated" in audit
        assert len(audit["aggregated"]) > 0
        # Verbose entries are still present in both modes.
        assert len(audit["entries"]) > 0


class TestRecordedTransformationIdentity:
    def test_transformed_entries_carry_transformation_field(self) -> None:
        df = pd.DataFrame({"name": [" 42 "], "label": ["BOB"], "score": [150], "code": ["abcd"]})
        pipeline = _run(df)
        entries = pipeline.get_audit_trail(verbose=True)["entries"]
        transformed = [e for e in entries if e["action"] == "transformed"]
        assert transformed
        assert all("transformation" in e for e in transformed)
        assert any(e["transformation"] == "set_range" for e in transformed)
        assert any(e["transformation"] == "convert_type" for e in transformed)


class TestAllV1ActionTypesAggregate:
    def test_every_v1_action_type_aggregates(self) -> None:
        from datacleaner.core.transformations import Transformation, convert_type_transformation

        dictionary = DataDictionary()
        dictionary.add_profile(ColumnProfile(source_name="trim", transformations=[Transformation(type="trim")]))
        dictionary.add_profile(ColumnProfile(source_name="lower", transformations=[Transformation(type="lowercase")]))
        dictionary.add_profile(ColumnProfile(source_name="upper", transformations=[Transformation(type="uppercase")]))
        dictionary.add_profile(
            ColumnProfile(source_name="extract", transformations=[Transformation(type="extract_regex", params={"pattern": r"(\d+)"})])
        )
        dictionary.add_profile(
            ColumnProfile(source_name="mapv", transformations=[Transformation(type="map_values", params={"mapping": {"a": "1"}})])
        )
        dictionary.add_profile(
            ColumnProfile(source_name="fill", transformations=[Transformation(type="fill_null", params={"value": "MISSING"})])
        )
        dictionary.add_profile(
            ColumnProfile(source_name="roundc", transformations=[Transformation(type="round", params={"decimals": 2})])
        )
        dictionary.add_profile(
            ColumnProfile(source_name="clipc", transformations=[Transformation(type="set_range", params={"min": 0, "max": 100, "min_policy": "clip", "max_policy": "clip"})])
        )
        dictionary.add_profile(
            ColumnProfile(source_name="convert", transformations=[convert_type_transformation("integer")])
        )
        dictionary.configured = True

        df = pd.DataFrame(
            {
                "trim": [" x "],
                "lower": ["ABC"],
                "upper": ["abc"],
                "extract": ["id-123"],
                "mapv": ["a"],
                "fill": [None],
                "roundc": ["3.14159"],
                "clipc": ["150"],
                "convert": ["42"],
            }
        )
        pipeline = CleaningPipeline(dictionary)
        pipeline.add_step(TransformationStep())
        pipeline.run(df)

        aggregated = pipeline.get_audit_trail(verbose=False)["aggregated"]
        by_key = {(a["column"], a["transformation"]): a for a in aggregated}
        expected = {
            ("trim", "trim"),
            ("lower", "lowercase"),
            ("upper", "uppercase"),
            ("extract", "extract_regex"),
            ("mapv", "map_values"),
            ("fill", "fill_null"),
            ("roundc", "round"),
            ("clipc", "set_range"),
            ("convert", "convert_type"),
        }
        assert expected.issubset(set(by_key))
        for key in expected:
            assert by_key[key]["count"] >= 1
            assert by_key[key]["step"] == "apply_transformations"
