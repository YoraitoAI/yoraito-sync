"""The install key as a user-only file, for the desktop extension.

The keychain is the primary store. A Claude Desktop extension is a separate
binary, and macOS treats it as a different application: asking Keychain for the
Sync key can block on an invisible prompt. The app therefore also writes the
same key to ``~/.yoraito/sync/install-key`` with mode 0600. The MCP server reads
that file first; the CLI and the Excel client keep using the keychain.

The file is only readable by the operating-system user who runs Sync. Deleting
it makes MCP fall back to Keychain.
"""

from __future__ import annotations

import os
from pathlib import Path

from yoraito_core.paths import app_dir

from . import APP


def path() -> Path:
    return app_dir(APP) / "install-key"


def read() -> str | None:
    try:
        value = path().read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None


def write(key: str) -> None:
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        current = target.read_text(encoding="utf-8").strip()
    except OSError:
        current = None
    if current == key:
        return
    target.write_text(key, encoding="utf-8")
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
