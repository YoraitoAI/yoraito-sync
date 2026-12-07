# Connecting accounting systems

yoraito-sync must be running (`yoraito-sync serve`, or the Windows app) before you connect anything. Every login opens in your browser and comes back to the daemon on this computer. Tokens are kept in the operating system's keychain, never in files.

Every provider also supplies transaction headers (the `documents` table): invoices, bills, payments, credit notes, orders, journals and bank transactions, as far as its API has them.

Settings live in `settings.json` in yoraito-sync's folder (`~/.yoraito/sync/`). Any setting can also come from an environment variable named `YORAITO_SYNC_<SETTING>`, for example `YORAITO_SYNC_XERO_CLIENT_ID`.

In the Windows app, an administrator enters these settings, and the app keys the `set-app` commands save, in **Settings**, which has a tab for each system. The accountant then clicks **Connect...**, chooses the system and enters only what it needs (NetSuite: the account ID; TallyPrime: the company, computer and port). The commands below are for a source install.

## What each system needs

| System | Registration | Redirect URI | Notes |
|---|---|---|---|
| QuickBooks Online | Yoraito's Intuit app (hosted) or the firm's own | `https://auth.yoraito.ai/qbo/callback` for hosted | Production and sandbox; Accounting scope |
| Xero | A Xero app | `http://localhost:8765/oauth/xero/callback` | `offline_access` and the accounting scopes; the ledger needs the Journals scope and Advanced tier |
| Zoho Books | A Zoho app | `http://localhost:8765/oauth/zoho/callback` | Turn on Multi-DC; read-only Books scopes |
| TallyPrime | None | None | HTTP server on the Tally PC; the app talks to it on the LAN/loopback |
| NetSuite | A per-customer integration record | The relay page, e.g. `https://yoraitoai.github.io/netsuite-relay/` | REST Web Services + OAuth 2.0; SuiteQL permissions; public or confidential client |
| Sage Accounting | A Sage app | `http://localhost:8765/oauth/sage/callback` | Read-only scope; the client secret is required |

## QuickBooks Online

There are two ways to log in:

| Mode | Who registers the Intuit app | What the user needs |
|---|---|---|
| **Hosted** | Yoraito. A small token exchange holds Yoraito's client secret; the yoraito-core repo has its deploy files in `deploy/exchange/`. | Only their QuickBooks sign-in |
| **Bring your own** | The user's firm, at developer.intuit.com | The app's client id and secret, and a redirect URI |

**Hosted mode** needs `qbo_hosted_exchange_url` and `qbo_hosted_client_id` in settings. The exchange swaps the login code for tokens and seals them so only this computer can open them. It never calls the QuickBooks data API, so ledger data doesn't pass through it.

**Bring your own app:**

1. Create an app at developer.intuit.com with the Accounting scope.
2. Add a redirect URI:
   - sandbox: `http://localhost:8765/oauth/qbo/callback`;
   - production: Intuit requires an https address, so use a relay page (see `relay/`).
3. Enter the client id, secret and redirect URI in Settings, on the QuickBooks tab, or run `yoraito-sync qbo set-app`. It asks for the client id and secret (stored in the keychain) and the redirect URI.

Then choose QuickBooks Online under **Connect...**, or run `yoraito-sync qbo connect`. It uses `qbo_mode` and `qbo_environment` from settings; `--mode` and `--environment` override them. Sign in and pick the company.

- Each company becomes `qbo-<realm id>`.
- Incremental syncs use QuickBooks' change data capture, which covers the last 30 days; anything older triggers a full sync.

## Xero

1. Create an app at developer.xero.com of type **Auth code with PKCE**. It has no client secret.
2. Add the redirect URI `http://localhost:8765/oauth/xero/callback`.
3. Put its client id in settings as `xero_client_id` (Settings, on the Xero tab).

Then choose Xero under **Connect...**, or run `yoraito-sync xero connect`, sign in and tick the organisations. Each one becomes `xero-<tenant id>`.

Limits to know:
- **Calls:** Xero's free app tier allows 1,000 calls a day per organisation, so Xero companies sync every 240 minutes by default (`xero_sync_interval_minutes`).
- **Ledger:** the general ledger comes from Xero's Journals endpoint, which needs Xero's Advanced tier. Without it the ledger is skipped and the sync log says so. Templates built from the ledger are then empty for that company; the reports, trial balance and aging still sync.

## Zoho Books

1. Create a **Server-based application** in Zoho's API console (api-console.zoho.com).
2. Add the redirect URI `http://localhost:8765/oauth/zoho/callback`.
3. Turn on **Multi DC** under its settings, so users in the EU, India, Australia and other data centres can sign in.
4. Enter the client id and secret in Settings, on the Zoho Books tab, or run `yoraito-sync zoho set-app`. Either saves them in the keychain.

Then choose Zoho Books under **Connect...**, or run `yoraito-sync zoho connect`. Every Zoho Books organisation of that login is added as `zoho-<organization id>`.

