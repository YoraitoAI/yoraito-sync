#!/bin/bash
# Build script for yoraito-sync Windows installer
# Run on Windows (or cross-compile with PyInstaller)

set -e

echo "=== Step 1: Install dependencies ==="
pip install pyinstaller pystray Pillow 2>/dev/null || true

echo "=== Step 2: Build single .exe with PyInstaller ==="
pyinstaller packaging/yoraito-sync.spec --clean --noconfirm

echo "=== Step 3: Build installer with Inno Setup ==="
if command -v iscc &> /dev/null; then
    iscc packaging/yoraito-sync.iss
    echo "Installer created: dist/yoraito-sync-setup.exe"
else
    echo "Inno Setup (iscc) not found. Skipping installer build."
    echo "Download from: https://jrsoftware.org/isdl.php"
fi

echo "=== Build complete ==="
echo "Output: dist/yoraito-sync.exe"
echo "Installer: dist/yoraito-sync-setup.exe (if Inno Setup was available)"
