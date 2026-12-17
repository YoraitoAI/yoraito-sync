# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for the Windows app: the window, the tray icon and the daemon in one .exe.
# Build from the repository root (scripts/build-windows.sh does this):
#   uv run --no-sync --with "pyinstaller>=6" pyinstaller packaging/yoraito-sync.spec --clean --noconfirm
# Output: dist/yoraito-sync.exe

import os

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
SRC = os.path.join(ROOT, "src")
PKG = os.path.join(SRC, "yoraito_sync")
ICON = os.path.join(ROOT, "packaging", "yoraito-sync.ico")

a = Analysis(
    [os.path.join(PKG, "__main__.py")],
    pathex=[SRC],
    binaries=[],
    datas=[
        # Package files read at run time through importlib.resources.
        (os.path.join(PKG, "excel_builder.ps1"), "yoraito_sync"),              # excel.build_workbook
        (os.path.join(PKG, "demo_data", "*.json"), "yoraito_sync/demo_data"),  # demo.load_demo
        (os.path.join(PKG, "skills", "*.md"), "yoraito_sync/skills"),          # mcp_server
        (os.path.join(PKG, "gui", "assets", "*.png"), "yoraito_sync/gui/assets"),  # the window's lockup and icon
        # keyring finds its backends (Windows Credential Manager) through package metadata.
        *copy_metadata("keyring"),
    ],
    hiddenimports=[
        "yoraito_sync.demo_data",  # imported by name, through importlib.resources
        "pystray._win32",          # pystray picks its backend at run time
        *collect_submodules("keyring.backends"),
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.auto",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Build and test tools in the build environment that PyInstaller would otherwise pull in through
    # optional imports (about 80 pytest and 145 setuptools modules); the app never imports them.
    excludes=["pytest", "_pytest", "setuptools", "pip"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="yoraito-sync",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # a window app: no console
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # Put a yoraito-sync.ico next to this file to brand the .exe; without one PyInstaller uses its own.
    icon=ICON if os.path.exists(ICON) else None,
)