Limits to know:
- **Read-only:** the login asks for read-only access.
- **No reports API:** Zoho's API has no report endpoints, so the trial balance, P&L and balance sheet are computed from the ledger.
- **Cost of a sync:** about one call per account plus 15. Zoho's Free plan allows 1,000 calls a day, so Zoho companies sync every 360 minutes by default (`zoho_sync_interval_minutes`).
- **No budgets:** Zoho's API has none, and only the accrual basis is available.

## TallyPrime

TallyPrime has no login. yoraito-sync talks to it in XML over HTTP on the PC where it runs, so nothing is registered anywhere and there are no secrets.

1. In TallyPrime, turn on its HTTP server: **F1 Help > Settings > Connectivity** (older releases: Advanced Configuration, or Exchange > Data Synchronization), set **TallyPrime acts as** to Server or Both, and note the port (9000 by default).
2. Open the company (**Company > Select**). It must be open whenever yoraito-sync syncs.
3. In the window, **Connect...** > TallyPrime > **List companies** shows the companies open in TallyPrime; from a source install, `yoraito-sync tally companies`.

Then choose the company and click **Connect**, or run `yoraito-sync tally connect --company "Kumar Traders"`. When TallyPrime runs on another PC, enter its name or address and port in the dialog, or add `--host ACCOUNTS-PC --port 9000`. The company becomes `tally-<company GUID>`; the GUID survives renaming the company. The company is checked straight away, so a wrong name or a closed company is reported at once.

**Which hosts are allowed.** Anyone who can call yoraito-sync (the command line, the window, an AI client) picks the host, so yoraito-sync only sends Tally requests to:
- this computer (`localhost`, 127.0.0.1, `::1`);
- private-network addresses: 10.x.x.x, 172.16.x.x to 172.31.x.x, 192.168.x.x, and IPv6 addresses starting `fd` or `fc`;
- a PC name that resolves only to those addresses. The name is looked up when connecting and before every sync, and requests go to the address that was checked.

Anything else, for example a TallyPrime reached over a VPN on a public address, must be listed in `tally_allowed_hosts` in settings.json (`"tally_allowed_hosts": ["203.0.113.7"]`, or `YORAITO_SYNC_TALLY_ALLOWED_HOSTS` with commas). In the window, an administrator can enter it in Settings, on the Sync and TallyPrime tab, which writes settings.json and has yoraito-sync read the file again. No API call can change that list.

Limits to know:
- **One request at a time:** TallyPrime answers one request at a time while someone may be working in it, and it cannot list changes, so each sync reads every master and the Day Book of the last three months again. Tally companies sync every 120 minutes by default (`tally_sync_interval_minutes`).
- **Computed reports:** the trial balance, P&L and balance sheet are computed from the opening balances and the Day Book. Closing balances that TallyPrime reports differently are listed in the sync log.
- **Aging:** from the Sundry Debtors and Sundry Creditors balances, oldest postings first; Tally's bill-wise details are not read.
- **Not pulled:** budgets and Tally's closing stock valuation. Cost centres are read from a voucher line when it has exactly one allocation; lines split across several stay unassigned. Only the accrual basis is available.

## NetSuite

NetSuite only sends a login back to an `https://` address, never to `http://127.0.0.1`, so the login returns through a relay page: a static page that forwards NetSuite's reply to yoraito-sync on this computer.

1. **The relay page.**
   - **Hosted by Yoraito:** https://yoraitoai.github.io/netsuite-relay/ (the `YoraitoAI/netsuite-relay` repository on GitHub Pages). yoraito-sync uses it by default.
   - **Your own copy:** a firm that prefers to host it itself can put `relay/netsuite.html` on any static https host and set `netsuite_redirect_uri` to that address.
   - **What it does:** the page holds no secrets and calls no server. It forwards `code`, `state` and `company` to `http://127.0.0.1:<port>/oauth/netsuite/callback`, where the port comes from the login's `state`, and to nowhere else.
   - **Why a leaked code doesn't matter:** the login uses PKCE, so a code that leaks from the host's logs is useless without the verifier, which never leaves yoraito-sync.
2. **Turn on the features.** In NetSuite: Setup > Company > Enable Features > SuiteCloud, tick **REST Web Services** and **OAuth 2.0**.
3. **Create an integration record.** Setup > Integration > Manage Integrations > New. Under OAuth 2.0 tick **Authorization Code Grant** and the **REST Web Services** scope, enter the relay page's address (`https://yoraitoai.github.io/netsuite-relay/` unless you host your own) as the **Redirect URI**, and tick **Public Client** (no client secret; recommended). Save, and copy the client id. A confidential record (Public Client not ticked) also works; keep its client secret too.
4. **Give the role access.** The role you sign in with needs the "Log in using OAuth 2.0 Access Tokens" and "REST Web Services" permissions, and view access to transactions, accounts, subsidiaries and accounting periods. SuiteQL only returns what the role can see.
5. Enter the client id (and secret, or tick **Public client**) and the relay page's address in Settings, on the NetSuite tab, or run `yoraito-sync netsuite set-app`. Either saves the client id (and secret, if any) in the keychain and the relay page's address as `netsuite_redirect_uri`.

