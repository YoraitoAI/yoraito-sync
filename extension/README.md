# Yoraito Claude Desktop extension

One `.mcpb` bundle that gives Claude Desktop the `modeldiff_*` and `sync_*` tools. Model Diff runs inside
the extension. Sync reads the books already synced by the Yoraito Sync app on `127.0.0.1`; the extension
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

The bundle serves the `modeldiff_*` tools plus the eleven `sync_*` tools, their skills and prompts described in
[the MCP guide](../../docs/mcp.md). The only difference from `yoraito-sync mcp` is that the extension bundles
its own Python runtime and is started by Claude Desktop. Its calls go to the same audit log,
`~/.yoraito/sync/mcp_tool_calls.jsonl`.

## Build

From the repository root:

```bash
uv sync --extra mcpb
# The Model Diff pack is public; install it into the same environment without changing the core pin.
uv pip install --no-deps "git+https://github.com/YoraitoAI/yoraito-model-diff"
uv pip install openpyxl defusedxml
uv run --no-sync --with "pyinstaller>=6" python extension/build.py
```

The bundle is `extension/build/yoraito-<version>.mcpb`. Build on macOS for the macOS bundle and on Windows for
the Windows bundle. A release publishes both bundles beside the Windows installer.
