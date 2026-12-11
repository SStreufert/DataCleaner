"""Tests for the validate_values / validate_regex transformation machinery.

The old Plan B (auto-generating these transformations from stored
constraints) was removed: constraints are now a derived summary of the
transformations themselves (see data_dictionary.derive_constraints).
"""

import pandas as pd
import pytest

from datacleaner.core.data_dictionary import (
    ColumnProfile,
    DataDictionary,
)
from datacleaner.core.pipeline import CleaningPipeline
from datacleaner.core.steps import PipelineStep, TransformationStep
from datacleaner.core.suggestions import suggest_allowed_values
from datacleaner.core.transformations import (
    Transformation,
    set_range_transformation,
    validate_regex_transformation,
    validate_values_transformation,
)


class TestValidateValuesTransformationModel:
    """Tests for the validate_values transformation model."""

    def test_validate_values_requires_allowed_list(self) -> None:
        """validate_values requires an 'allowed' param."""
        with pytest.raises(ValueError):
            Transformation(type="validate_values", params={})

    def test_validate_values_allowed_must_be_list_of_strings(self) -> None:
        """validate_values 'allowed' must be a list of strings."""
        with pytest.raises(ValueError):
            Transformation(type="validate_values", params={"allowed": "not-a-list"})
        with pytest.raises(ValueError):
            Transformation(type="validate_values", params={"allowed": [1, 2, 3]})

    def test_validate_values_accepts_valid_allowed(self) -> None:
        """validate_values accepts valid allowed list."""
        tf = Transformation(
            type="validate_values",
            params={"allowed": ["a", "b", "c"], "on_mismatch": "flag"}
        )
        assert tf.params["allowed"] == ["a", "b", "c"]

    def test_validate_values_on_mismatch_policies(self) -> None:
        """validate_values accepts all valid on_mismatch policies."""
        for policy in ["flag", "null", "drop"]:
            tf = Transformation(
                type="validate_values",
                params={"allowed": ["a", "b"], "on_mismatch": policy}
            )
            assert tf.params["on_mismatch"] == policy
        # replace requires replacement param
        tf = Transformation(
            type="validate_values",
            params={"allowed": ["a", "b"], "on_mismatch": "replace", "replacement": "x"}
        )
        assert tf.params["on_mismatch"] == "replace"

    def test_validate_values_replace_requires_replacement(self) -> None:
        """validate_values on_mismatch='replace' requires replacement param."""
        with pytest.raises(ValueError):
            Transformation(
                type="validate_values",
                params={"allowed": ["a", "b"], "on_mismatch": "replace"}
            )
        # With replacement should work
        tf = Transformation(
            type="validate_values",
            params={"allowed": ["a", "b"], "on_mismatch": "replace", "replacement": "x"}
        )
        assert tf.params["replacement"] == "x"

    def test_validate_values_rejects_unknown_policy(self) -> None:
        """validate_values rejects unknown on_mismatch policy."""
        with pytest.raises(ValueError):
            Transformation(
                type="validate_values",
                params={"allowed": ["a", "b"], "on_mismatch": "invalid"}
            )

    def test_validate_values_helper_builder(self) -> None:
        """validate_values_transformation helper builds correct transformation."""
        tf = validate_values_transformation(["a", "b", "c"], on_mismatch="null")
        assert tf.type == "validate_values"
        assert tf.params == {"allowed": ["a", "b", "c"], "on_mismatch": "null"}
        assert tf.origin == ""

    def test_validate_values_helper_with_conditions(self) -> None:
        """validate_values_transformation helper accepts conditions."""
        from datacleaner.core.transformations import Condition
        cond = Condition(operator="is_not_null")
        tf = validate_values_transformation(["a", "b"], conditions=[cond])
        assert tf.conditions == [cond]


