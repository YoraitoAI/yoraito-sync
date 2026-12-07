# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Yoraito Sync Claude Desktop extension."""

from PyInstaller.utils.hooks import collect_data_files

datas, hiddenimports = [], []
for package in ("yoraito_mcp", "yoraito_sync", "yoraito_core"):
    datas += collect_data_files(package)

hiddenimports += [
    "mcp.server.mcpserver",
    "mcp.server.mcpserver.exceptions",
    "mcp.server.auth.provider",
    "mcp.server.auth.settings",
    "mcp.server.auth.middleware.auth_context",
    "mcp.server.transport_security",
    "mcp.types",
    "yoraito_core.mcp.audit",
    "yoraito_core.mcp.boundary",
    "yoraito_core.mcp.daemon",
    "yoraito_core.mcp.server",
    "yoraito_core.mcp.values",
    "yoraito_core.paths",
    "yoraito_sync.mcp_server",
]

a = Analysis(
    ["launcher.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "IPython", "matplotlib", "pystray", "PIL", "yoraito_sync.gui"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="yoraito-sync-mcp",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="yoraito-sync-mcp",
)
