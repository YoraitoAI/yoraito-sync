# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for the macOS command-line build of yoraito-sync.
# Build with scripts/build-macos.sh; output: dist/yoraito-sync

import os

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
SRC = os.path.join(ROOT, "src")
PKG = os.path.join(SRC, "yoraito_sync")

a = Analysis(
    [os.path.join(ROOT, "packaging", "macos_entry.py")],
    pathex=[SRC],
    binaries=[],
    datas=[
        (os.path.join(PKG, "excel_builder.ps1"), "yoraito_sync"),
        (os.path.join(PKG, "demo_data", "*.json"), "yoraito_sync/demo_data"),
        (os.path.join(PKG, "skills", "*.md"), "yoraito_sync/skills"),
        *copy_metadata("keyring"),
    ],
    hiddenimports=[
        "yoraito_sync.demo_data",
        *collect_submodules("keyring.backends"),
        "uvicorn.logging", "uvicorn.loops", "uvicorn.loops.auto", "uvicorn.protocols",
        "uvicorn.protocols.http", "uvicorn.protocols.http.auto", "uvicorn.protocols.websockets",
        "uvicorn.protocols.websockets.auto", "uvicorn.lifespan", "uvicorn.lifespan.on",
    ],
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=["tkinter", "pystray", "PIL", "pytest", "_pytest", "setuptools", "pip"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="yoraito-sync", debug=False, bootloader_ignore_signals=False, strip=False,
    upx=False, console=True, disable_windowed_traceback=False, argv_emulation=False,
    target_arch=None, codesign_identity=None, entitlements_file=None,
)
