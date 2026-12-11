"""Smoke tests verifying the bootstrap package layout."""

import datacleaner
from datacleaner import adapters, core, ui


def test_package_version() -> None:
    assert datacleaner.__version__ == "0.1.0"


def test_subpackages_importable() -> None:
    assert core.__name__ == "datacleaner.core"
    assert adapters.__name__ == "datacleaner.adapters"
    assert ui.__name__ == "datacleaner.ui"


def test_core_public_api_resolves() -> None:
    missing = [name for name in core.__all__ if not hasattr(core, name)]
    assert missing == []


def test_adapters_public_api_resolves() -> None:
    missing = [name for name in adapters.__all__ if not hasattr(adapters, name)]
    assert missing == []
