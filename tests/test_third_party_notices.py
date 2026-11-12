"""packaging/third_party_notices.py: the licence notices the installer ships next to the exe."""

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def notices():
    spec = importlib.util.spec_from_file_location("third_party_notices", ROOT / "packaging" / "third_party_notices.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up there
    spec.loader.exec_module(module)
    return module


def test_every_runtime_package_is_listed_with_a_licence(notices):
    items = {c.name.lower(): c for c in notices.components()}
    for name in ("fastapi", "uvicorn", "httpx", "duckdb", "pyarrow", "mcp", "keyring", "pystray", "pillow", "certifi"):
        assert name in items, name
    assert not any(name.startswith("yoraito") for name in items)  # Yoraito's own packages aren't third-party
    assert "LGPL" in items["pystray"].licence and "MPL" in items["certifi"].licence
    assert items["pystray"].texts and items["certifi"].texts  # the licences that come with conditions
    for c in items.values():
        assert c.licence, c.name  # on Windows every package also has its licence text; see the build's file


def test_test_tools_are_not_listed(notices):
    names = {c.name.lower() for c in notices.components()}
    assert not names & {"pytest", "setuptools", "pip", "ruff"}


def test_the_file(notices, tmp_path):
    out = tmp_path / "THIRD-PARTY-NOTICES.txt"
    notices.main(["third_party_notices.py", str(out)])
    text = out.read_text(encoding="utf-8")
    assert text.startswith("Third-party software in Yoraito Sync ")
    for bundled in ("Python Software Foundation", "Tcl/Tk", "PyInstaller bootloader"):
        assert bundled in text
    assert "https://github.com/moses-palmer/pystray" in text
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in text  # pystray's licence text itself, not only its name
