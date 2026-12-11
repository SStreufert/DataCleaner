"""End-to-end tests for the remaining v1 actions via CleaningPipeline.run (ticket #54).

Primary seam from the spec: build a DataDictionary containing transformations and
conditions, run ``CleaningPipeline.run``, and assert on the cleaned output and the
audit trail. Only external behavior is asserted, not internal step internals.
"""

import pandas as pd
import pytest

from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary
from datacleaner.core.pipeline import CleaningPipeline
from datacleaner.core.steps import TransformationStep
from datacleaner.core.transformations import Condition, Transformation


def build(profiles: list[ColumnProfile], df: pd.DataFrame) -> tuple[pd.DataFrame, CleaningPipeline]:
    dictionary = DataDictionary()
    for profile in profiles:
        dictionary.add_profile(profile)
    dictionary.configured = True
    pipeline = CleaningPipeline(dictionary)
    pipeline.add_step(TransformationStep())
    return pipeline.run(df), pipeline


class TestChangeCase:
    @pytest.mark.parametrize(
        "mode,expected",
        [
            ("upper", ["ABC DEF", "GHI"]),
            ("lower", ["abc def", "ghi"]),
            ("title", ["Abc Def", "Ghi"]),
            ("sentence", ["Abc def", "Ghi"]),
        ],
    )
    def test_change_case_modes(self, mode: str, expected: list[str]) -> None:
        profile = ColumnProfile(
            source_name="name", transformations=[Transformation(type="change_case", params={"mode": mode})]
        )
        df = pd.DataFrame({"name": ["abc def", "ghi"]})
        out, _ = build([profile], df)
        assert out["name"].tolist() == expected

    def test_change_case_is_conditional(self) -> None:
        profile = ColumnProfile(
            source_name="name",
            transformations=[
                Transformation(
                    type="change_case",
                    params={"mode": "upper"},
                    conditions=[Condition(operator="is_not_null")],
                )
            ],
        )
        df = pd.DataFrame({"name": ["abc", None]})
        out, _ = build([profile], df)
        assert out.at[0, "name"] == "ABC"
        assert pd.isna(out.at[1, "name"])


class TestDropColumn:
    def test_drop_column_removes_column_and_audits(self) -> None:
        profile = ColumnProfile(source_name="junk", transformations=[Transformation(type="drop_column")])
        df = pd.DataFrame({"keep": [1, 2], "junk": ["x", "y"]})
        out, pipeline = build([profile, ColumnProfile(source_name="keep")], df)
        assert "junk" not in out.columns
        assert "keep" in out.columns
        assert any(
            e["transformation"] == "drop_column" and e["column"] == "junk"
            for e in pipeline.audit_trail
        )


class TestFillNullValue:
    def test_fill_null_value_replaces_missing(self) -> None:
        profile = ColumnProfile(
            source_name="note",
            transformations=[Transformation(type="fill_null", params={"strategy": "value", "value": "MISSING"})],
        )
        df = pd.DataFrame({"note": ["a", None, "c"]})
        out, _ = build([profile], df)
        assert out["note"].tolist() == ["a", "MISSING", "c"]


class TestFillNullStatistic:
    @pytest.mark.parametrize("strategy,expected", [("mean", 3.0), ("median", 3.0), ("mode", 3)])
    def test_fill_null_statistic_imputes_and_records(self, strategy: str, expected: float) -> None:
        profile = ColumnProfile(
            source_name="num", transformations=[Transformation(type="fill_null", params={"strategy": strategy})]
        )
        df = pd.DataFrame({"num": [1, 3, 3, 5, None, None]})
        out, pipeline = build([profile], df)

        filled = out["num"].tolist()
        assert filled[4] == expected
        assert filled[5] == expected

        reasons = [
            e["reason"]
            for e in pipeline.audit_trail
            if e["transformation"] == "fill_null" and e["action"] == "transformed"
        ]
        assert reasons, "expected fill_null audit entries"
        assert all(f"strategy={strategy}" in reason for reason in reasons)
        assert any(str(expected) in reason for reason in reasons)

    def test_fill_null_statistic_computed_after_prior_transforms(self) -> None:
        profile = ColumnProfile(
            source_name="num",
            transformations=[
                Transformation(type="set_range", params={"min": 0, "max": 10, "min_policy": "clip", "max_policy": "clip"}),
                Transformation(type="fill_null", params={"strategy": "median"}),
            ],
        )
        df = pd.DataFrame({"num": [100, 2, 4, None]})
        out, _ = build([profile], df)
        # median of [10, 2, 4] is 4.0
        assert out.at[3, "num"] == 4.0

    def test_fill_null_all_missing_warns_and_keeps_original(self) -> None:
        profile = ColumnProfile(
            source_name="num", transformations=[Transformation(type="fill_null", params={"strategy": "mean"})]
        )
        df = pd.DataFrame({"num": [None, None]})
        out, pipeline = build([profile], df)
        assert out["num"].isna().all()
        assert any(w["transformation"] == "fill_null" for w in pipeline.warnings)


