# yoraito-sync for AI clients (MCP)

yoraito-sync includes an MCP server, so Claude Desktop, Claude Code, Cursor, OpenCode and other MCP clients can read a company's synced books, start a sync, trace a figure to its ledger lines and export a workbook. The AI picks the tools; every number comes from yoraito-sync, never from the model.

## Set up

**Claude Desktop, one click:** in the Sync release, double-click `yoraito-sync-<version>.mcpb` and click **Install**. The bundle contains its own runtime and serves the same eleven tools through the running Yoraito Sync app. Keep Yoraito Sync running; the extension is a separate process and talks only to the local daemon. It reads the install key from `~/.yoraito/sync/install-key` (mode 0600), which the app writes on startup, so macOS does not ask Keychain to trust a second binary. Delete that file to fall back to Keychain.

**The Windows app:** click **Set up AI assistant...** in the window. It shows the `mcpServers` entry, with a **Copy** button: it starts the installed `yoraito-sync.exe` with the one argument `mcp`, which runs the MCP server instead of opening a window. Add the entry to the client's MCP settings, restart the client, and keep Yoraito Sync running.

**A source install:**

1. Run yoraito-sync (`yoraito-sync serve`) and connect a company.
2. Print the client configuration:

   ```bash
   yoraito-sync mcp config
   ```

   It prints a `mcpServers` entry that starts `yoraito-sync mcp` with the Python yoraito-sync is installed in. Add it to your client's MCP settings (Claude Desktop: `claude_desktop_config.json`; Cursor: `.cursor/mcp.json`; Claude Code: `claude mcp add`).
3. Restart the client. It starts the server over stdio when needed; the server talks to the running yoraito-sync on 127.0.0.1 with this computer's install key.

## Tools

| Tool | What it does | Changes anything? |
|---|---|---|
| `sync_status` | Connected companies with their last sync and outcome; companies stored but not connected (the sample company `demo`); consolidation groups; the schedule | no |
| `sync_connect` | A login link for the user to open (QuickBooks, Xero, Zoho Books, NetSuite with `account_id`, Sage Accounting), or, for TallyPrime (`company`, optional `host` and `port`), the connected company itself | starts a login; TallyPrime is connected at once |
| `sync_pull` | Sync a company now (optionally wait for the result) | calls the accounting system |
| `sync_reports` | Which reports and analyses are available | no |
| `sync_report` | One report or analysis as a table | no |
| `sync_query` | One read-only SQL SELECT over the company's tables | no |
| `sync_diff` | Trial balance changes between two syncs | no |
| `sync_lineage` | Where a trial balance figure came from | no |
| `sync_schedule` | Read or change how often companies sync | can change the schedule |
| `sync_export` | An Excel workbook of the templates the company has data for (it lists the ones it skipped and why), or one report as CSV, with text that would start a formula prefixed by an apostrophe | writes a new file |
| `sync_coa_map` | Consolidation groups: create one, suggest and confirm the chart-of-accounts mapping, enter exchange rates and eliminations, consolidate. `action` picks the step; `list_groups`, `show_group`, `show_mapping` and `validate` only read | the other actions change a group's setup |

The intended names are `sync.connect`, `sync.pull`, `sync.coa_map` and so on; some clients reject dots in tool names, so the tools use underscores.

`sync_coa_map` is one tool with an `action`, so the client's tool list stays short. Its description tells the model to say what a changing action will do and wait for the user's yes, and to take exchange rates from the user rather than make them up. Every changing action returns `did`, a sentence saying what changed. A group's id (`group-<name>`) works as the `tenant_id` of `sync_report`, `sync_query` and `sync_lineage`, so the consolidated reports read like a company's. The steps are in [Consolidation](consolidation.md).

The server also offers the `yoraito-sync` skill (`yoraito://skills/yoraito-sync`), which teaches the workflow, and a `review_month` prompt.

## Safety

- `sync_query` accepts exactly one SELECT. The tables it names are copied into an in-memory database, then file access and extensions are switched off and locked, so a query cannot read or write files or reach another company's data. Results are capped and a query is stopped after 30 seconds.
- Exports go to yoraito-sync's `exports` folder and never overwrite a file.
- Nothing writes to the accounting systems. `sync_coa_map` writes only to a consolidation group's own data on this computer.
- `sync_connect` for TallyPrime only reaches this computer and the private network, unless the user lists another host in `tally_allowed_hosts` ([connect](connect.md#tallyprime)).
- When a system is not set up yet (for example no Sage app saved), `sync_connect` says what an administrator enters in the window's Settings, and the command or setting for a source install.
- Every tool call is appended to `~/.yoraito/sync/mcp_tool_calls.jsonl` with its arguments (secrets redacted) and outcome. Each line carries the hash of the one before, so `yoraito-sync mcp log` can tell whether entries were edited or removed.