Then choose NetSuite under **Connect...** and enter the account ID, or run `yoraito-sync netsuite connect --account 1234567` (a sandbox looks like `1234567_SB1`; the id is under Setup > Company > Company Information). With OneWorld, each active subsidiary becomes its own company, `netsuite-<account>-<subsidiary id>`, in that subsidiary's base currency, so its trial balance balances on its own; elimination subsidiaries are skipped. Without OneWorld the account is one company, `netsuite-<account>`.

Limits to know:
- **Concurrency:** NetSuite sets no daily limit for REST web services, but every query holds one slot of the account's concurrency pool (5 on Standard and developer accounts, 15 Premium, 20 Enterprise and Ultimate, plus 10 per SuiteCloud Plus license), shared with the customer's other integrations. yoraito-sync keeps at most two requests in flight per account, and NetSuite companies sync every 120 minutes by default (`netsuite_sync_interval_minutes`).
- **Signing in again:** a public client's refresh token lasts 48 hours by default (the record's "Refresh Token Validity") and is replaced on every refresh, so regular syncs keep it alive until the record's "Maximum Time For Token Rotation" (168 hours by default, at most 720). A confidential record's refresh token lasts seven days. Either way, expect to run `netsuite connect` again about once a week unless those settings are raised.
- **Computed reports:** the trial balance, P&L and balance sheet are computed from the ledger by transaction date; NetSuite's own reports use the posting period, and lines dated outside their period are listed in the sync log. Only the primary accounting book is read.
- **Budgets:** read from `Budgets` and `BudgetsMachine`; the role needs the "Transactions - Set Up Budgets" permission. Without it the sync notes the gap and carries on. Only the accrual basis is available.

## Sage Accounting

1. Sign in to Sage Developer Self Service (developerselfservice.sageone.com) and create an app.
2. Add the callback URL `http://localhost:8765/oauth/sage/callback`, exactly, including the port.
3. Enter the client id and secret in Settings, on the Sage tab, or run `yoraito-sync sage set-app`. Either saves them in the keychain. Sage requires the secret on every token request; PKCE is used as well.

Then choose Sage Accounting under **Connect...**, or run `yoraito-sync sage connect`, sign in and pick your country. Every active business that login reaches becomes `sage-<business id>`. If another Sage user connects a business later, the earlier user's login is revoked once no business uses it.

Sage's authentication guide does not say whether `http://localhost` callbacks are accepted. Sage's own sample apps on GitHub (`Sage/sageone_api_php_sample`, `sageone_api_csharp_sample`, `sageone_api_ruby_sample`) tell you to register `http://localhost:<port>/...` callbacks in Developer Self Service, so yoraito-sync uses one and needs no relay page. It has not yet been tried with a live Sage app.

Limits to know:
- **Read-only:** the login asks for the `readonly` scope.
- **Signing in again:** Sage's refresh tokens last 31 days and are replaced on every refresh, so a business that does not sync for 31 days has to be connected again.
- **Calls:** Sage allows 1,296,000 calls a day and 150 at once per app and user, and can block an app for up to 24 hours when that is exceeded. A sync costs tens of calls, so Sage companies sync every 60 minutes (`sage_sync_interval_minutes`).
- **Countries:** API v3.1 covers Canada, Spain, France, the UK, Ireland and the US.
- **Basis:** the ledger is on the business's own basis (accrual or cash, from its financial settings).
- **Computed reports:** the trial balance, P&L and balance sheet are computed from the ledger. Where Sage has its own trial balance (UK, Ireland, Canada), it is stored too and differences are listed in the sync log.
- **Aging:** from open sales and purchase invoices; unallocated credit notes, payments on account and opening-balance invoices are not in it, so totals can differ from Sage's aged debtors and creditors.
- **Not pulled:** budgets (Sage's API has none). Products and services are skipped when the user's role cannot see them.

## Google Sheets

1. In Google Cloud, create an OAuth client of type **Desktop app** and turn on the Sheets API.
2. Put its id and secret in settings as `google_client_id` and `google_client_secret` (Settings, on the Google tab). Google treats a desktop client's secret as not confidential.

Then click **Connect Google**, or run `yoraito-sync google connect`. The `drive.file` scope only lets yoraito-sync open spreadsheets it created.

**Push to Google Sheets**, or `yoraito-sync sheets push --tenant ID`, writes the latest trial balance; **Choose spreadsheet...** (`yoraito-sync sheets pick --tenant ID`) picks an existing spreadsheet for it. Values are written as plain values, so text that starts with `=` never becomes a formula.

## Checking a connection

In the window: the Sync box shows the chosen company's last sync, **Sync log...** its last 10 syncs with their notes, and **Full sync** pulls everything again. From a source install:

- `yoraito-sync sync status`: every connected company, whether a sync is running, and the last result.
- `yoraito-sync sync log --tenant ID`: past syncs with their notes, for example a skipped Xero ledger.
- `yoraito-sync sync now --tenant ID --full`: pull everything again.
