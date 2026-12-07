# yoraito-sync

yoraito-sync keeps a copy of a company's books on your own computer and puts it into Excel and Google Sheets. It connects to QuickBooks Online, Xero, Zoho Books, TallyPrime, NetSuite and Sage Accounting, syncs on a schedule, and keeps every sync as a dated snapshot, so you can see what changed and trace any figure to its source. Nothing passes through a Yoraito server, except the QuickBooks login in hosted mode (see [How it works](docs/how-it-works.md)). A NetSuite login comes back through a static relay page you host, which only forwards the browser to this computer.

**Status: public alpha.** The Windows app and the source are available. The demo
company works without an accounting login. Live accounting connections are beta
until each system has passed its live checklist.

## What it does today

| Area | Built |
|---|---|
| Accounting systems | **QuickBooks Online**: hosted login or your own Intuit app; change data capture for incremental syncs. **Xero**: PKCE login. **Zoho Books**: any data centre. **TallyPrime**: no login, on this PC or the office network. **NetSuite**: PKCE login through an https relay page; each OneWorld subsidiary is its own company. **Sage Accounting**: your own Sage app; every business of the login. |
| What is pulled | Chart of accounts and other name lists, every transaction header (invoices, bills, payments, credit notes, orders, journals), the general ledger by month, trial balance, P&L and balance sheet by month, cash flow (QuickBooks), AR/AP aging, budgets (QuickBooks, Xero, NetSuite), cash movement and segment P&L |
| Excel | 25 report templates built with Power Query. Refresh All in Excel reads the latest sync from the daemon on this computer ([templates](docs/templates.md)). |
| Google Sheets | Push the trial balance to a sheet the app creates. Each line has an "open" link to where the figure came from: the snapshot, when it was pulled and its source reference. |
| History | Every sync is a snapshot. Trial balance differences between any two syncs; lineage from a figure to its ledger lines. |
| Schedule | Every company syncs every 60 minutes by default; Xero every 4 hours and Zoho every 6, because of their daily call limits; TallyPrime and NetSuite every 2 hours, to stay out of the way of a busy TallyPrime and of NetSuite's shared concurrency pool. |
| Consolidation | Groups of companies from any of these systems: each company's accounts mapped to one standard chart (suggested, then confirmed by a person), exchange rates, eliminations, and a consolidated trial balance, P&L by month and balance sheet with drill-down to every member account ([consolidation](docs/consolidation.md)) |
| AI clients | A one-click Claude Desktop extension plus an MCP server with 11 tools for Claude, Cursor and others ([MCP](docs/mcp.md)). The AI reads and explains; every number comes from yoraito-sync. |
| Windows app | A window, a tray icon and an installer script ([setup guide](docs/SETUP-GUIDE.md), [packaging](docs/PACKAGING-GUIDE.md)). The window connects all six systems, Google and Microsoft, syncs (normal or full) and shows the sync log, builds workbooks, pushes to Google Sheets and Excel for the web, shows and replaces the install key, sets up an AI client, and has a Settings dialog for the app keys, so the installed app needs no command line. |

Not built yet:
- a screen for editing the chart-of-accounts mapping (today it is the API, the command line or an AI client);
- sidebars inside Excel and Google Sheets.

## Try it with the demo company

The demo company needs no accounting login. From source (see Install):

```bash
uv run yoraito-sync demo load
uv run yoraito-sync serve
```

In a second terminal, build a workbook with every template (Windows with Excel):

```bash
uv run yoraito-sync excel template --tenant demo --out Demo.xlsx
```

Or start the Windows app with `uv run yoraito-sync gui` and click **Load demo company**.

## Install

