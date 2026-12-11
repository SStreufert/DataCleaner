"""Tests for Excel file upload with sheet selection."""

from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

FIXTURE = Path(__file__).parent / "fixtures" / "test_excel_small.xlsx"
APP_PATH = str(Path(__file__).parent.parent / "src" / "datacleaner" / "ui" / "streamlit_app.py")


class TestExcelUpload:
    def test_excel_file_appears_in_uploader(self) -> None:
        at = AppTest.from_file(APP_PATH)
        at.run()
        uploader = at.file_uploader[0]
        assert ".xlsx" in uploader.allowed_type

    def _load_excel(self, at: AppTest) -> None:
        at.run()
        assert not at.exception
        at.file_uploader[0].set_value((
            FIXTURE.name, FIXTURE.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ))
        at.run()
        assert not at.exception

    def test_load_first_sheet_by_default(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load_excel(at)
        df = at.session_state["df"]
        assert isinstance(df, pd.DataFrame)
        assert len(df) > 0

    def test_sheet_selector_appears_for_excel(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load_excel(at)
        # Sheet selector should appear
        assert at.selectbox(key="excel_sheet_selector") is not None

    def test_can_select_different_sheet(self) -> None:
        at = AppTest.from_file(APP_PATH)
        self._load_excel(at)

        # Get available sheets
        sheet_selector = at.selectbox(key="excel_sheet_selector")
        if len(sheet_selector.options) > 1:
            # Select second sheet
            at.session_state["excel_sheet_selector"] = sheet_selector.options[1]
            at.run()
            df = at.session_state["df"]
            assert isinstance(df, pd.DataFrame)
            assert len(df) > 0