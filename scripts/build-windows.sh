#!/usr/bin/env bash
# Builds dist/yoraito-sync.exe and, when Inno Setup is installed, dist/yoraito-sync-setup.exe.
# Run on Windows from Git Bash, from any folder. Needs uv; any failing step stops the build.

set -euo pipefail
cd "$(dirname "$0")/.."

echo "=== 1/4 Install the app with its GUI extra (versions from uv.lock) ==="
uv sync --extra gui

echo "=== 2/4 Build dist/yoraito-sync.exe with PyInstaller ==="
uv run --no-sync --with "pyinstaller>=6" pyinstaller packaging/yoraito-sync.spec --clean --noconfirm

echo "=== 3/4 Write dist/THIRD-PARTY-NOTICES.txt (the bundled packages and their licences) ==="
uv run --no-sync python packaging/third_party_notices.py dist/THIRD-PARTY-NOTICES.txt

echo "=== 4/4 Build the installer with Inno Setup ==="
# The version shown in the installer and in Apps & features: APP_VERSION if set (CI sets it from
# the tag), else the version in pyproject.toml.
APP_VERSION="${APP_VERSION:-$(uv run --no-sync python -c "import tomllib; print(tomllib.load(open('pyproject.toml', 'rb'))['project']['version'])")}"
ISCC="$(command -v iscc)" || ISCC=""
for candidate in "/c/Program Files (x86)/Inno Setup 6/ISCC.exe" "${LOCALAPPDATA:-}/Programs/Inno Setup 6/ISCC.exe"; do
    if [ -z "$ISCC" ] && [ -f "$candidate" ]; then
        ISCC="$candidate"
    fi
done
if [ -n "$ISCC" ]; then
    # Git Bash rewrites arguments that start with "/" into Windows paths; ISCC's /D switch must reach it as is.
    MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL="*" "$ISCC" "/DAppVersion=$APP_VERSION" packaging/yoraito-sync.iss
    echo "Installer: dist/yoraito-sync-setup.exe (version $APP_VERSION)"
elif [ "${REQUIRE_INSTALLER:-0}" = "1" ]; then
    echo "Inno Setup (ISCC.exe) not found and REQUIRE_INSTALLER=1." >&2
    exit 1
else
    echo "Inno Setup (ISCC.exe) not found, so no installer was built. Install it with: winget install JRSoftware.InnoSetup"
fi

echo "App: dist/yoraito-sync.exe"
