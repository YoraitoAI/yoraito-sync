# How yoraito-sync works

## The daemon

`yoraito-sync serve`, or the Windows app, runs a small web server on `127.0.0.1:8765` (setting `port`). It holds the logins, runs the sync schedule, and answers Excel, Google Sheets, the browser pages and the MCP server. It listens only on this computer's loopback address, so other machines on the network can't reach it.

Every request passes a guard (`LocalGuard` in yoraito-core):
- **Host check:** the Host header must be this computer's own address and port. This blocks DNS-rebinding pages.
- **Origin check:** browser requests from other websites are refused.
- **Install key:** API calls must carry the per-install key in the `X-Yoraito-Key` header. `yoraito-sync key show` prints it; `yoraito-sync key rotate` replaces it.
- **Browser pages:** pages opened with `yoraito-sync open` use a one-time code that becomes a session cookie.
- **Open routes:** only the health check and the login callbacks work without the key.

## Where data is kept

Everything is under `~/.yoraito`. Set `YORAITO_HOME` to move it.

| Path | What |
|---|---|
| `~/.yoraito/storage/tenants/<company>/<dataset>/<partition>/<snapshot>.parquet` | The synced books. The general ledger is partitioned by month, and reports by the parameters they were run with. |
| `~/.yoraito/sync/settings.json` | Settings. No secrets. |
| `~/.yoraito/sync/connections.json` | The connected companies |
| `~/.yoraito/sync/sync_log.jsonl` | One line per sync: what changed, notes, errors |
| `~/.yoraito/sync/mcp_tool_calls.jsonl` | Every MCP tool call, hash-chained so edits and deletions show |
| `~/.yoraito/sync/exports/` | Workbooks and CSV files exported through MCP |

**Snapshots.** Each sync writes a new snapshot of a partition only when its data changed. Older snapshots stay, so you can diff two syncs and trace a figure. DuckDB reads the Parquet files in place to answer queries.

**Normalized tables.** Every system's data is stored in the same tables (`general_ledger`, `trial_balance`, `master_data`, `budget`, `report_cells`). Templates and other Yoraito tools therefore work the same way whichever system a company is in. Each row has a `source_ref` naming where it came from in the source system.

## Secrets

- **What goes in the keychain:** refresh tokens, app client secrets and the install key go in the operating system's keychain (Windows Credential Manager, macOS Keychain). Windows limits an entry to 1,280 characters, so longer values are split across entries.
- **Access tokens** are kept in memory only.
- **Settings and logs** never contain secrets.

## What leaves this computer

- **Login and sync calls** go straight from this computer to the accounting system's API, and to Google when pushing to Sheets.
- **QuickBooks hosted mode** also goes through Yoraito's token exchange. It swaps the login code for tokens and forwards token refreshes, because Intuit requires a client secret that a desktop app can't hide. It never calls the QuickBooks data API and stores nothing.
- **No telemetry:** yoraito-sync sends no usage data.

## Excel and the install key

- **How the templates read data:** Power Query asks the daemon for each table.
- **What the workbook stores:** the install key, in the `YoraitoKey` parameter query, and the company id, in `YoraitoTenant`.
- **Sharing a workbook:** the copy works only on a computer whose daemon has that key. Before sharing, replace the parameter, or run `key rotate`, which stops old copies.

## Sync schedule

- **Frequency:** every connected company syncs every `sync_interval_minutes` (60). Xero companies use `xero_sync_interval_minutes` (240), Zoho `zoho_sync_interval_minutes` (360), TallyPrime `tally_sync_interval_minutes` (120), NetSuite `netsuite_sync_interval_minutes` (120) and Sage `sage_sync_interval_minutes` (60). Set the interval to 0 to turn the schedule off.
- **After connecting:** a company gets a full sync straight away (`sync_on_connect`).
- **Incremental syncs:** each pulls again the ledger months that changed, plus the current and previous month.
  - QuickBooks: from change data capture, which covers 30 days.
  - Xero: from journal numbers.
  - Zoho: the last three months, since its API cannot list changes.
  - TallyPrime: the last three months, since Tally keeps no record of changes.
  - NetSuite: transactions modified since the last sync, plus any month whose line count or total differs from the stored ledger (that catches deletions).
  - Sage: transactions and ledger entries created or changed since the last sync.
- **Full syncs:** run on the first sync, once a week as a backstop, when an incremental sync isn't possible (for example a QuickBooks sync older than 30 days), or on demand with `--full`.

## AI clients

The MCP server (`yoraito-sync mcp`) is started by the AI client and calls the daemon with the install key.
- **Read-only SQL:** queries run in a sandbox that refuses anything but a single SELECT, with file access switched off.
- **What can reach the accounting system:** only `sync_pull` and `sync_connect`; nothing writes to it.
- **Audit:** every tool call is logged in the audit file above.
