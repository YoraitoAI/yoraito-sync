# Yoraito Sync Claude Desktop extension

One `.mcpb` bundle that gives Claude Desktop the `sync_*` tools for the books already synced by the Yoraito
Sync app. The extension runs on the user's computer and talks to the Sync app on `127.0.0.1`; it never
uploads the books to Yoraito.

## Before installing

1. Install Yoraito Sync and open it. The window/tray process is the local daemon.
2. Connect at least one company, or load the demo company.
3. Keep Yoraito Sync running while Claude uses the tools.

The extension reads the per-install key from the operating system keychain, the same key the Sync app uses.

## What the user does

1. Double-click `yoraito-sync-0.1.0.mcpb`.
2. Click **Install**.
3. Ask Claude: “Which company did I sync last, and when?” or “Explain the largest P&L variances this month.”

## Tools

The bundle serves the eleven `sync_*` tools, the `yoraito-sync` skill and the `review_month` prompt described in
[the MCP guide](../../docs/mcp.md). The only difference from `yoraito-sync mcp` is that the extension bundles
its own Python runtime and is started by Claude Desktop. Its calls go to the same audit log,
`~/.yoraito/sync/mcp_tool_calls.jsonl`.

## Build

From the repository root:

```bash
uv sync --extra mcpb
uv run --no-sync --with "pyinstaller>=6" python extension/build.py
```

The bundle is `extension/build/yoraito-sync-<version>.mcpb`. Build on macOS for the macOS bundle and on Windows for
the Windows bundle. A release publishes both bundles beside the Windows installer.
