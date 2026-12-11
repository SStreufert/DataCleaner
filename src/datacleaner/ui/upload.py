"""File upload handling for the Streamlit UI."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Protocol, cast

import pandas as pd
import streamlit as st

from datacleaner.ui.session import current


class UploadedFileLike(Protocol):
    """Minimal interface of an uploaded file, matching streamlit's UploadedFile."""

    name: str

    def getvalue(self) -> bytes:
        """Return the uploaded file's raw bytes."""
        ...


@st.cache_data(show_spinner=False, ttl="1h", max_entries=4)
def _excel_sheet_names(content: bytes) -> tuple[str, ...]:
    """Return the sheet names of an .xlsx workbook, parsed once per upload.

    The sheet picker renders on every rerun; parsing the workbook each time
    was wasted work on large files.
    """
    with pd.ExcelFile(io.BytesIO(content)) as xl:
        return tuple(str(name) for name in xl.sheet_names)


class UserUpload:
    """File upload widget for the raw data file (CSV, Parquet, JSON, Excel)."""

    SUPPORTED_TYPES = ("csv", "parquet", "json", "xlsx")

    def render(self) -> UploadedFileLike | None:
        """Render the file uploader (plus Excel sheet picker) and return the upload.

        Returns ``None`` when no file is selected yet.
        """
        uploaded = cast(
            UploadedFileLike | None,
            st.file_uploader(
                "Upload a data file (CSV, Parquet, JSON, or Excel)",
                type=self.SUPPORTED_TYPES,
                key="data_file_uploader",
            ),
        )

        # Show sheet selector for Excel files
        if uploaded is not None:
            suffix = Path(uploaded.name).suffix.lower()
            if suffix == ".xlsx":
                sheet_names = _excel_sheet_names(uploaded.getvalue())

                # Reset sheet selection on new file
                if current().loaded_file_name != uploaded.name:
                    st.session_state["selected_sheet"] = sheet_names[0] if sheet_names else None

                selected = st.selectbox(
                    "Select sheet",
                    options=sheet_names,
                    index=sheet_names.index(st.session_state.get("selected_sheet", sheet_names[0]))
                    if st.session_state.get("selected_sheet") in sheet_names else 0,
                    key="excel_sheet_selector",
                )
                st.session_state["selected_sheet"] = selected

        return uploaded

    @staticmethod
    def read(uploaded: UploadedFileLike) -> pd.DataFrame:
        """Read an uploaded file into a DataFrame based on its extension."""
        suffix = Path(uploaded.name).suffix.lower()
        content = uploaded.getvalue()
        if suffix == ".csv":
            df = pd.read_csv(io.BytesIO(content))
        elif suffix == ".parquet":
            df = pd.read_parquet(io.BytesIO(content))
        elif suffix == ".json":
            df = pd.read_json(io.BytesIO(content))
        elif suffix == ".xlsx":
            sheet_name = st.session_state.get("selected_sheet", 0)
            df = pd.read_excel(io.BytesIO(content), sheet_name=sheet_name)
        else:
            raise ValueError(f"unsupported file type: {suffix or uploaded.name!r}")

        # Convert object-dtype columns to string to avoid Arrow serialization issues
        # with mixed-type columns (e.g., StockCode with both numeric and alphanumeric values)
        for col in df.select_dtypes(include=["object"], exclude=["str"]).columns:
            df[col] = df[col].astype(str)

        return df
