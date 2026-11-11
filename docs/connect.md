# Connecting accounting systems

yoraito-sync must be running (`yoraito-sync serve`, or the Windows app) before you connect anything. Every login opens in your browser and comes back to the daemon on this computer. Tokens are kept in the operating system's keychain, never in files.

Settings live in `settings.json` in yoraito-sync's folder (`~/.yoraito/sync/`). Any setting can also come from an environment variable named `YORAITO_SYNC_<SETTING>`, for example `YORAITO_SYNC_XERO_CLIENT_ID`.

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
   - production: Intuit requires an https address, so use a relay page (see `spike/relay/`).
3. Run `yoraito-sync qbo set-app`. It asks for the client id and secret (stored in the keychain) and the redirect URI.

Then run `yoraito-sync qbo connect`. It uses `qbo_mode` and `qbo_environment` from settings; `--mode` and `--environment` override them. Sign in and pick the company.

- Each company becomes `qbo-<realm id>`.
- Incremental syncs use QuickBooks' change data capture, which covers the last 30 days; anything older triggers a full sync.

## Xero

1. Create an app at developer.xero.com of type **Auth code with PKCE**. It has no client secret.
2. Add the redirect URI `http://localhost:8765/oauth/xero/callback`.
3. Put its client id in settings as `xero_client_id`.

Then run `yoraito-sync xero connect`, sign in and tick the organisations. Each one becomes `xero-<tenant id>`.

Limits to know:
- **Calls:** Xero's free app tier allows 1,000 calls a day per organisation, so Xero companies sync every 240 minutes by default (`xero_sync_interval_minutes`).
- **Ledger:** the general ledger comes from Xero's Journals endpoint, which needs Xero's Advanced tier. Without it the ledger is skipped and the sync log says so. Templates built from the ledger are then empty for that company; the reports, trial balance and aging still sync.

## Zoho Books

1. Create a **Server-based application** in Zoho's API console (api-console.zoho.com).
2. Add the redirect URI `http://localhost:8765/oauth/zoho/callback`.
3. Turn on **Multi DC** under its settings, so users in the EU, India, Australia and other data centres can sign in.
4. Run `yoraito-sync zoho set-app`. It saves the client id and secret in the keychain.

Then run `yoraito-sync zoho connect`. Every Zoho Books organisation of that login is added as `zoho-<organization id>`.

Limits to know:
- **Read-only:** the login asks for read-only access.
- **No reports API:** Zoho's API has no report endpoints, so the trial balance, P&L and balance sheet are computed from the ledger.
- **Cost of a sync:** about one call per account plus 15. Zoho's Free plan allows 1,000 calls a day, so Zoho companies sync every 360 minutes by default (`zoho_sync_interval_minutes`).
- **No budgets:** Zoho's API has none, and only the accrual basis is available.

## Google Sheets

1. In Google Cloud, create an OAuth client of type **Desktop app** and turn on the Sheets API.
2. Put its id and secret in settings as `google_client_id` and `google_client_secret`. Google treats a desktop client's secret as not confidential.

Then run `yoraito-sync google connect`. The `drive.file` scope only lets yoraito-sync open spreadsheets it created.

`yoraito-sync sheets push --tenant ID` writes the latest trial balance. Values are written as plain values, so text that starts with `=` never becomes a formula.

## Checking a connection

- `yoraito-sync sync status`: every connected company, whether a sync is running, and the last result.
- `yoraito-sync sync log --tenant ID`: past syncs with their notes, for example a skipped Xero ledger.
- `yoraito-sync sync now --tenant ID --full`: pull everything again.
