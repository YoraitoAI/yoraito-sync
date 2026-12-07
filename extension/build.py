"""Build the Yoraito Sync Claude Desktop extension for the current platform.

Prerequisites: the ``mcpb`` build extra and Node.js (for the mcpb CLI). From the
repository root:

    uv sync --extra mcpb
    uv run --no-sync --with "pyinstaller>=6" python extension/build.py

The result is ``extension/build/yoraito-sync-<version>.mcpb``. Build on macOS
for the macOS bundle and on Windows for the Windows bundle; PyInstaller does not
cross-compile.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"


def main() -> None:
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    version = manifest["version"]

    shutil.rmtree(BUILD, ignore_errors=True)
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm",
         "--distpath", str(BUILD / "dist"), "--workpath", str(BUILD / "work"),
         str(ROOT / "yoraito-sync-mcp.spec")],
        cwd=ROOT, check=True,
    )

    server = BUILD / "dist" / "yoraito-sync-mcp"
    if not server.is_dir():
        raise SystemExit(f"PyInstaller did not produce {server}")
    bundle = BUILD / "bundle"
    shutil.copytree(server, bundle / "server")
    shutil.copy2(ROOT / "manifest.json", bundle / "manifest.json")
    shutil.copy2(ROOT / "icon.png", bundle / "icon.png")

    output = BUILD / f"yoraito-sync-{version}.mcpb"
    npx = "npx.cmd" if os.name == "nt" else "npx"
    subprocess.run([npx, "--yes", "@anthropic-ai/mcpb", "pack", str(bundle), str(output)], check=True)
    print(f"Built {output}")


if __name__ == "__main__":
    main()
