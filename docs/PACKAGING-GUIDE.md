# Yoraito Sync — Packaging Guide

## Overview

This guide covers how to package yoraito-sync as a distributable Windows application.

## Prerequisites

- Windows 10/11 (or cross-compile from Mac/Linux with Wine)
- Python 3.11+
- PyInstaller: `pip install pyinstaller`
- Inno Setup: https://jrsoftware.org/isdl.php
- (Optional) pystray + Pillow: `pip install pystray Pillow`

## Build Steps

### 1. Build single .exe with PyInstaller

```bash
pyinstaller packaging/yoraito-sync.spec --clean --noconfirm
```

Output: `dist/yoraito-sync.exe`

### 2. Build Windows installer with Inno Setup

```bash
iscc packaging/yoraito-sync.iss
```

Output: `dist/yoraito-sync-setup.exe`

### 3. Test on clean Windows machine

1. Copy `yoraito-sync-setup.exe` to a clean Windows machine
2. Run installer → Next → Next → Install
3. Yoraito Sync opens automatically
4. Desktop shortcut created
5. Auto-start on boot enabled

### 4. Build hosted exchange (Docker)

```bash
docker build -t yoraito-exchange -f hosted-exchange/Dockerfile .
docker compose -f hosted-exchange/docker-compose.yml up -d
```

### 5. Deploy hosted exchange

```bash
cd hosted-exchange
./deploy.sh exchange.yoraito.ai $QBO_CLIENT_ID $QBO_CLIENT_SECRET
```

## Automated Build

Run the full build with one command:

```bash
bash scripts/build-windows.sh
```

## Troubleshooting

- **PyInstaller fails:** Make sure all dependencies are installed (`uv sync`)
- **Inno Setup not found:** Download from https://jrsoftware.org/isdl.php
- **Missing module:** Add to `hiddenimports` in the .spec file
- **Icon not found:** Create `packaging/yoraito-sync.ico` (256x256)
