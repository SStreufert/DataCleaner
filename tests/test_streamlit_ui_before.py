"""Tests for the Streamlit UI: file upload and auto-profile display."""

import io
from pathlib import Path

import pandas as pd
import pytest

from datacleaner.core.data_dictionary import (
    ColumnProfile,
    DataDictionary,
)
from datacleaner.core.transformations import (
    set_range_transformation,
    validate_regex_transformation,
    validate_values_transformation,
)
from datacleaner.ui.streamlit_app import (
    UserUpload,
    profile_rows,
)

FIXTURE = Path(__file__).parent / "fixtures" / "messy_students.csv"
APP_PATH = str(Path(__file__).parent.parent / "src" / "datacleaner" / "ui" / "streamlit_app.py")


class FakeUpload:
    """Minimal stand-in for streamlit's UploadedFile."""

    def __init__(self, name: str, content: bytes) -> None:
        self.name = name
        self._content = content

    def getvalue(self) -> bytes:
        return self._content


class TestUserUploadRead:
    def test_reads_csv_into_dataframe(self) -> None:
        content = b"name,age\nalice,30\nbob,25\n"

        df = UserUpload.read(FakeUpload("people.csv", content))

        assert list(df.columns) == ["name", "age"]
        assert len(df) == 2

    def test_reads_parquet_into_dataframe(self) -> None:
        source = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
        buf = io.BytesIO()
        source.to_parquet(buf)

        df = UserUpload.read(FakeUpload("people.parquet", buf.getvalue()))

        pd.testing.assert_frame_equal(df, source)

    def test_reads_json_into_dataframe(self) -> None:
        content = b'[{"name": "alice", "age": 30}, {"name": "bob", "age": 25}]'

        df = UserUpload.read(FakeUpload("people.json", content))

        assert list(df.columns) == ["name", "age"]
        assert len(df) == 2

    def test_rejects_unsupported_extension(self) -> None:
        with pytest.raises(ValueError):
            UserUpload.read(FakeUpload("data.xlsx", b"..."))


class TestProfileRows:
    def test_builds_one_row_per_profile(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(ColumnProfile(source_name="Age", data_type="integer"))
        dictionary.add_profile(ColumnProfile(source_name="GPA", data_type="float"))

        rows = profile_rows(dictionary)

        assert len(rows) == 2
        assert {row["Column"] for row in rows} == {"Age", "GPA"}

    def test_includes_title_unit_and_constraints(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="GPA",
                description="Grade point average",
                unit="points",
                data_type="float",
                transformations=[set_range_transformation(minimum=0.0, maximum=4.0)],
            )
        )

        row = profile_rows(dictionary)[0]

        assert row["Column"] == "GPA"
        assert row["Title"] == "Grade point average"
        assert row["Unit"] == "points"
        assert "0.0" in row["Constraints"]
        assert "4.0" in row["Constraints"]

    def test_title_falls_back_to_column_name(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(ColumnProfile(source_name="Age"))

        row = profile_rows(dictionary)[0]

        assert row["Title"] == "Age"

    def test_regex_and_allowed_values_are_rendered(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(
            ColumnProfile(
                source_name="Status",
                data_type="string",
                transformations=[
                    validate_values_transformation(["active", "inactive"], on_mismatch="flag"),
                ],
            )
        )
        dictionary.add_profile(
            ColumnProfile(
                source_name="Phone",
                data_type="string",
                transformations=[
                    validate_regex_transformation(
                        r"^\+?\d{1,3}[-\s]?\d{3,4}[-\s]?\d{4}$", on_mismatch="flag"
                    ),
                ],
            )
        )

        status_row = profile_rows(dictionary)[0]
        phone_row = profile_rows(dictionary)[1]

        assert "active" in status_row["Constraints"]
        assert "inactive" in status_row["Constraints"]
        assert "regex" in phone_row["Constraints"]

    def test_unconstrained_column_shows_none(self) -> None:
        dictionary = DataDictionary()
        dictionary.add_profile(ColumnProfile(source_name="Name", data_type="string"))

        row = profile_rows(dictionary)[0]

        assert row["Constraints"] == "none"