class TestValidateValuesExecution:
    """Tests for validate_values transformation execution."""

    def build_dictionary(self, profiles: list[ColumnProfile]) -> DataDictionary:
        dictionary = DataDictionary()
        for profile in profiles:
            dictionary.add_profile(profile)
        dictionary.configured = True
        return dictionary

    def run(
        self, profiles: list[ColumnProfile], df: pd.DataFrame, steps: list[PipelineStep]
    ) -> tuple[pd.DataFrame, CleaningPipeline]:
        pipeline = CleaningPipeline(self.build_dictionary(profiles))
        for step in steps:
            pipeline.add_step(step)
        return pipeline.run(df), pipeline

    def test_validate_values_flag_policy(self) -> None:
        """flag policy keeps value but records violation in audit."""
        profile = ColumnProfile(
            source_name="status",
            data_type="string",
            transformations=[
                validate_values_transformation(["active", "inactive"], on_mismatch="flag"),
            ],
        )
        df = pd.DataFrame({"status": ["active", "pending", "inactive"]})
        out, pipeline = self.run([profile], df, [TransformationStep()])

        # Values should be unchanged
        assert out["status"].tolist() == ["active", "pending", "inactive"]
        # Audit should have violation for "pending"
        violations = [e for e in pipeline.audit_trail if e["transformation"] == "validate_values"]
        assert len(violations) == 1
        assert violations[0]["original_value"] == "pending"
        assert violations[0]["new_value"] == "pending"  # flag keeps original
        assert violations[0]["action"] == "transformed"

    def test_validate_values_null_policy(self) -> None:
        """null policy replaces violations with None."""
        profile = ColumnProfile(
            source_name="status",
            data_type="string",
            transformations=[
                validate_values_transformation(["active", "inactive"], on_mismatch="null"),
            ],
        )
        df = pd.DataFrame({"status": ["active", "pending", "inactive"]})
        out, _ = self.run([profile], df, [TransformationStep()])

        result = out["status"].tolist()
        assert result[0] == "active"
        assert pd.isna(result[1])  # nan for string column
        assert result[2] == "inactive"

    def test_validate_values_replace_policy(self) -> None:
        """replace policy replaces violations with replacement value."""
        profile = ColumnProfile(
            source_name="status",
            data_type="string",
            transformations=[
                validate_values_transformation(["active", "inactive"], on_mismatch="replace", replacement="unknown"),
            ],
        )
        df = pd.DataFrame({"status": ["active", "pending", "inactive"]})
        out, _ = self.run([profile], df, [TransformationStep()])

        assert out["status"].tolist() == ["active", "unknown", "inactive"]

    def test_validate_values_drop_policy(self) -> None:
        """drop policy marks row for removal."""
        profile = ColumnProfile(
            source_name="status",
            data_type="string",
            transformations=[
                validate_values_transformation(["active", "inactive"], on_mismatch="drop"),
            ],
        )
        df = pd.DataFrame({"status": ["active", "pending", "inactive"]})
        out, pipeline = self.run([profile], df, [TransformationStep()])

        # Row with "pending" should be dropped
        assert len(out) == 2
        assert out["status"].tolist() == ["active", "inactive"]
        # Check audit for dropped row
        dropped = [e for e in pipeline.audit_trail if e["action"] == "dropped"]
        assert len(dropped) == 1
        assert dropped[0]["transformation"] == "validate_values"

    def test_validate_values_missing_values_pass(self) -> None:
        """Missing values (None/NaN) always pass validation."""
        profile = ColumnProfile(
            source_name="status",
            data_type="string",
            transformations=[
                validate_values_transformation(["active", "inactive"], on_mismatch="null"),
            ],
        )
        df = pd.DataFrame({"status": ["active", None, "inactive", pd.NA]})
        out, _ = self.run([profile], df, [TransformationStep()])

        # None and pd.NA should remain unchanged (they pass through)
        result = out["status"].tolist()
        assert result[0] == "active"
        assert pd.isna(result[1])  # None becomes nan in string column
        assert result[2] == "inactive"
        assert pd.isna(result[3])  # pd.NA becomes nan in string column

    def test_validate_values_with_conditions(self) -> None:
        """validate_values respects conditions."""
        from datacleaner.core.transformations import Condition
        profile = ColumnProfile(
            source_name="status",
            data_type="string",
            transformations=[
                validate_values_transformation(
                    ["active", "inactive"],
                    on_mismatch="null",
                    conditions=[Condition(operator="==", value="active")]
                ),
            ],
        )
        df = pd.DataFrame({"status": ["active", "pending", "inactive"]})
        out, _ = self.run([profile], df, [TransformationStep()])

        # Only "active" matches condition, so "pending" and "inactive" are not checked
        # Wait - condition gates the transformation: it applies ONLY when condition is true
        # So "pending" != "active" -> condition false -> transformation not applied -> value kept
        # "inactive" != "active" -> condition false -> value kept
        assert out["status"].tolist() == ["active", "pending", "inactive"]


