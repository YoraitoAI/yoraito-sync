# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Yoraito Claude Desktop suite.

Includes every Yoraito pack installed in this environment. A Sync-only build still works; the
optional packs are collected when their packages are present.
"""

import importlib.util
import os
import shutil
import tempfile
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

datas, hiddenimports = [], []
packages = ["yoraito_mcp", "yoraito_sync", "yoraito_model_diff", "yoraito_core"]
optional = {
    "yoraito_reporting": ["yoraito_reporting.mcp_server"],
    "yoraito_tax": ["yoraito_tax.mcp_server"],
    "yoraito_recon": ["yoraito_recon.mcp_server"],
    "yoraito_captable": ["yoraito_captable.mcp_server"],
    "yoraito_expenses": ["yoraito_expenses.mcp_server"],
}
for package, modules in optional.items():
    if importlib.util.find_spec(package) is not None:
        packages.append(package)
        hiddenimports.extend(modules)

for package in packages:
    try:
        datas += collect_data_files(package)
    except Exception:
        pass

# Skills live beside each source checkout. YORAITO_SUITE_SOURCES lets a suite build point at a vendor/ folder.
suite_root = Path(os.environ.get("YORAITO_SUITE_SOURCES", "../..")).resolve()

# Model Diff's editable install keeps its skill in the repository, not the package.
model_diff_skill = suite_root / "yoraito-model-diff" / "skills" / "yoraito-model-diff.md"
if model_diff_skill.is_file():
    staged_skill = Path(tempfile.mkdtemp()) / "skill.md"
    shutil.copy2(model_diff_skill, staged_skill)
    datas.append((str(staged_skill), "yoraito_model_diff"))

# The source checkouts keep skills beside the package; the wheels force them into the package.
for repo, package, skill in (
    ("yoraito-tax", "yoraito_tax", "yoraito-tax.md"),
    ("yoraito-recon", "yoraito_recon", "yoraito-recon.md"),
    ("yoraito-captable", "yoraito_captable", "yoraito-captable.md"),
):
    source = suite_root / repo / "skills" / skill
    if source.is_file():
        datas.append((str(source), f"{package}/skills"))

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
    excludes=["tkinter", "pytest", "IPython", "pystray", "yoraito_sync.gui"],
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
