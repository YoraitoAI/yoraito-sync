# Packaging yoraito-sync for Windows

The Windows build is one program, `yoraito-sync.exe`: the window, the tray icon and the daemon. An Inno Setup installer wraps it.

| File | What it is |
|---|---|
| `src/yoraito_sync/__main__.py` | The `.exe`'s entry point: the window, or with the one argument `mcp` the MCP server an AI client starts. |
| `src/yoraito_sync/gui/app.py` | The Tkinter window and its dialogs (Connect, Settings, Sync log, Install key, AI assistant). It uses the daemon already running on the configured port, or starts one in the same process. |
| `src/yoraito_sync/gui/instance.py` | One window per Windows session and data folder: a named mutex, and a named event that brings the first window forward on a second start. |
| `src/yoraito_sync/gui/tray.py` | The tray icon (pystray and Pillow, the `gui` extra): status every 30 seconds, sync all companies, open the dashboard, quit. |
| `src/yoraito_sync/gui/api.py` | The window's and the tray's client for the daemon. It sends the install key on every call, and saves the Settings dialog's app secrets to the keychain and other values to settings.json. |
| `packaging/yoraito-sync.spec` | The PyInstaller spec, one windowed `.exe`. |
| `packaging/yoraito-sync.iss` | The Inno Setup script. It installs for the current user, so no admin rights are needed. |
| `packaging/README.txt` | Installed next to the `.exe`: what the app does, how to start it, where the data lives. |
| `scripts/build-windows.sh` | Runs the whole build. |
| `.github/workflows/windows-build.yml` | Builds both on GitHub's Windows runners for a tag `v*` or a manual run. A manual run keeps the installer as a 7-day workflow artifact; a tag publishes both as a release. Tag-only keeps the shared Actions quota off every push. |

The hosted QuickBooks exchange is not part of this repository. It lives in yoraito-core, next to the exchange code, and is built and deployed from there.

## Prerequisites

- Windows 10 or 11 (x64), with Git Bash
- [uv](https://docs.astral.sh/uv/). It installs Python 3.11+, the app and PyInstaller from `uv.lock`.
- [Inno Setup 6](https://jrsoftware.org/isdl.php), for the installer only: `winget install JRSoftware.InnoSetup`

## Build

From Git Bash:

```bash
bash scripts/build-windows.sh
```

The script stops at the first failing step. It runs:

1. `uv sync --extra gui`
2. `uv run --no-sync --with "pyinstaller>=6" pyinstaller packaging/yoraito-sync.spec --clean --noconfirm`, which writes `dist/yoraito-sync.exe`. The spec leaves out pytest, setuptools and pip, which are in the build environment but not used by the app.
3. `uv run --no-sync python packaging/third_party_notices.py dist/THIRD-PARTY-NOTICES.txt`, which lists every bundled package with its version, licence and licence text, plus Python, Tcl/Tk and the PyInstaller bootloader. The installer puts it next to the exe.
4. `ISCC.exe /DAppVersion=<version> packaging/yoraito-sync.iss`, which writes `dist/yoraito-sync-setup.exe`. It looks for Inno Setup on PATH and in its default install folders. If Inno Setup isn't installed it skips this step with a message, or stops with an error when `REQUIRE_INSTALLER=1`, as CI sets it.

The installer's version is `APP_VERSION` if set (CI sets it from a `v*` tag, or `<pyproject version>+<commit>` on a manual run), otherwise the version in `pyproject.toml`. The installer's `AppId` is fixed, so a new installer upgrades the old install instead of adding a second one; never change it.

The `.exe` uses PyInstaller's icon unless there is a `packaging/yoraito-sync.ico`.

## What the spec bundles

Package files that are read at run time through `importlib.resources` have to be listed in the spec's `datas`, because PyInstaller only follows imports:

- `excel_builder.ps1`, which builds template workbooks through Excel
- `demo_data/*.json`, the demo company
- `skills/*.md`, the MCP skill text

If you add a file that is loaded with `importlib.resources`, add it to `datas` too. The spec also bundles keyring's package metadata, which keyring needs to find Windows Credential Manager, and pystray's Windows backend.

## Releases

- **A manual run** builds the installer and keeps `yoraito-sync-setup.exe` as a workflow artifact for 7 days (Actions → Windows build → the run → Artifacts). Only the installer is kept, because the account's Actions storage quota is shared with the other repositories; the exe is inside it. When that storage is full the upload fails, but the build still passes and the run shows a warning; an organisation admin then deletes old artifacts.
- **A tag** such as `v0.1.0` also creates a GitHub release with both files.
- **No repository secret is needed:** `yoraito-core` is public and resolves from `uv.lock`. The workflow also checks that the installer installs and uninstalls silently.
- **Code signing:** the files aren't signed yet, so Windows SmartScreen warns on first run. Signing needs a code-signing certificate, and then a `SignTool` line in the `.iss` file.

## Test on a clean Windows machine

1. Run `yoraito-sync-setup.exe`. It installs to `%LOCALAPPDATA%\Programs\Yoraito Sync` without asking for admin rights.
2. Leave "Launch Yoraito Sync" ticked. The window opens and the header says "Running".
3. Click **Load demo company**. `demo` appears in the company list.
4. Click **Generate workbook**, save it, and open it. Excel refreshes the queries from the daemon.
5. Close the window. The app stays in the tray; right-click the tray icon and choose **Quit** to end it.
6. Uninstall from Settings > Apps. The data in `%USERPROFILE%\.yoraito` stays (see `packaging/README.txt`).

## Troubleshooting

- **PyInstaller reports a missing module at run time:** add it to `hiddenimports` in the spec. Modules imported by name (`importlib.import_module`, `importlib.resources.files("pkg")`) are the usual cause.
- **The window says it could not start on port 8765:** another program, or another copy of yoraito-sync started with a different keychain, holds the port. Set `port` in `%USERPROFILE%\.yoraito\sync\settings.json`.
- **The windowed `.exe` shows no errors:** it has no console. Run the same code from source with `uv run yoraito-sync gui` to see tracebacks.
