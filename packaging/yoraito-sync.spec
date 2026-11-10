# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for yoraito-sync
# Build: pyinstaller packaging/yoraito-sync.spec

block_cipher = None

a = Analysis(
    ['src/yoraito_sync/__main__.py'],
    pathex=['src'],
    binaries=[],
    datas=[
        ('src/yoraito_sync/excel_builder.ps1', 'yoraito_sync'),
        ('src/yoraito_sync/skills', 'yoraito_sync/skills'),
    ],
    hiddenimports=[
        'yoraito_core',
        'yoraito_core.connectors.quickbooks',
        'yoraito_core.connectors.xero',
        'yoraito_core.connectors.zoho',
        'uvicorn.logging',
        'uvicorn.loops',
        'uvicorn.loops.auto',
        'uvicorn.protocols',
        'uvicorn.protocols.http',
        'uvicorn.protocols.http.auto',
        'uvicorn.protocols.websockets',
        'uvicorn.protocols.websockets.auto',
        'uvicorn.lifespan',
        'uvicorn.lifespan.on',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='yoraito-sync',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # No console window (GUI app)
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='packaging/yoraito-sync.ico',
)