class TestIntegration:
    """Integration tests: rules run once, in authored order, as transformations."""

    def build_dictionary(self, profiles: list[ColumnProfile]) -> DataDictionary:
        dictionary = DataDictionary()
        for profile in profiles:
            dictionary.add_profile(profile)
        dictionary.configured = True
        return dictionary

    def run(
        self, profiles: list[ColumnProfile], df: pd.DataFrame, steps: list[PipelineStep]
    ) -> tuple[pd.DataFrame, CleaningPipeline]:
        pipeline = CleaningPipeline(self.build_dictionary(profiles))
        for step in steps:
            pipeline.add_step(step)
        return pipeline.run(df), pipeline

    def test_ordering_user_rules_then_auto_coercion(self) -> None:
        """Ordering: user clean -> user validate -> auto_coercion runs last."""
        profile = ColumnProfile(
            source_name="date_col",
            data_type="datetime",
            source_data_type="object",
            transformations=[
                Transformation(type="trim", origin=""),  # User clean
                validate_regex_transformation(  # User-authored rule
                    r"^\d{4}-\d{2}-\d{2}$", on_mismatch="flag"
                ),
            ],
        )
        df = pd.DataFrame({"date_col": [" 2024-01-01 ", "invalid", " 2023-12-31 "]})

        from datacleaner.core.suggestions import populate_coercion_transformations

        dictionary = self.build_dictionary([profile])
        populate_coercion_transformations(dictionary)

        # Verify order: trim (user) -> validate_regex (user) -> convert_type (auto_coercion)
        types = [tf.type for tf in dictionary.profiles["date_col"].transformations]
        origins = [tf.origin for tf in dictionary.profiles["date_col"].transformations]
        assert types == ["trim", "validate_regex", "convert_type"]
        assert origins == ["", "", "auto_coercion"]

        _, pipeline = self.run(
            [dictionary.profiles["date_col"]],
            df,
            [TransformationStep()],
        )

        # Exactly one rule violation: only "invalid" fails the regex.
        violations = [e for e in pipeline.audit_trail if e.get("transformation") == "validate_regex"]
        assert len(violations) == 1
        assert violations[0]["original_value"] == "invalid"

    def test_rule_runs_once_no_remediation_step(self) -> None:
        """A validate rule is applied by TransformationStep only - there is no
        separate remediation pass anymore."""
        profile = ColumnProfile(
            source_name="code",
            data_type="string",
            transformations=[
                validate_regex_transformation(r"^\d+$", on_mismatch="flag"),
            ],
        )
        df = pd.DataFrame({"code": ["1234", "abcd"]})

        out, pipeline = self.run([profile], df, [TransformationStep()])

        # flag keeps the original value
        assert out["code"].tolist() == ["1234", "abcd"]

        validate_regex_entries = [e for e in pipeline.audit_trail if e.get("transformation") == "validate_regex"]
        remediate_entries = [e for e in pipeline.audit_trail if e.get("transformation", "").startswith("remediate:")]
        assert len(validate_regex_entries) == 1  # One value flagged
        assert len(remediate_entries) == 0  # No remediation step exists

    def test_constraints_derive_from_transformations(self) -> None:
        """The constraints summary reflects the profile's constraint-type
        transformations (last one wins per kind)."""
        profile = ColumnProfile(
            source_name="status",
            data_type="string",
            transformations=[
                set_range_transformation(minimum=0, maximum=10),
                validate_values_transformation(["a", "b"], on_mismatch="flag"),
                validate_values_transformation(["a", "b", "c"], on_mismatch="flag"),
            ],
        )
        assert profile.constraints.allowed_values == ["a", "b", "c"]
        assert profile.constraints.min_value == 0
        assert profile.constraints.max_value == 10


class TestSuggestAllowedValues:
    """Tests for the explicit allowed-values suggestion helper."""

    def test_groups_case_variants_into_canonical_form(self) -> None:
        s = pd.Series(["widget", "Widget", "WIDGET", "gizmo"])
        result = suggest_allowed_values(s)
        assert result is not None
        allowed, merge_map = result
        # One canonical value per case-insensitive group; all-tie variants
        # resolve alphabetically (uppercase sorts first in ASCII).
        assert allowed == ["gizmo", "WIDGET"]
        assert sorted(merge_map["WIDGET"]) == ["WIDGET", "Widget", "widget"]
        assert merge_map["gizmo"] == ["gizmo"]

    def test_strips_whitespace_before_grouping(self) -> None:
        s = pd.Series(["widget ", " widget"])
        result = suggest_allowed_values(s)
        assert result is not None
        allowed, merge_map = result
        assert allowed == ["widget"]
        assert merge_map["widget"] == ["widget"]

    def test_most_frequent_variant_wins(self) -> None:
        s = pd.Series(["GIZMO", "gizmo", "gizmo"])
        result = suggest_allowed_values(s)
        assert result is not None
        allowed, merge_map = result
        assert allowed == ["gizmo"]
        assert sorted(merge_map["gizmo"]) == ["GIZMO", "gizmo"]

    def test_tie_breaks_alphabetically(self) -> None:
        s = pd.Series(["b", "a"])  # 1x each -> alphabetical
        result = suggest_allowed_values(s)
        assert result is not None
        allowed, _ = result
        assert allowed == ["a", "b"]

    def test_empty_series_returns_none(self) -> None:
        assert suggest_allowed_values(pd.Series([], dtype=object)) is None

    def test_all_placeholders_returns_none(self) -> None:
        assert suggest_allowed_values(pd.Series(["N/A", "NA", None])) is None

    def test_too_many_distinct_values_returns_none(self) -> None:
        s = pd.Series([f"value_{i}" for i in range(60)])
        assert suggest_allowed_values(s) is None

    def test_single_value_returns_itself(self) -> None:
        s = pd.Series(["only", " only "])
        result = suggest_allowed_values(s)
        assert result is not None
        allowed, merge_map = result
        assert allowed == ["only"]
        assert merge_map == {"only": ["only"]}


if __name__ == "__main__":
    pytest.main([__file__, "-v"])