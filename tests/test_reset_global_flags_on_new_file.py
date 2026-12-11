"""When a new source file is loaded, the global settings flags

('Remove duplicate rows', 'Standardize column names',
 and 'Automatically coerce raw types to inferred types')
must be reset to their default values.
"""

from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

APP_PATH = str(
    Path(__file__).parent.parent / "src" / "datacleaner" / "ui" / "streamlit_app.py"
)

CSV_A = "alpha.csv"
CSV_B = "beta.csv"


def _csv_bytes() -> bytes:
    df = pd.DataFrame({"col1": [1, 2, 3], "col2": ["x", "y", "z"]})
    return df.to_csv(index=False).encode("utf-8")


def _load(at: AppTest, name: str) -> None:
    at.file_uploader[0].set_value((name, _csv_bytes(), "text/csv"))
    at.run()
    assert not at.exception


def _set_checkbox(at: AppTest, key: str, value: bool) -> None:
    for box in at.checkbox:
        if box.key == key:
            if value:
                box.check()
            else:
                box.uncheck()
            return
    raise AssertionError(f"checkbox {key!r} not found")


class TestResetGlobalFlagsOnNewFile:
    def test_flags_reset_to_default_on_new_file(self) -> None:
        at = AppTest.from_file(APP_PATH)
        at.run()
        assert not at.exception

        # Load the first source file
        _load(at, CSV_A)
        assert at.session_state["loaded_data_file_name"] == CSV_A

        # Enable all global settings flags
        _set_checkbox(at, "deduplicate_checkbox", True)
        at.run()
        _set_checkbox(at, "standardize_columns_checkbox", True)
        at.run()
        _set_checkbox(at, "auto_type_coercion_checkbox", True)
        at.run()

        assert at.session_state["deduplicate"] is True
        assert at.session_state["standardize_columns"] is True
        assert at.session_state["auto_type_coercion"] is True

        # Load a different (new) source file
        _load(at, CSV_B)
        assert at.session_state["loaded_data_file_name"] == CSV_B

        # Flags must be reset to their default values
        assert at.session_state["deduplicate"] is False
        assert at.session_state["standardize_columns"] is False
        assert at.session_state["auto_type_coercion"] is False