class TestRound:
    def test_round_to_decimals(self) -> None:
        profile = ColumnProfile(
            source_name="pi", transformations=[Transformation(type="round", params={"decimals": 2})]
        )
        df = pd.DataFrame({"pi": ["3.14159", "2.71828"]})
        out, _ = build([profile], df)
        assert out["pi"].tolist() == [3.14, 2.72]

    def test_round_default_zero(self) -> None:
        profile = ColumnProfile(source_name="n", transformations=[Transformation(type="round")])
        df = pd.DataFrame({"n": ["1.6", "2.4"]})
        out, _ = build([profile], df)
        assert out["n"].tolist() == [2, 2]


class TestSetRange:
    def test_set_range_bounds(self) -> None:
        profile = ColumnProfile(
            source_name="score", transformations=[Transformation(type="set_range", params={"min": 0, "max": 100, "min_policy": "clip", "max_policy": "clip"})]
        )
        df = pd.DataFrame({"score": [50, 150, -5, 75]})
        out, _ = build([profile], df)
        assert out["score"].tolist() == [50, 100, 0, 75]

    def test_set_range_single_bound(self) -> None:
        profile = ColumnProfile(
            source_name="score", transformations=[Transformation(type="set_range", params={"min": 0, "min_policy": "clip"})]
        )
        df = pd.DataFrame({"score": [-3, 5, 12]})
        out, _ = build([profile], df)
        assert out["score"].tolist() == [0, 5, 12]

    def test_set_range_null_policy(self) -> None:
        profile = ColumnProfile(
            source_name="score", transformations=[Transformation(type="set_range", params={"min": 0, "max": 100, "min_policy": "null", "max_policy": "null"})]
        )
        df = pd.DataFrame({"score": [50, 150, -5, 75]})
        out, _ = build([profile], df)
        # Values outside range become None
        assert out["score"].tolist() == [50, None, None, 75]

    def test_set_range_value_policy(self) -> None:
        profile = ColumnProfile(
            source_name="score", transformations=[Transformation(type="set_range", params={"min": 0, "max": 100, "min_policy": "value", "max_policy": "value", "min_value": -999, "max_value": 999})]
        )
        df = pd.DataFrame({"score": [50, 150, -5, 75]})
        out, _ = build([profile], df)
        # Values outside range become custom values
        assert out["score"].tolist() == [50, 999, -999, 75]


class TestRegexReplace:
    def test_regex_replace_strips_currency(self) -> None:
        profile = ColumnProfile(
            source_name="amt",
            transformations=[
                Transformation(type="regex_replace", params={"pattern": r"[$,]", "replacement": ""})
            ],
        )
        df = pd.DataFrame({"amt": ["$1,000", "$2,500", "free"]})
        out, _ = build([profile], df)
        assert out["amt"].tolist() == ["1000", "2500", "free"]


class TestConditionAndCombination:
    def test_multiple_conditions_combine_with_and(self) -> None:
        profile = ColumnProfile(
                        source_name="num",
            transformations=[
                Transformation(
                    type="change_case",
                    params={"mode": "upper"},
                    conditions=[Condition(operator=">", value=5), Condition(operator="<", value=20)],
                )
            ],
        )
        df = pd.DataFrame({"num": ["1", "10", "abc"]})
        out, _ = build([profile], df)
        assert out.at[0, "num"] == "1"
        assert out.at[1, "num"] == "10"
        assert out.at[2, "num"] == "abc"

    def test_no_condition_always_applies(self) -> None:
        profile = ColumnProfile(
            source_name="name", transformations=[Transformation(type="change_case", params={"mode": "upper"})]
        )
        df = pd.DataFrame({"name": ["a", None, "b"]})
        out, _ = build([profile], df)
        assert out.at[0, "name"] == "A"
        assert pd.isna(out.at[1, "name"])
        assert out.at[2, "name"] == "B"


