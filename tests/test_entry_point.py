"""Regression tests for the Streamlit entry point's import behavior.

Streamlit executes the entry script under module name ``__main__``. If importing
the ``datacleaner.ui`` package re-imports the entry script as a module
(``datacleaner.ui.streamlit_app``), any module-level ``main()`` call in the
script renders the whole app a second time inside the same script run, crashing
with StreamlitDuplicateElementKey (duplicate key 'data_file_uploader').

The pytest suite normally masks this failure mode: collecting the test modules
pre-imports ``datacleaner.ui.streamlit_app``, so AppTest runs hit the
sys.modules cache and the script is never re-executed. These tests evict the
cached UI modules first, replicating the production import chain of a fresh
``streamlit run``.
"""

import sys
from pathlib import Path
from types import ModuleType

from streamlit.testing.v1 import AppTest

APP_PATH = str(Path(__file__).parent.parent / "src" / "datacleaner" / "ui" / "streamlit_app.py")


def _evict_ui_modules() -> dict[str, ModuleType]:
    """Remove cached datacleaner.ui* modules, returning a snapshot to restore."""
    prefix = "datacleaner.ui"
    snapshot = {k: v for k, v in sys.modules.items() if k == prefix or k.startswith(prefix + ".")}
    for key in snapshot:
        sys.modules.pop(key, None)
    return snapshot


def _restore_ui_modules(snapshot: dict[str, ModuleType]) -> None:
    """Drop any datacleaner.ui* modules imported during the test, then restore."""
    for key in list(sys.modules):
        if key == "datacleaner.ui" or key.startswith("datacleaner.ui."):
            sys.modules.pop(key, None)
    sys.modules.update(snapshot)


def test_entry_script_renders_once_without_import_cycle() -> None:
    """Entry script must run cleanly when datacleaner.ui is not pre-imported."""
    snapshot = _evict_ui_modules()
    try:
        at = AppTest.from_file(APP_PATH)
        at.run()
        assert not at.exception, (
            f"entry script raised: {at.exception[0].value if at.exception else ''}"
        )
        # Data uploader + disabled dictionary uploader
        assert len(at.file_uploader) >= 1
    finally:
        _restore_ui_modules(snapshot)


def test_importing_ui_package_does_not_import_entry_script() -> None:
    """Importing datacleaner.ui must not execute the entry script as a module."""
    snapshot = _evict_ui_modules()
    try:
        import datacleaner.ui  # noqa: F401

        assert "datacleaner.ui.streamlit_app" not in sys.modules
    finally:
        _restore_ui_modules(snapshot)
