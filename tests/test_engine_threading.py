"""Regression tests for the engine hand-off from pipeline to steps.

The EngineAdapter used to live behind a module-level global that
``CleaningPipeline(adapter=...)`` silently failed to update. These tests pin
the real contract: the pipeline holds the chosen engine and hands it to every
step's ``apply``, so passing a custom adapter has a visible effect.

Note: the ``cast`` calls in ``RecordingEngine`` exist because mypy resolves
``datacleaner.*`` imports to ``Any`` when checking ``tests/`` (the ``src``
layout is invisible to mypy outside the ``src/`` tree).
"""

from typing import cast

import pandas as pd

from datacleaner.adapters import pandas_adapter
from datacleaner.adapters.pandas_adapter import PandasAdapter
from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary, Transformation
from datacleaner.core.execution import EngineAdapter
from datacleaner.core.pipeline import CleaningPipeline
from datacleaner.core.steps import TransformationStep, TypeConversion


class RecordingEngine(EngineAdapter):
    """EngineAdapter test double: behaves like pandas and records every call."""

    def __init__(self) -> None:
        self.convert_calls: list[tuple[str, str]] = []
        self.missing_calls = 0

    def is_missing(self, series: pd.Series) -> pd.Series:
        self.missing_calls += 1
        return cast(pd.Series, pandas_adapter.is_missing(series))

    def convert_column(self, series: pd.Series, data_type: str) -> pd.Series:
        self.convert_calls.append((str(series.name), data_type))
        return cast(pd.Series, pandas_adapter.convert_column(series, data_type))

    def parse_boolean(self, value: object) -> bool:
        return cast(bool, pandas_adapter.parse_boolean(value))


def _integer_dictionary() -> DataDictionary:
    dictionary = DataDictionary()
    dictionary.add_profile(
        ColumnProfile(source_name="Age", standardized_name="age", data_type="integer")
    )
    return dictionary


class TestEngineHandOff:
    def test_pipeline_hands_its_engine_to_steps(self) -> None:
        engine = RecordingEngine()
        pipeline = CleaningPipeline(_integer_dictionary(), adapter=engine)
        pipeline.add_step(TypeConversion())

        cleaned = pipeline.run(pd.DataFrame({"Age": ["1.5", "2"]}))

        assert ("Age", "integer") in engine.convert_calls
        assert engine.missing_calls > 0
        assert cleaned["Age"].tolist() == [1, 2]

    def test_engine_reaches_transformation_step_helpers(self) -> None:
        # fill_null's mean strategy resolves its statistic through the engine's
        # is_missing primitive deep inside TransformationStep.
        engine = RecordingEngine()
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="Score",
                standardized_name="score",
                data_type="float",
                transformations=[Transformation(type="fill_null", params={"strategy": "mean"})],
            )
        )
        pipeline = CleaningPipeline(dictionary, adapter=engine)
        pipeline.add_step(TransformationStep())

        cleaned = pipeline.run(pd.DataFrame({"Score": [1.0, None, 3.0]}))

        assert ("Score", "float") in engine.convert_calls
        assert engine.missing_calls >= 2
        assert cleaned["Score"].tolist() == [1.0, 2.0, 3.0]

    def test_default_engine_is_pandas(self) -> None:
        pipeline = CleaningPipeline(_integer_dictionary())
        assert isinstance(pipeline.adapter, PandasAdapter)

    def test_explicit_pandas_run_matches_default_run(self) -> None:
        df = pd.DataFrame({"Age": ["1.5", "2", "hello"]})
        default = CleaningPipeline(_integer_dictionary())
        default.add_step(TypeConversion())
        explicit = CleaningPipeline(_integer_dictionary(), adapter=PandasAdapter())
        explicit.add_step(TypeConversion())

        pd.testing.assert_frame_equal(explicit.run(df.copy()), default.run(df.copy()))

    def test_clone_preserves_the_engine(self) -> None:
        engine = RecordingEngine()
        pipeline = CleaningPipeline(_integer_dictionary(), adapter=engine)

        cloned = pipeline.clone()

        assert cloned.adapter is engine
