# yoraito-sync for AI clients (MCP)

yoraito-sync includes an MCP server, so Claude Desktop, Claude Code, Cursor, OpenCode and other MCP clients can read a company's synced books, start a sync, trace a figure to its ledger lines and export a workbook. The AI picks the tools; every number comes from yoraito-sync, never from the model.

## Set up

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
| `sync_status` | Connected companies, last sync and outcome, schedule | no |
| `sync_connect` | A QuickBooks, Xero or Zoho Books login link for the user to open | starts a login |
| `sync_pull` | Sync a company now (optionally wait for the result) | calls the accounting system |
| `sync_reports` | Which reports and analyses are available | no |
| `sync_report` | One report or analysis as a table | no |
| `sync_query` | One read-only SQL SELECT over the company's tables | no |
| `sync_diff` | Trial balance changes between two syncs | no |
| `sync_lineage` | Where a trial balance figure came from | no |
| `sync_schedule` | Read or change how often companies sync | can change the schedule |
| `sync_export` | An Excel workbook of the templates, or one report as CSV | writes a new file |

The PRD names these `sync.connect`, `sync.pull` and so on; some clients reject dots in tool names, so they use underscores. `sync.coa_map` follows the chart-of-accounts mapping.

The server also offers the `yoraito-sync` skill (`yoraito://skills/yoraito-sync`), which teaches the workflow, and a `review_month` prompt.

## Safety

- `sync_query` accepts exactly one SELECT. The tables it names are copied into an in-memory database, then file access and extensions are switched off and locked, so a query cannot read or write files or reach another company's data. Results are capped and a query is stopped after 30 seconds.
- Exports go to yoraito-sync's `exports` folder and never overwrite a file.
- Nothing writes to QuickBooks or Xero.
- Every tool call is appended to `~/.yoraito/sync/mcp_tool_calls.jsonl` with its arguments (secrets redacted) and outcome. Each line carries the hash of the one before, so `yoraito-sync mcp log` can tell whether entries were edited or removed.
