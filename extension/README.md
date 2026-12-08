# Yoraito Claude Desktop extension

One `.mcpb` bundle that gives Claude Desktop the Yoraito tools installed in the build: `modeldiff_*`,
`sync_*`, `reporting_*`, `tax_*`, `recon_*` and `captable_*`. Model Diff and the local tools run inside
the extension; Sync reads the books already synced by the Yoraito Sync app on `127.0.0.1`. The extension
never uploads them to Yoraito.

## Before installing

For Model Diff: nothing else is needed.

For Sync:

1. Install Yoraito Sync and open it. The window/tray process is the local daemon.
2. Connect at least one company, or load the demo company.
3. Keep Yoraito Sync running while Claude uses the tools.

The extension reads the per-install key from the operating system keychain, the same key the Sync app uses.

## What the user does

1. Double-click `yoraito-0.2.0.mcpb`.
2. Click **Install**.
3. Ask Claude: “Compare these two models”, or “Which company did I sync last, and when?”

## Tools

The bundle serves the packs installed when it was built. The Sync-only public build has the eight
`modeldiff_*` tools and the eleven `sync_*` tools. A suite build adds Reporting, Tax, Recon and Cap Table
when their packages are installed. Every pack keeps its own tools, skill and prompts; the shared server
applies one audit log and one set of rules. The only difference from `yoraito-sync mcp` is that the extension bundles
its own Python runtime and is started by Claude Desktop. Its calls go to the same audit log,
`~/.yoraito/sync/mcp_tool_calls.jsonl`.

## Build

From the repository root:

```bash
uv sync --extra mcpb
# Model Diff is public; the other packs are installed from their source or release wheels.
uv pip install --no-deps "git+https://github.com/YoraitoAI/yoraito-model-diff"
uv pip install openpyxl defusedxml
# For a suite build: install reporting, tax, recon and captable into the same environment, then run:
uv run --no-sync --with "pyinstaller>=6" python extension/build.py
```

The bundle is `extension/build/yoraito-<version>.mcpb`. Build on macOS for the macOS bundle and on Windows for
the Windows bundle. A release publishes both bundles beside the Windows installer.