class TestValidateRegex:
    def test_validate_regex_flag_policy(self) -> None:
        """Flag policy: keep values but record violations in audit."""
        profile = ColumnProfile(
            source_name="zip",
            transformations=[Transformation(type="validate_regex", params={"pattern": r"^\d{5}$", "on_mismatch": "flag"})],
        )
        df = pd.DataFrame({"zip": ["12345", "1234", "abcde", "67890"]})
        out, pipeline = build([profile], df)
        # Values unchanged
        assert out["zip"].tolist() == ["12345", "1234", "abcde", "67890"]
        # Violations recorded in audit
        violations = [e for e in pipeline.audit_trail if e["transformation"] == "validate_regex"]
        assert len(violations) == 2  # "1234" and "abcde"
        assert all(v["action"] == "transformed" for v in violations)
        assert all("validate_regex" in v["reason"] for v in violations)

    def test_validate_regex_null_policy(self) -> None:
        """Null policy: replace non-matching values with None."""
        profile = ColumnProfile(
            source_name="zip",
            transformations=[Transformation(type="validate_regex", params={"pattern": r"^\d{5}$", "on_mismatch": "null"})],
        )
        df = pd.DataFrame({"zip": ["12345", "1234", "abcde", "67890"]})
        out, _ = build([profile], df)
        result = out["zip"].tolist()
        assert result[0] == "12345"
        assert pd.isna(result[1])
        assert pd.isna(result[2])
        assert result[3] == "67890"

    def test_validate_regex_replace_policy(self) -> None:
        """Replace policy: replace non-matching values with replacement string."""
        profile = ColumnProfile(
            source_name="zip",
            transformations=[Transformation(type="validate_regex", params={"pattern": r"^\d{5}$", "on_mismatch": "replace", "replacement": "INVALID"})],
        )
        df = pd.DataFrame({"zip": ["12345", "1234", "abcde", "67890"]})
        out, _ = build([profile], df)
        assert out["zip"].tolist() == ["12345", "INVALID", "INVALID", "67890"]

    def test_validate_regex_drop_policy(self) -> None:
        """Drop policy: mark rows with non-matching values for dropping."""
        profile = ColumnProfile(
            source_name="zip",
            transformations=[Transformation(type="validate_regex", params={"pattern": r"^\d{5}$", "on_mismatch": "drop"})],
        )
        df = pd.DataFrame({"zip": ["12345", "1234", "abcde", "67890"]})
        out, pipeline = build([profile], df)
        # Rows with violations should be dropped
        assert len(out) == 2  # Only "12345" and "67890" remain
        assert out["zip"].tolist() == ["12345", "67890"]
        # Check audit has dropped entries
        dropped = [e for e in pipeline.audit_trail if e["action"] == "dropped"]
        assert len(dropped) == 2

    def test_validate_regex_with_conditions(self) -> None:
        """Validate regex with conditions - only validate when condition matches."""
        profile = ColumnProfile(
            source_name="code",
            transformations=[
                Transformation(
                    type="validate_regex",
                    params={"pattern": r"^[A-Z]{3}$", "on_mismatch": "null"},
                    conditions=[Condition(operator="is_not_null")],
                )
            ],
        )
        df = pd.DataFrame({"code": ["ABC", "AB", None, "XYZ"]})
        out, _ = build([profile], df)
        result = out["code"].tolist()
        assert result[0] == "ABC"
        assert pd.isna(result[1])
        assert pd.isna(result[2])
        assert result[3] == "XYZ"

    def test_validate_regex_missing_values_pass(self) -> None:
        """Missing values should pass validation (not treated as violations)."""
        profile = ColumnProfile(
            source_name="zip",
            transformations=[Transformation(type="validate_regex", params={"pattern": r"^\d{5}$", "on_mismatch": "null"})],
        )
        df = pd.DataFrame({"zip": ["12345", None, "", "67890"]})
        out, _ = build([profile], df)
        result = out["zip"].tolist()
        # None and empty string are missing placeholders, should pass
        assert result[0] == "12345"
        assert pd.isna(result[1])
        assert result[2] == ""
        assert result[3] == "67890"
