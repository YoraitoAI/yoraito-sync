# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Yoraito Sync Claude Desktop extension."""

import shutil
import tempfile
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

datas, hiddenimports = [], []
for package in ("yoraito_mcp", "yoraito_sync", "yoraito_model_diff", "yoraito_core"):
    datas += collect_data_files(package)

# Model Diff's editable install keeps its skill in the repository, not the package.
model_diff_skill = Path("../../yoraito-model-diff/skills/yoraito-model-diff.md")
if model_diff_skill.is_file():
    # PyInstaller treats the destination as a folder; give it a file named skill.md.
    staged_skill = Path(tempfile.mkdtemp()) / "skill.md"
    shutil.copy2(model_diff_skill, staged_skill)
    datas.append((str(staged_skill), "yoraito_model_diff"))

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
    "yoraito_model_diff.mcp_server",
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
