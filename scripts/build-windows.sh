#!/usr/bin/env bash
# Builds dist/yoraito-sync.exe and, when Inno Setup is installed, dist/yoraito-sync-setup.exe.
# Run on Windows from Git Bash, from any folder. Needs uv; any failing step stops the build.

set -euo pipefail
cd "$(dirname "$0")/.."

echo "=== 1/3 Install the app with its GUI extra (versions from uv.lock) ==="
uv sync --extra gui

echo "=== 2/3 Build dist/yoraito-sync.exe with PyInstaller ==="
uv run --no-sync --with "pyinstaller>=6" pyinstaller packaging/yoraito-sync.spec --clean --noconfirm

echo "=== 3/3 Build the installer with Inno Setup ==="
ISCC="$(command -v iscc)" || ISCC=""
for candidate in "/c/Program Files (x86)/Inno Setup 6/ISCC.exe" "${LOCALAPPDATA:-}/Programs/Inno Setup 6/ISCC.exe"; do
    if [ -z "$ISCC" ] && [ -f "$candidate" ]; then
        ISCC="$candidate"
    fi
done
if [ -n "$ISCC" ]; then
    "$ISCC" packaging/yoraito-sync.iss
    echo "Installer: dist/yoraito-sync-setup.exe"
else
    echo "Inno Setup (ISCC.exe) not found, so no installer was built. Get it from https://jrsoftware.org/isdl.php"
fi

echo "App: dist/yoraito-sync.exe"