- **Windows app (alpha):** download `yoraito-sync-setup.exe` from the [v0.1.0-alpha release](https://github.com/YoraitoAI/yoraito-sync/releases/tag/v0.1.0-alpha). It is per-user, needs no admin rights and is about 100 MB. The installer is unsigned, so SmartScreen shows a one-time warning: More info, then Run anyway. Load the demo company first.
- **From source:** Python 3.11+ and [uv](https://docs.astral.sh/uv/), then `uv sync`. `yoraito-core` resolves from its public GitHub repository at the commit pinned in `uv.lock`.

### Hosted sign-in

The packaged Windows app uses Yoraito's auth service at `https://auth.yoraito.ai` for QuickBooks,
Xero, Zoho, Sage and NetSuite. The app secret stays in that service; the app only receives tokens.
The service is stateless and stores nothing.

A source install can use the same service:

```bash
export YORAITO_SYNC_AUTH_SERVICE_URL=https://auth.yoraito.ai
export YORAITO_SYNC_QBO_HOSTED_EXCHANGE_URL=https://auth.yoraito.ai
export YORAITO_SYNC_QBO_HOSTED_CLIENT_ID=ABIB5oaEIoQHP0aIPU45jZa7fWz9UclJvDaCP732aun10ThRlc
```

Bring-your-own app keys still work when no auth service is configured. A firm that uses its own
Xero, Zoho, NetSuite or Sage app can enter those keys in Settings as before.

## Connect a company

Each system has its own setup, covered in [Connecting accounting systems](docs/connect.md). In the Windows app, an administrator enters the app keys in **Settings** and the accountant clicks **Connect...**; from source, in short:

| System | One-time setup | Then |
|---|---|---|
| QuickBooks Online | Nothing in hosted mode. Your own app: `yoraito-sync qbo set-app`. | `yoraito-sync qbo connect` |
| Xero | `xero_client_id` in settings | `yoraito-sync xero connect` |
| Zoho Books | `yoraito-sync zoho set-app` | `yoraito-sync zoho connect` |
| TallyPrime | Turn on TallyPrime's HTTP server and open the company | `yoraito-sync tally connect --company NAME` |
| NetSuite | Host the relay page, create an integration record, then `yoraito-sync netsuite set-app` | `yoraito-sync netsuite connect --account ID` |
| Sage Accounting | `yoraito-sync sage set-app` | `yoraito-sync sage connect` |
| Google Sheets | `google_client_id` and `google_client_secret` in settings | `yoraito-sync google connect` |

The first sync starts as soon as a company is connected.

## Command line

```
yoraito-sync serve                      run the daemon on 127.0.0.1
yoraito-sync gui                        the window and tray icon (starts the daemon if needed)
yoraito-sync demo load [--variant 2]    a demo company, no accounting login needed
yoraito-sync qbo set-app | connect | sync --realm ID [--full]
yoraito-sync xero connect
yoraito-sync zoho set-app | connect
yoraito-sync tally companies | connect --company NAME [--host H --port P]
yoraito-sync netsuite set-app | connect --account ID
yoraito-sync sage set-app | connect
yoraito-sync sync now --tenant ID [--full]
yoraito-sync sync status | log [--tenant ID]
yoraito-sync excel templates            list the templates
yoraito-sync excel template --tenant ID --out Book.xlsx [--template ID ...]
yoraito-sync excel m --tenant ID        Power Query code to paste into Excel
yoraito-sync google connect
yoraito-sync sheets push --tenant ID [--spreadsheet-id ID]
yoraito-sync groups list | create --name N --members ID,ID --currency USD
yoraito-sync groups suggest | validate | consolidate --group G [--start ... --end ...]
yoraito-sync key show | rotate          the per-install key Excel uses
yoraito-sync open                       the daemon's pages in the browser
yoraito-sync mcp | mcp config | mcp log
```

`yoraito-sync --help` and `yoraito-sync <command> --help` give the details.

## Documentation

- [User manual](docs/USER-MANUAL.md): the Windows app for accountants and finance teams
- [Connecting accounting systems](docs/connect.md)
- [Consolidation](docs/consolidation.md)
- [How it works: data, security, schedule](docs/how-it-works.md)
- [Excel templates](docs/templates.md)
- [MCP server for AI clients](docs/mcp.md)
- [Claude Desktop extension](extension/README.md)
- [Windows app setup guide](docs/SETUP-GUIDE.md) and [packaging](docs/PACKAGING-GUIDE.md)
- [NetSuite relay page](relay/netsuite.html) for firms that prefer to host their own

## Development

```bash
uv sync --all-extras
uv run pytest -q
uvx ruff check src tests
```

Shared code (connectors, storage, the local API guard, keychain, MCP scaffold) lives in [yoraito-core](https://github.com/YoraitoAI/yoraito-core). After a yoraito-core change merges, update the pin with `uv lock --upgrade-package yoraito-core` before opening the yoraito-sync PR that needs it.

## Yoraito Core

Pinned in `uv.lock` at `5c221e7f`. This repo uses core for storage, connectors, OAuth and secrets. Do not add local copies of path handling, rate limiting or secret storage. Write deliverables through `yoraito_core.evidence`. See `yoraito-core/docs/ADOPTION.md` and `docs/GENERICITY.md`.

## License

AGPL-3.0-only. See [LICENSE](LICENSE).
