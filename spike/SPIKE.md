# Spike: QuickBooks login, Excel refresh, Google Sheets push

**Date:** 6 November 2026
**Code:** this branch, and the shared code in [YoraitoAI/yoraito-core#1](https://github.com/YoraitoAI/yoraito-core/pull/1)
**Decisions it builds on:** build sync to full scope with shared code; QuickBooks first; keep both login options (hosted and bring-your-own); Excel through Power Query; find another way for Google Sheets.

## Results

| Question | Result | How it was checked |
|---|---|---|
| Can Excel desktop refresh live from the local daemon, with a per-install key? | **Yes.** First load 2.9 s, Refresh All 0.1 s, new data picked up, wrong key refused. | Real Excel 16.0 driven through COM against the running daemon (`spike/excel/refresh_proof.ps1`). |
| Can Google Sheets get the data without Apps Script reaching localhost? | **Yes, by pushing.** The daemon writes through the Sheets API with the `drive.file` scope. | Request-level tests against a fake Google. A live run needs a Google OAuth desktop client. |
| Do both QuickBooks login options work under Intuit's rules? | **Yes, with a relay page for bring-your-own production apps.** | Intuit docs read on 6 Nov 2026. Both flows tested end to end against a fake Intuit, including the real hosted exchange service. The relay page tested in a browser. A live run needs Intuit developer keys. |

![Excel table after Refresh All](excel/powerquery_refresh.png)

*The table Power Query loaded from `http://127.0.0.1:8765` after the demo data changed (Checking 48,150.25 → 47,900.25, Rent 24,000.00 → 24,250.00). Debits still equal credits at 97,550.25.*

## 1. QuickBooks login

### What Intuit allows

- Production redirect URIs must start with `https`, and IP addresses are not allowed. Plain `http://localhost` is accepted for sandbox apps only. ([Set app redirect URIs](https://developer.intuit.com/app/developer/qbo/docs/develop/authentication-and-authorization/set-redirect-uri))
- The token endpoint takes the client secret as HTTP Basic auth. Intuit documents no PKCE or public-client option, so whoever exchanges the code must hold a secret. ([Set up OAuth 2.0](https://developer.intuit.com/app/developer/qbo/docs/develop/authentication-and-authorization/oauth-2.0))
- Access tokens last 60 minutes. Refresh tokens roll for 100 days, may change on every refresh, and have a five-year hard limit. The latest refresh token must always be stored. (same page)
- Every app that connects to production companies has to complete Intuit's app assessment questionnaire, private apps included. ([Unified.to's QuickBooks guide](https://docs.unified.to/skills/quickbooks-oauth-app/SKILL.md); confirm on the Intuit developer portal when the app is set up)

### Hosted mode (the default)

Yoraito's own Intuit app. A small stateless service, `yoraito_core.exchange`, holds Yoraito's client secret.

1. The daemon makes a fresh P-256 key pair and puts the public key and its loopback port in `state`.
2. Intuit redirects the browser to the hosted service, which swaps the code for tokens.
3. The service encrypts the tokens to the daemon's public key (ECDH, HKDF-SHA256, AES-256-GCM, bound to the login nonce) and redirects the browser to `http://127.0.0.1:<port>/oauth/qbo/hosted`.
4. The daemon decrypts with the private key it kept in memory. The nonce works once and expires after 10 minutes.

Refreshes go through the same service, because they also need the secret. The service never calls the QuickBooks data API, so ledger data never reaches it. Tokens do pass through it in memory, and the docs should say so. It runs with access logs off. Every primitive it uses is in WebCrypto, so it can also run as an edge worker.

### Bring-your-own Intuit app

The user's own client ID and secret go into their keychain (`yoraito-sync qbo set-app`), and the daemon talks to Intuit directly.

- **Sandbox:** register `http://localhost:8765/oauth/qbo/callback` and nothing else is needed.
- **Production:** Intuit needs an https redirect, so the user registers `spike/relay/qbo.html` hosted on any static https host (GitHub Pages works). The page holds no secrets and calls no server. It forwards `code`, `state` and `realmId` to `127.0.0.1` on the port named in `state`, and nowhere else. A code that leaks from the static host's logs is useless without the user's client secret.

Tested in a browser: the relay forwarded to the running daemon, and the daemon refused the unknown login with HTTP 400.

Each bring-your-own user needs an Intuit developer account and has to pass Intuit's production assessment for their own app. That suits technical users and firms that want no Yoraito server in the path, so hosted stays the default.

### Still to verify with real keys

- The full sandbox login, both modes.
- Chrome's Local Network Access rules ask before public sites *fetch* local addresses. Our redirects are top-level navigations from an https page to `127.0.0.1`, which should be allowed, but this needs testing from a real https origin.
- Whether Intuit accepts the hosted service's `state` length (128 characters).

## 2. Excel desktop: Power Query

The daemon hands out two queries (`GET /api/v1/excel/powerquery`, or `yoraito-sync excel m --tenant demo`):

- `YoraitoKey`: a text parameter holding the per-install key;
- `TrialBalance`: `Web.Contents("http://127.0.0.1:8765", [RelativePath = ..., Headers = [#"X-Yoraito-Key" = YoraitoKey]])`, typed with `Currency.Type` for amounts.

What the proof showed:

- No credential prompt. Excel used anonymous access for the loopback source, which is also the only mode that allows custom headers.
- A refresh after the data changed showed the new snapshot. Reopening the saved workbook in a fresh Excel process and refreshing worked too.
- With a wrong key, Excel reports `[Permission Error] The credentials provided for the Web source are invalid`. The fix for the user is to paste the current key into `YoraitoKey`; the help text should say so.
- The key sits in the workbook's `YoraitoKey` query. A copy of the workbook sent to a colleague carries the key, but it only opens the sender's daemon, which the colleague cannot reach. Rotating the key (`yoraito-sync key rotate`) cuts off old copies.

Not covered: Excel for the web cannot reach `127.0.0.1`, so it gets the push approach through Microsoft Graph. Excel for Mac's Power Query web connector is untested.

## 3. Google Sheets: push from the daemon

Apps Script runs on Google's servers and cannot call the user's `127.0.0.1`, so the PRD's sidebar cannot pull. The daemon pushes:

- **Login:** Google's desktop-app flow with a loopback redirect to `http://127.0.0.1:8765/oauth/google/callback`. PKCE (S256) is required for desktop apps, and Google treats a desktop client secret as not confidential. ([OAuth for desktop apps](https://developers.google.com/identity/protocols/oauth2/native-app))
- **Scope:** `drive.file` only. Google classes it as non-sensitive: the app sees only files it created or the user picked for it. The broad `drive` scope is restricted and would need a security assessment. ([Drive API scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth))
- **Writing:** account names come from QuickBooks, so data cells go in with `valueInputOption=RAW`, and a name like `=IMPORTXML(...)` stays text. Only formulas the daemon builds (totals, drill links) use `USER_ENTERED`. A test covers this.
- **Drill-down:** each row links to `http://127.0.0.1:8765/drill/tb/...`, a page showing the value, its snapshot and its source reference. The page needs a browser session cookie. `yoraito-sync open` sets it through a one-time code. The cookie is `SameSite=Lax`, so links clicked inside Google Sheets still send it.

Before launch:

- While the Google consent screen is in "Testing", Google expires refresh tokens after 7 days. Publishing it is a light step because `drive.file` is non-sensitive. ([Refresh token expiration](https://developers.google.com/identity/protocols/oauth2#refresh-token-expiration))
- With `drive.file`, the daemon can write to a sheet it created. Writing into a sheet the user already has needs the Google Picker so the user grants that one file. That is next.
- An in-sheet sidebar can come later as an add-on. Chrome's Local Network Access asks the user before a page reaches local addresses, so the sidebar cannot be the main path.

## 4. Shared code: yoraito-core

`yoraito-core` ([YoraitoAI/yoraito-core#1](https://github.com/YoraitoAI/yoraito-core/pull/1)) holds what every Yoraito tool needs. Sync, billing and cre all need it.

| Module | What it does |
|---|---|
| `secretstore` | OS keychain through `keyring`, with values split across entries. **Measured on Windows:** Credential Manager rejects values over 1,280 characters ("The stub received bad data"). An Intuit access token can be 4,096. So the vault never persists access tokens (they last an hour), and long values are chunked. |
| `installkey`, `localapi` | The per-install key, plus a guard on every request: Host header allowlist (blocks DNS rebinding), Origin check, key or session cookie, no CORS, `frame-ancestors 'none'`. |
| `storage`, `ledger` | Parquet snapshots per tenant and dataset, queried with DuckDB. Identical syncs are not stored twice. Trial balance diff between snapshots. Amounts are `DECIMAL(18,4)`, never float. The `general_ledger` schema follows the PRD and adds class, location, foreign amount and rate. Every row has a `source_ref` for lineage. |
| `ratelimit` | Per-company limiter at 450 a minute and 9 a second, under Intuit's 500 and 10. |
| `oauth` | `state` format, PKCE, pending logins (single use, 10-minute expiry), sealed token handoff. |
| `connectors.quickbooks` | Both login modes, token vault, API client (paged queries, CDC, reports, 401 refresh, 429 wait, `intuit_tid` in errors), report flattener, trial balance pull. |
| `exchange` | The hosted token exchange service. |

Tests: 75 in yoraito-core, 15 in yoraito-sync, all passing.

Storage lives under `~/.yoraito/` (override with `YORAITO_HOME`), so other tools can read what sync pulled. The PRD's `~/.yoraito-sync/storage/tenants/{tenant_id}/{year}.parquet` becomes `~/.yoraito/storage/tenants/{tenant_id}/{dataset}/{snapshot_id}.parquet`, which keeps history. A large general ledger can still be split by year inside a snapshot.

## 5. QuickBooks limits the full build follows

| Limit | Value | Source |
|---|---|---|
| Requests | 500 a minute per company; 10 a second per company and app; 429 means wait 60 s | [Limits and throttles](https://static.developer.intuit.com/output_html/qbo/docs/learn/limits-and-throttles.html) |
| Query page | 1,000 entities | same |
| Request timeout | 120 s | same |
| CDC | last 30 days; at most 1,000 objects; no end date; not for JournalCode, TaxAgency, TimeActivity, TaxCode, TaxRate | [Change data capture](https://developer.intuit.com/app/developer/qbo/docs/learn/explore-the-quickbooks-online-api/change-data-capture) |
| Minor version | 75 and up only since 1 Aug 2025; pinned to 75 | [Intuit developer blog](https://blogs.intuit.com/?p=34635) |

Two consequences for the design:

- CDC cannot be paged. When an entity comes back with 1,000 objects, that entity gets a full re-pull, which also catches deletions. When the last sync is older than 30 days, everything gets a full re-pull.
- A plain `SELECT * FROM Account` returns active accounts only. The trial balance pull asks for `Active IN (true, false)`, because a past period can carry an account that was later made inactive.

## 6. Changes from the PRD

| PRD | Now | Why |
|---|---|---|
| Google Sheets: Apps Script sidebar calling `localhost:8765` | Daemon pushes through the Sheets API | Apps Script runs on Google's servers and cannot reach the user's machine. |
| Excel: Office.js sidebar | Power Query on desktop; Microsoft Graph push for Excel on the web | Power Query needs no add-in and refreshes with Refresh All. Excel on the web cannot reach localhost either. |
| Tokens in the keychain | Refresh tokens in the keychain; access tokens in memory | Windows' 1,280-character limit, and access tokens last an hour anyway. |
| `~/.yoraito-sync/storage/.../{year}.parquet` | `~/.yoraito/storage/.../{dataset}/{snapshot_id}.parquet` | Shared across tools, keeps history for diff, lineage and evidence. |

## 7. Other Yoraito repos on the same core

- **yoraito-billing** (rate cards, exceptions, invoices): storage, evidence hashing, the AI boundary and MCP from core. It can post approved invoices to QuickBooks through the same connector instead of only exporting CSV.
- **yoraito-cre** (leases, CAM reconciliation, work orders): the same core. CAM reconciliation needs each property's actual expenses, which come from the QuickBooks general ledger by class or location, so it reads what sync pulls.
- Both PRDs include a portal for outside people (client proposals; tenant portal). A portal other people log into cannot be local-only and offline. It needs a hosted piece or a tunnel, and that needs a decision.

## 8. Needed to finish

- **Intuit:** a developer account with a sandbox app and keys for live tests, and a decision on where the hosted exchange runs (domain and host).
- **Google:** a Cloud project with an OAuth client of type "Desktop app" and the Sheets API turned on.

## 9. Next, at full scope

1. Sync loop: scheduler, CDC deltas per company, full re-pull fallback, a sync log.
2. General ledger from transactions (JournalEntry, Invoice, Bill, Payment, Deposit, Purchase, Transfer and the rest), with class, location, department and multi-currency fields, checked against the GeneralLedger report.
3. Reports into storage: P&L, balance sheet, general ledger, cash flow, AR and AP aging.
4. Attachments: links to source documents (Attachable).
5. Several companies at once, each with its own limiter and tokens.
6. Excel on the web through Microsoft Graph; Google Picker for existing sheets.
7. MCP tools from the PRD on top of the daemon API.
8. Packaging: one binary, tray icon, start on login; macOS test.

## Run it

`uv sync` installs yoraito-core from GitHub. While the repos are private, git on your machine needs access to YoraitoAI (for example `gh auth setup-git`).

```bash
cd yoraito-sync
uv sync
uv run yoraito-sync demo load
uv run yoraito-sync serve
```

In another terminal: `uv run yoraito-sync excel m --tenant demo` prints the two Power Query queries. To repeat the Excel proof on Windows, see the header of `spike/excel/refresh_proof.ps1`.

Tests: `uv run pytest tests/test_daemon.py` here, and `uv run pytest tests/<file>` in yoraito-core.
