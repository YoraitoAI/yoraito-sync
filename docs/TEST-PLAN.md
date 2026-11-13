# Test plan: Yoraito Sync 0.1

This plan covers testing for the first release of yoraito-sync: what is tested and at which level, on which machines and accounts, the test cases, and when the release is ready. It was written on 11 November 2026 against yoraito-sync main at 919de50 and yoraito-core main at f6548ed, the commit yoraito-sync pins.

- Every case, with its steps, is in [test-cases.csv](test-cases.csv), one row per case. Open it in Excel and add the columns Result (Pass, Fail, Blocked or Not run), Tester, Date, Build and Defect. Where Windows uses a semicolon as the list separator, import it with Data > From Text/CSV instead of double-clicking it.
- The tables below show each case's ID, priority, preconditions and expected result. They were generated from the CSV, which is the source.
- [RELEASE-PLAN.md](RELEASE-PLAN.md) covers signing, app registrations and distribution; [USER-MANUAL.md](USER-MANUAL.md) is the user manual.

## 1. Scope

### In scope

- The Windows installer and the app it installs (window, tray icon, daemon), installed per user.
- Connecting and syncing six accounting systems: QuickBooks Online, Xero, Zoho Books, TallyPrime, NetSuite and Sage Accounting, and keeping them current on a schedule.
- The figures the app produces for each system, compared with the system's own reports.
- The 22 Excel templates, the Excel for the web push, the Google Sheets push and Google Picker.
- Consolidation groups through the API, the command line, MCP and Excel.
- The MCP server's 11 tools and the command line.
- The security of the daemon on 127.0.0.1 and of the data and secrets it keeps.
- Sync time and API calls against each system's limits, and Excel build and refresh time.

### Goals

- Every figure yoraito-sync shows for a company equals the accounting system's own report for the same date and basis, except where connect.md documents a difference (TallyPrime's closing stock, NetSuite's posting periods, Sage's aging).
- An accountant can install the app, connect a company and build a workbook with the user manual alone.
- No other website, Windows user, PC or file can read a ledger or a secret through the app.
- Each system shipped as fully supported has passed its live checklist (section 5).

### Out of scope

- What the README lists as not built: a screen for editing the chart-of-accounts mapping, and sidebars inside Excel and Google Sheets.
- A packaged build for macOS or Linux. The automated suite runs on Linux; nothing else is tested there.
- The servers behind the hosted QuickBooks exchange and the NetSuite relay. Their code is tested in yoraito-core and in the relay's repository; this plan tests them only as the app uses them (QBO-02, QBO-L16, SEC-16 to SEC-18).
- yoraito-mcp's shared server, which loads the same tools as a pack. The automated tests cover the pack.
- Writing to accounting systems: the app never writes. Testers change test companies by hand in the accounting system to check incremental syncs.
- Accessibility audits and translations.

## 2. Test levels

### 2.1 Automated tests

`.github/workflows/tests.yml` runs on every pull request and every push to main, on ubuntu-latest and windows-latest: `uv sync --frozen --all-extras`, `ruff check src tests` (ruff 0.17.4: pyflakes and syntax errors) and the whole pytest suite. yoraito-core has the same workflow. The tests run the real code against fakes that answer in the shapes each vendor documents (Intuit, the hosted exchange, Google, Microsoft Graph, Xero, Zoho, TallyPrime, NetSuite, Sage); none calls a live service.

The counts come from `pytest --collect-only`, one file at a time, on 13 November 2026; a parametrized test counts once per parameter set.

yoraito-sync: 261 tests in 20 files.

| Area | Files (tests) | Tests |
|---|---|---|
| Daemon, local guard, QuickBooks and Google logins, drill page, formula text in Sheets | test_daemon.py (10) | 10 |
| Sync loop, schedule, shared rate limiter, first sync on connect | test_sync_loop.py (14) | 14 |
| Connect and sync per system | test_xero_sync.py (6), test_zoho_sync.py (6), test_tally_sync.py (25), test_netsuite_sync.py (13), test_sage_sync.py (9) | 59 |
| Reports, ledger analyses, template specs, Power Query code, which templates a company has data for | test_analysis_tables.py (26), test_templates.py (12), test_excel.py (5), test_template_availability.py (14) | 57 |
| Excel for the web | test_graph.py (20), test_excel_online.py (10) | 30 |
| Google Picker and the chosen sheet | test_sheets_picker.py (8) | 8 |
| Consolidation routes, the `groups` command, `sync_coa_map` | test_consolidation_api.py (11) | 11 |
| MCP server, read-only SQL, lineage, schedule, CSV export | test_mcp_server.py (15), test_ai_api.py (12) | 27 |
| Window and tray client: install key, messages, workbook build, connecting, the Settings dialog's checks and saving, groups, the AI assistant entry, a second start, a tray without a display, removing a company | test_gui_api.py (33) | 33 |
| Removing a company: logins revoked, shared or forgotten; stored books kept or deleted; what can't be removed | test_remove_company.py (6) | 6 |
| settings.json: loading, and the message for a broken file | test_settings.py (6) | 6 |

yoraito-core: 295 tests in 18 files.

| Area | Files (tests) | Tests |
|---|---|---|
| Snapshot storage, ledger schema, money parsing | test_storage.py (27), test_money.py (13) | 40 |
| Local API guard, OAuth state and PKCE, keychain store, rate limiter | test_localapi.py (11), test_oauth.py (12), test_secretstore.py (5), test_ratelimit.py (3) | 31 |
| Hosted QuickBooks exchange | test_exchange.py (6) | 6 |
| Connector interface | test_connector.py (5) | 5 |
| QuickBooks Online | test_quickbooks.py (17), test_quickbooks_ledger.py (17), test_quickbooks_pulls.py (5) | 39 |
| Xero | test_xero.py (19) | 19 |
| Zoho Books | test_zoho.py (22) | 22 |
| TallyPrime | test_tally.py (33) | 33 |
| NetSuite | test_netsuite.py (41) | 41 |
| Sage Accounting | test_sage.py (31) | 31 |
| Consolidation | test_consolidation.py (18) | 18 |
| MCP scaffold: audit log, daemon client | test_mcp.py (10) | 10 |

What the automated tests cannot reach, and the manual levels below cover:
- live accounting APIs, and what each vendor leaves undocumented (section 5);
- Excel itself: CI checks the workbook spec and the Power Query code, but building a workbook and refreshing it need Excel on Windows;
- Windows Credential Manager (the tests use an in-memory store);
- the packaged exe beyond install and uninstall, and the window and tray on screen.

### 2.2 Build and installer checks in CI

`.github/workflows/windows-build.yml` runs on every push to main and on `v*` tags. It builds `yoraito-sync.exe` with PyInstaller and `yoraito-sync-setup.exe` with Inno Setup (`REQUIRE_INSTALLER=1`, so a missing Inno Setup fails the run), installs silently with `/CURRENTUSER` into a temporary folder, checks the exe is there, uninstalls silently and checks the exe is gone. A tag also creates the GitHub release. The workflow never starts the app, and it does not cover SmartScreen, upgrades, the data folder on uninstall or Windows 10; the INS cases do.

### 2.3 Manual tests on Windows

177 cases in section 4, in 17 areas.

### 2.4 Live tests against real accounting accounts

80 checks in section 5, one checklist per system. No live account is available yet; section 3 lists what each system needs and who provides it.

### 2.5 Security tests

30 cases in section 6, including an optional Strix scan.

### 2.6 Performance and limits

10 cases in section 7, with proposed targets.

### 2.7 Upgrade and uninstall

INS-11 to INS-19 run on a clean VM for every release candidate. For the rollback check that RELEASE-PLAN section 6 asks for, install the previous release over the new one on the same VM, repeat INS-14, and record the result in the release notes.

### 2.8 User acceptance

In week 4, two or three accountants from the beta firms use the release candidate on their own PCs. Each does these tasks with the user manual and no other help:

| Task | What the accountant does |
|---|---|
| UAT-1 | Downloads the installer, installs it, loads the demo company and builds the demo workbook. |
| UAT-2 | Connects one company in a system they use: a test company, or a client's company with the firm's consent. |
| UAT-3 | Builds a workbook for it and does one real month-end task with it, such as tying out the trial balance or reviewing the P&L by month, using at least one formula that looks up by Key. |
| UAT-4 | The next working day, opens the workbook after the overnight schedule and compares one figure with the accounting system. |
| UAT-5 | Optional: pushes the trial balance to Google Sheets or Excel for the web. |

The tester sits in or joins by screen share, notes how long each task takes and every point where the accountant got stuck, and logs defects as in section 9. Acceptance: each accountant finishes UAT-1 to UAT-4 without help beyond the manual, and every figure they compared matches. While decision 1 is open, an installer-only PC can connect only QuickBooks, so UAT-2 uses QuickBooks or a developer sets up a source install. Client data stays on the accountant's PC, and screenshots attached to defects have client names blurred.

## 3. Environments

### Test PCs

| Code | Machine | Used for |
|---|---|---|
| VM-W11 | Windows 11 x64 VM, no Office, standard (non-admin) user; a checkpoint taken before the first install and restored before every installer run | INS, SmartScreen |
| VM-W10 | Windows 10 22H2 x64 VM set up the same way | INS-20 |
| PC-XL | Windows 11 x64 with Microsoft 365 Apps (Excel desktop, 64-bit), Edge and Chrome | Most cases |
| PC-XL10 | Windows 10 22H2 x64 with Microsoft 365 Excel | XL-13 and the release checklist |
| PC-NOXL | Windows 11 x64 without Office | XL-11 |
| SRC | A source install of the build's commit on PC-XL: `uv sync --all-extras`, with read access to YoraitoAI/yoraito-core | The command line, MCP, demo variant 2, and every system except QuickBooks while decision 1 is open |
| LAN-PC | A second Windows PC on the same network | TallyPrime on another PC, SEC-02, XL-07 |
| PROXY | mitmproxy on PC-XL. Start the source install with `HTTPS_PROXY=http://127.0.0.1:8080` and `SSL_CERT_FILE` set to a CA bundle that includes mitmproxy's certificate; the daemon's HTTP client reads both from the environment. TallyPrime's client ignores proxies by design. | Call counts and throttling (QBO-L15, PERF) |

Windows 10 has been out of Microsoft's support since 14 October 2025, but accountants' PCs still run it, so it stays in the release checklist.

Builds come from the Windows build workflow's artifact for the commit under test, or from the GitHub release for a tag. Record the installer version and commit with every result.

A proxy capture holds access tokens. Keep it on the test PC, delete it once the counts are recorded, and never attach it to an issue.

### Accounts

None of these is available yet. A QuickBooks sandbox is expected from Neeraj; the others need owners (decision 12). Owners invite the tester's own login; nobody sends passwords in chat or email.

| System (code) | What is needed | Data in it | Provider |
|---|---|---|---|
| QuickBooks Online, sandbox (QBO-SBX) | Intuit developer account; an app with the Accounting scope and the redirect `http://localhost:8765/oauth/qbo/callback`; two sandbox companies, one US (USD) and one UK (GBP) | Transactions from the start of the previous fiscal year to today; multicurrency on in one company; a budget for this fiscal year; classes and locations; one company whose fiscal year starts in April | Neeraj |
| QuickBooks Online, hosted (QBO-HOSTED) | Yoraito's production Intuit app, the hosted exchange deployed (RELEASE-PLAN section 4), and a QuickBooks Online trial company | A few months of transactions | Neeraj, with whoever deploys the exchange |
| Xero (XERO) | A developer app of type Auth code with PKCE and the redirect `http://localhost:8765/oauth/xero/callback`; Xero's Demo Company and one trial organisation; the Advanced tier only if RELEASE-PLAN decision 3 says so | Multicurrency, two tracking categories, an overall budget, 12 months of activity | To be named |
| Zoho Books (ZOHO) | A server-based client in Zoho's API console with Multi DC on; one Free-plan organisation in the US data centre and one in the EU or India data centre | Foreign-currency invoices; open invoices and bills that are sent, overdue and partly paid; one closed earlier year; an April fiscal year in one organisation | To be named |
| TallyPrime (TALLY) | TallyPrime on a Windows PC on the office network, with its HTTP server on. Educational mode is enough: it limits voucher dates to the 1st, 2nd and 31st of a month. | A company with integrated inventory and GST; Sundry Debtors and Creditors with open bills; two financial years; a cancelled voucher, an optional voucher, a sales order and a memorandum voucher; ledgers named in Hindi | To be named |
| NetSuite (NETSUITE) | A sandbox or developer account with OneWorld, REST Web Services and OAuth 2.0 on; a role with the permissions in connect.md; two integration records, one public and one confidential; the relay from netsuite-relay#1 | Two or more subsidiaries in different currencies and an elimination subsidiary; 12 months of transactions; an account of every type in NS-L06; a secondary accounting book if Multi-Book is available | To be named |
| Sage Accounting (SAGE-UK, SAGE-US) | An app in Sage Developer Self Service; trial businesses: one UK, one US, and one UK business on cash accounting; a second Sage user with a restricted role | Multi-currency on in one business; part-paid invoices; one unallocated credit note | To be named |
| Google (GOOGLE) | A Google Cloud project with a Desktop OAuth client, the Sheets and Picker APIs on, an API key restricted to the Picker API, and the project number; a test Google account | None | To be named |
| Microsoft (MS-WORK, MS-PERSONAL) | An Entra app registration set up as the setup guide says, in a work or school tenant with OneDrive for Business; a personal Outlook.com account for XLW-02. Excel for the web works only with work or school accounts. | None | To be named |
| AI client (AI-CLIENT) | Claude Desktop and MCP Inspector (`npx @modelcontextprotocol/inspector`) on PC-XL | None | Tester |

Testing uses test companies only. A client's real books appear only in UAT, with the firm's consent.

## 4. Manual test cases

177 cases. The steps for each are in test-cases.csv; codes in its Needs column refer to section 3. Sections 5 to 7 add 120 more rows to the CSV (80 live checks, 30 security cases and 10 performance cases), 295 in all: 178 P1, 97 P2 and 20 P3.

- P1: must pass for the release.
- P2: should pass; a failure needs a fix or a release-owner decision recorded in its issue.
- P3: run when time allows.

| Area | Cases | P1 | P2 | P3 |
|---|---|---|---|---|
| Installer | 22 | 11 | 10 | 1 |
| Window and tray | 17 | 6 | 8 | 3 |
| Demo company | 8 | 6 | 0 | 2 |
| QuickBooks Online | 4 | 4 | 0 | 0 |
| Xero | 4 | 4 | 0 | 0 |
| Zoho Books | 3 | 3 | 0 | 0 |
| TallyPrime | 5 | 4 | 1 | 0 |
| NetSuite | 3 | 3 | 0 | 0 |
| Sage Accounting | 3 | 3 | 0 | 0 |
| Schedule | 8 | 4 | 3 | 1 |
| Excel templates | 17 | 11 | 3 | 3 |
| Excel for the web | 10 | 7 | 3 | 0 |
| Google Sheets | 12 | 6 | 5 | 1 |
| Consolidation | 15 | 11 | 3 | 1 |
| MCP | 17 | 10 | 7 | 0 |
| Command line | 14 | 9 | 5 | 0 |
| Errors and messages | 15 | 7 | 8 | 0 |
| Total | 177 | 109 | 56 | 12 |

### Installer

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| INS-01 | SmartScreen warning on the unsigned installer | P1 | VM reverted to its clean checkpoint; signed in as a standard user; unsigned installer downloaded with Edge from the build's artifact or release, so it carries the Mark of the Web. | The 'Windows protected your PC' dialog shows 'Publisher: Unknown publisher' and a Run anyway button. |
| INS-02 | Install for the current user without admin rights | P1 | INS-01 dialog open. | Setup finishes without a User Account Control prompt, and %LOCALAPPDATA%\Programs\Yoraito Sync\yoraito-sync.exe exists. |
| INS-03 | First run opens the window | P1 | INS-02 finished with 'Launch Yoraito Sync' ticked. | The window's header shows 'Running' in green within 30 seconds of Finish. |
| INS-04 | No firewall prompt on first run | P2 | INS-03 on a VM with Windows Defender Firewall on and default rules. | No Windows Defender Firewall prompt asks to allow yoraito-sync.exe on a network. |
| INS-05 | First-run window state | P2 | INS-03 on a VM that had no %USERPROFILE%\.yoraito folder before the install. | Connections reads 'No company connected yet' and the Sync box reads 'Click Connect... to connect a company, or load the demo company.' |
| INS-06 | Start menu entries | P2 | INS-02 done. | The folder holds exactly three entries: Yoraito Sync, Read me and Uninstall Yoraito Sync. |
| INS-07 | Start at sign-in when chosen | P2 | Clean VM; install with 'Start Yoraito Sync when I sign in to Windows' ticked. | Within 1 minute of sign-in the window opens and its header shows 'Running'. |
| INS-08 | No start at sign-in when not chosen | P3 | Clean VM; install with the startup option unticked. | HKCU\...\CurrentVersion\Run has no value named YoraitoSync. |
| INS-09 | Installed version in Apps | P1 | INS-02 done; the build's version is known (the tag without its v, or &lt;pyproject version&gt;+&lt;commit&gt; for a main build). | One Yoraito Sync entry is listed, with the build's version. |
| INS-10 | Window footer shows the same version | P2 | INS-09 on a release build whose version was set in both pyproject.toml and src/yoraito_sync/__init__.py. | The footer reads 'yoraito-sync &lt;version&gt;' with the version Apps shows. |
| INS-11 | Upgrade replaces the older version | P1 | VM with an older build installed from an earlier main artifact; demo loaded; app running. | Settings &gt; Apps lists one Yoraito Sync entry, with the new version. |
| INS-12 | Upgrade closes the running app | P1 | As INS-11, with the window closed to the tray. | Setup closes Yoraito Sync by itself: no 'Setup was unable to automatically close all applications' message and no restart request. |
| INS-13 | Upgrade keeps the data folder | P1 | As INS-11. Before upgrading, in PowerShell: Get-ChildItem -Recurse -File $env:USERPROFILE\.yoraito \| ForEach-Object FullName &gt; $env:TEMP\before.txt | Compare-Object lists no file that is only in before.txt. |
| INS-14 | A connected company syncs after the upgrade without a new login | P1 | Older build with a QuickBooks sandbox company connected and synced. | The Sync box shows 'Last sync &lt;time&gt;: done' and no browser login opens. |
| INS-15 | Uninstall keeps the data folder | P1 | App installed; demo loaded; file list saved as in INS-13. | Compare-Object lists no file that is only in the list taken before the uninstall. |
| INS-16 | Uninstall removes the program and shortcuts | P1 | INS-15 done. | %LOCALAPPDATA%\Programs\Yoraito Sync no longer exists, and neither the Start menu folder nor the desktop shortcut remains. |
| INS-17 | Uninstall removes the sign-in entry | P2 | Installed with the startup option; then uninstalled. | HKCU\...\CurrentVersion\Run has no value named YoraitoSync. |
| INS-18 | Uninstall while the app runs | P2 | App running in the tray. | Uninstall closes the app and removes yoraito-sync.exe without asking for a restart. |
| INS-19 | Reinstall finds the kept data | P2 | INS-15 done. | The Company list shows the companies that were there before the uninstall. |
| INS-20 | Install and first run on Windows 10 | P1 | Windows 10 22H2 x64 VM at its clean checkpoint; standard user. | The window's header shows 'Running' within 30 seconds of Finish. |
| INS-21 | Defender scan | P2 | INS-02 done; Microsoft Defender on with current signatures. | Defender reports no threats for either file. |
| INS-22 | Windows user name with a space and an accent | P2 | VM with a local user whose name has a space and an accented letter, for example an e with an acute accent. | 'demo' appears in the Company list within 30 seconds. |

### Window and tray

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| WIN-01 | Closing the window keeps the app in the tray | P1 | App running; window open; first close in this session. | The window disappears, the round Y icon stays in the tray, and Windows shows 'Still running and syncing in the background. Quit from the tray icon.' |
| WIN-02 | The tray notification appears once | P3 | WIN-01 done in this session. | No notification appears the second time. |
| WIN-03 | Reopen the window from the tray | P1 | Window closed to the tray; a company selected before closing. | The window comes to the front with the same company selected. |
| WIN-04 | Quit from the tray ends the app | P1 | App running. | http://127.0.0.1:8765/api/health no longer answers, and Task Manager shows no yoraito-sync.exe. |
| WIN-05 | Tray status text | P2 | App running; no sync running; every last sync ok. | The tooltip reads 'Yoraito Sync: Running' and the menu shows 'Status: Running'. |
| WIN-06 | Tray shows a running sync | P2 | A connected company whose full sync takes more than a minute; source install. | Within 30 seconds the icon turns yellow and the menu shows 'Status: Syncing'. |
| WIN-07 | Tray shows a failed sync | P1 | A connected company. | The tray icon is red and its menu shows 'Status: Last sync failed'. |
| WIN-08 | Sync all companies from the tray | P2 | Two connected companies, neither syncing. | Windows shows the notification 'Sync started' with 'Syncing 2 companies.' |
| WIN-09 | Sync all with nothing connected | P3 | Only the demo company. | Windows shows the notification 'Nothing to sync' with 'No company is connected yet.' |
| WIN-10 | Open dashboard | P2 | Demo loaded. | The default browser shows a page titled 'yoraito-sync' that lists demo under 'Companies with data:'. |
| WIN-11 | Settings button | P2 | Fresh install with no settings.json yet. | Explorer opens %USERPROFILE%\.yoraito\sync, which now contains settings.json. |
| WIN-12 | Sync box updates after a sync | P1 | A connected company selected. | Within 30 seconds of the sync finishing, the Sync box shows 'Last sync &lt;date time&gt;: done'. |
| WIN-13 | Company labels | P2 | Demo loaded and one company connected. | The connected company shows as '&lt;name&gt; (&lt;tenant id&gt;)' and the demo as 'demo'. |
| WIN-14 | Second start uses the running app | P2 | App running. | The running window comes to the front; no second window or tray icon appears. |
| WIN-15 | Display scaling | P3 | Windows display scale set to 150%. | Every button and label in the window is fully visible. |
| WIN-16 | Remove a connected company, keeping its books | P1 | A connected company with at least one sync. | After Remove..., Yes, No: the message says it was removed and its login revoked; the company stays in the list without syncing; its Windows Credential Manager entry is gone; a workbook for it still refreshes. |
| WIN-17 | Delete the demo company's books | P2 | Demo loaded. | After Remove... and Yes, demo leaves the Company list and %USERPROFILE%\.yoraito\storage\tenants\demo is gone. |

### Demo company

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| DEMO-01 | Load the demo company | P1 | Fresh install. | 'demo' appears in the Company list within 30 seconds. |
| DEMO-02 | Sync now on the demo explains why not | P1 | Demo selected. | A dialog says 'Could not start the sync: that company is not connected to an accounting system, so there is nothing to sync.' |
| DEMO-03 | Sync box for the demo | P3 | Demo selected. | The Sync box reads 'Not connected, so it does not sync.' |
| DEMO-04 | Build every template for the demo | P1 | Demo selected; template list on 'All templates'. | The Excel box shows 'Saved &lt;full path&gt;' and a dialog asks 'Saved &lt;file name&gt;. Open it in Excel now?' |
| DEMO-05 | The demo workbook's sheets | P1 | DEMO-04 workbook open in Excel. | The workbook has 23 sheets: the 22 template sheets from Trial Balance to Budget vs Actual Monthly, then About. |
| DEMO-06 | The demo trial balance balances | P1 | DEMO-04 workbook open. | The Debit total and the Credit total both show 97,550.25. |
| DEMO-07 | Every demo sheet has data | P1 | DEMO-04 workbook open. | Each of the 22 template sheets has at least one data row under its header row (row 4). |
| DEMO-08 | Loading the demo twice | P3 | Demo loaded. | The Company list still shows one 'demo'. |

### QuickBooks Online

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| QBO-01 | Connect a sandbox company with your own Intuit app | P1 | Source install; Intuit app keys saved with yoraito-sync qbo set-app; settings qbo_mode byo, qbo_environment sandbox, qbo_byo_redirect_uri http://localhost:8765/oauth/qbo/callback (also registered in the Intuit app). | The browser shows 'QuickBooks connected' and the Company list shows '&lt;company name&gt; (qbo-&lt;realm id&gt;)' within 1 minute. |
| QBO-02 | Connect with the hosted login on an installer-only PC | P1 | Release build whose defaults hold the hosted exchange URL and client id (RELEASE-PLAN section 4); clean VM. | The browser shows 'QuickBooks connected' and the Company list shows '&lt;company name&gt; (qbo-&lt;realm id&gt;)' within 1 minute. |
| QBO-03 | First sync | P1 | QBO-01 or QBO-02 done. | The oldest log entry for the company has ok true, mode full and reason 'requested'. |
| QBO-04 | Incremental sync | P1 | QBO-03 done. | The newest entry has ok true, mode incremental, and the bill's month in months. |

### Xero

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| XERO-01 | Connect organisations | P1 | Source install; xero_client_id set to a PKCE app whose redirect is http://localhost:8765/oauth/xero/callback. | yoraito-sync sync status lists both organisations as xero-&lt;tenant id&gt;. |
| XERO-02 | First sync | P1 | XERO-01 done. | Each organisation's oldest log entry has ok true and mode full. |
| XERO-03 | Incremental sync without the Journals endpoint | P1 | XERO-02 done on an app below Xero's Advanced tier. | The newest entry has ok true, mode incremental and reason 'xero cannot list changes; last 3 months'. |
| XERO-04 | Incremental sync with the Journals endpoint | P1 | XERO-02 done on an app with Journals access (RELEASE-PLAN decision 3). | The newest entry has ok true, mode incremental, and the journal's month in months. |

### Zoho Books

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| ZOHO-01 | Connect a Zoho Books login | P1 | Source install; Zoho server-based client with Multi DC on and redirect http://localhost:8765/oauth/zoho/callback; keys saved with yoraito-sync zoho set-app. | yoraito-sync sync status lists every Zoho Books organisation of the login as zoho-&lt;organization id&gt;. |
| ZOHO-02 | First sync | P1 | ZOHO-01 done. | Each organisation's oldest log entry has ok true and mode full. |
| ZOHO-03 | Incremental sync | P1 | ZOHO-02 done. | The newest entry has ok true, mode incremental and reason 'zoho cannot list changes; last 3 months'. |

### TallyPrime

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| TALLY-01 | List the open companies | P1 | TallyPrime running on this PC with its HTTP server on port 9000 and the test company open; source install. | Each open company is printed as '&lt;name&gt;  (tally-&lt;guid&gt;)'. |
| TALLY-02 | Connect a company | P1 | TALLY-01 done. | The command prints 'Connected &lt;name&gt; as tally-&lt;guid&gt;. The first sync has started.' |
| TALLY-03 | First sync | P1 | TALLY-02 done. | The oldest log entry has ok true and mode full. |
| TALLY-04 | Incremental sync | P1 | TALLY-03 done. | The newest entry has ok true, mode incremental and reason 'tally cannot list changes; last 3 months'. |
| TALLY-05 | Connect a TallyPrime on another office PC by name | P2 | TallyPrime runs on LAN-PC with its HTTP server reachable on port 9000; the PC's name resolves to a private address. | The command prints 'Connected &lt;name&gt; as tally-&lt;guid&gt;. The first sync has started.' |

### NetSuite

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| NS-01 | Connect a OneWorld account through the relay | P1 | Source install; integration record (Public Client, Authorization Code Grant, REST Web Services) whose redirect URI is the relay page; yoraito-sync netsuite set-app done with that https address. | The browser ends on 'NetSuite connected', and sync status lists one netsuite-&lt;account&gt;-&lt;subsidiary id&gt; per active subsidiary that is not an elimination subsidiary. |
| NS-02 | First sync of each subsidiary | P1 | NS-01 done. | Each subsidiary's oldest log entry has ok true and mode full. |
| NS-03 | Incremental sync | P1 | NS-02 done. | The newest entry has ok true, mode incremental, and the transaction's month in months. |

### Sage Accounting

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| SAGE-01 | Connect a Sage login | P1 | Source install; Sage app with callback http://localhost:8765/oauth/sage/callback; keys saved with yoraito-sync sage set-app. | The browser shows 'Sage Accounting connected' and sync status lists every active business of the login as sage-&lt;business id&gt;. |
| SAGE-02 | First sync | P1 | SAGE-01 done. | Each business's oldest log entry has ok true and mode full. |
| SAGE-03 | Incremental sync | P1 | SAGE-02 done. | The newest entry has ok true, mode incremental, and the invoice's month in months. |

### Schedule

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| SCH-01 | Hourly schedule for QuickBooks | P1 | A QuickBooks company connected; default settings; app left running for 3 hours with no manual syncs. | Consecutive scheduled entries start 55 to 65 minutes apart. |
| SCH-02 | Each system's default interval | P1 | One company per available system connected; default settings; app left running for 13 hours with no manual syncs. | Consecutive scheduled entries are about 60 minutes apart for QuickBooks and Sage, 120 for TallyPrime and NetSuite, 240 for Xero and 360 for Zoho (each within 5 minutes). |
| SCH-03 | Interval 0 turns the schedule off | P1 | A connected company; sync_interval_minutes set to 0 in settings.json; app restarted. | No new log entry appears in those 2 hours. |
| SCH-04 | Changing the interval through MCP takes effect without a restart | P2 | A QuickBooks company connected; MCP client set up (MCP-01). | settings.json holds sync_interval_minutes 30, and after the first scheduled sync following the change, entries are 30 minutes apart (within 5 minutes). |
| SCH-05 | Weekly full sync | P2 | A connected company synced at least once. With the app stopped, set last_full_at in %USERPROFILE%\.yoraito\sync\state\&lt;tenant&gt;.json to 8 days ago. | The newest entry has mode full and reason 'weekly full refresh (7 days)'. |
| SCH-06 | QuickBooks falls back to a full sync after 30 days | P2 | A QuickBooks company synced at least once. With the app stopped, set cdc_since in its state file to 31 days ago. | The newest entry has mode full and reason 'last sync is older than CDC's 30 days'. |
| SCH-07 | The schedule runs with the window closed | P1 | A QuickBooks company connected; default settings. | A scheduled entry started while the window was closed. |
| SCH-08 | Sleep through a scheduled sync | P3 | A QuickBooks company connected; default settings. | A scheduled entry started within 65 minutes of waking. |

### Excel templates

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| XL-01 | Build every template for a QuickBooks company | P1 | QuickBooks company with a budget for this fiscal year, synced (QBO-03); PC with Excel. | The Excel box shows 'Saved &lt;full path&gt;' and the workbook opens with 22 template sheets and About. |
| XL-02 | Refresh All picks up a new sync | P1 | Source install; demo loaded with yoraito-sync demo load; workbook from DEMO-04 open. | The Trial Balance sheet shows Checking 47,900.25 and Rent or Lease 24,250.00. |
| XL-03 | The workbook refreshes when opened | P1 | XL-02 done; workbook closed. | The Trial Balance sheet shows Checking 48,150.25. |
| XL-04 | Lookups by Key survive a refresh | P1 | Demo workbook open; demo loaded (variant 1). | The XLOOKUP on Key 7 (Rent or Lease) shows 24,250.00 after the refresh. |
| XL-05 | Rotating the key stops old workbooks | P1 | Demo workbook built; app running. | The refresh fails with an error that contains 'yoraito-sync answered 401: install_key_required'. |
| XL-06 | Pasting the new key restores refresh | P1 | XL-05 done. | Refresh All finishes with no error. |
| XL-07 | A workbook copied to another PC | P2 | Demo workbook from this PC; LAN-PC runs Yoraito Sync with the demo loaded and its own key. | The refresh fails with an error that contains 'yoraito-sync answered 401: install_key_required'. |
| XL-08 | Refresh while the app is not running | P1 | Demo workbook open after a successful refresh. | Excel reports a refresh error and every table keeps the values it had before. |
| XL-09 | One template only | P2 | Demo selected. | The workbook has two sheets: Trial Balance and About. |
| XL-10 | The builder never overwrites a file | P1 | An .xlsx file already exists. | A dialog says 'That file already exists. Choose a new name; the builder never writes over a file.' and the file is unchanged. |
| XL-11 | A PC without Excel | P1 | Windows PC with no Microsoft Office; demo loaded. | A dialog starting 'Could not build the workbook: Excel could not build the workbook' appears and no file is created. |
| XL-12 | Every template for a company outside QuickBooks | P1 | A Zoho Books or TallyPrime company synced (no cash flow report, no budget). | The build finishes and the workbook is saved, and the dialog lists under 'Left out, because the company has no data for them:' at least Statement of cash flows and Budget versus actual, each with its reason. |
| XL-13 | Refresh on Windows 10 | P1 | Windows 10 with Microsoft 365 Excel; demo loaded. | Refresh All finishes with no error. |
| XL-14 | No prompt on the first open | P2 | A workbook built on this PC, never opened. | No credential, privacy-level or 'Access Web content' prompt appears. |
| XL-15 | Money format | P3 | Demo workbook open. | The negative amount shows in brackets, for example (1,234.00). |
| XL-16 | Changing the port breaks older workbooks | P3 | Demo workbook built on port 8765; port set to 8766 in settings.json; app restarted. | The refresh fails with a connection error, and a workbook built after the change refreshes with no error. |
| XL-17 | Paste the Power Query code by hand | P3 | Source install; demo loaded. | The TrialBalance table has 8 rows. |

### Excel for the web

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| XLW-01 | Connect a work or school account | P1 | Source install; ms_client_id set to an Entra app registered as the setup guide says. | The browser shows 'Microsoft connected' and names the signed-in account. |
| XLW-02 | A personal Microsoft account is refused | P1 | Source install; ms_tenant common; microsoft connect done with an Outlook.com account; demo loaded. | The command exits with 'The push failed: This Microsoft account has a personal OneDrive.' followed by the rest of that message, and no Yoraito folder appears in that OneDrive. |
| XLW-03 | First push of the trial balance | P1 | XLW-01 done; demo loaded. | The command prints 'Trial Balance: 8 rows' and a link, and OneDrive has Yoraito\demo.xlsx. |
| XLW-04 | Sheet layout | P1 | XLW-03 done. | Row 1 reads 'Trial balance as of 2026-10-31 (USD)', row 2 ends with 'Last pushed &lt;date&gt; &lt;time&gt; UTC.', row 4 is the bold header with a Key column, and data starts on row 5. |
| XLW-05 | Values only | P1 | XLW-03 done. | No cell on the pushed Trial Balance sheet holds a formula. |
| XLW-06 | Push every template | P1 | XLW-03 done. | The workbook has 22 sheets, named as the desktop template sheets. |
| XLW-07 | A second push leaves other sheets alone | P1 | XLW-06 done; a sheet 'Notes' added by hand with =1+1 in A1. | 'Notes' still holds =1+1 in A1. |
| XLW-08 | A moved and renamed workbook is found again | P2 | XLW-03 done. | The renamed workbook's 'Last pushed' line shows the new time and no new Yoraito\demo.xlsx is created. |
| XLW-09 | Push status | P2 | XLW-03 done. | The output shows running false, microsoft.connected true, the workbook's name and link, and last_push.ok true. |
| XLW-10 | A revoked Microsoft session | P2 | XLW-01 done; the account's sessions revoked (My Account &gt; Sign out everywhere, or an admin revokes them). | The command exits with 'The push failed:' and a message that ends 'Connect Microsoft again (yoraito-sync microsoft connect).' |

### Google Sheets

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| GS-01 | Connect Google | P1 | google_client_id and google_client_secret set in settings.json (Desktop app client); app restarted. | The browser shows 'Google connected'. |
| GS-02 | First push creates a spreadsheet | P1 | GS-01 done; demo selected. | The dialog says 'Wrote 8 rows. Open the spreadsheet?' and Yes opens a spreadsheet titled 'Yoraito - demo - Trial Balance'. |
| GS-03 | Sheet content | P1 | GS-02 done. | Row 4 holds Account code, Account, Type, Debit, Credit, Net, Source; rows 5 to 12 hold the 8 accounts; row 13 is Total with 97,550.25 under Debit and Credit. |
| GS-04 | Push again into the same spreadsheet | P1 | GS-02 done. | The same spreadsheet's Trial Balance tab is rewritten and no new spreadsheet appears in Drive. |
| GS-05 | The open link with a browser session | P2 | GS-02 done; tray &gt; Open dashboard used in the same browser first. | A page titled 'Checking' shows Debit 48,150.25, As of 2026-10-31, the snapshot id and a Source reference. |
| GS-06 | Choose an existing spreadsheet with Google Picker | P1 | Source install; google_api_key and google_app_id set; Google connected; an existing spreadsheet with a tab 'Board pack'. | The page says 'Done. Pushes for this company now write into' followed by the spreadsheet's title. |
| GS-07 | Push into the chosen spreadsheet | P1 | GS-06 done. | A 'Trial Balance' tab holds the trial balance and the 'Board pack' tab is unchanged. |
| GS-08 | Picker cancelled | P3 | As GS-06. | The page says 'Nothing was chosen. Click the button to try again.' |
| GS-09 | Picker not set up | P2 | google_api_key empty; Google connected. | The browser shows a page titled 'Google Picker is not ready' that names google_api_key and google_app_id. |
| GS-10 | Wrong project number | P2 | google_app_id set to another project's number. | The page says 'Could not save the choice: yoraito-sync cannot open that spreadsheet' followed by Google's reason. |
| GS-11 | A spreadsheet the app was never given | P2 | A spreadsheet created by hand in the same Google account, not picked. | A dialog starting 'Could not push to Google Sheets: Sheets API' appears and the spreadsheet is unchanged. |
| GS-12 | Google access removed | P2 | GS-01 done; then the app removed at myaccount.google.com &gt; Security &gt; third-party access. | A dialog says 'Could not push to Google Sheets: Google refresh failed with 400; connect again'. |

### Consolidation

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| CONS-01 | Create a group from the demo | P1 | Source install; demo loaded; app running. | The output shows group_id group-demo with member demo and reporting_currency USD. |
| CONS-02 | Suggest a mapping | P1 | CONS-01 done. | The last line reads 'Suggested &lt;n&gt; rule(s); 0 account(s) already had one;' with n above 0. |
| CONS-03 | Suggesting again keeps existing rules | P1 | CONS-02 done. | The last line reads 'Suggested 0 rule(s); &lt;n&gt; account(s) already had one;' with n from CONS-02. |
| CONS-04 | Unconfirmed suggestions block a consolidation | P1 | CONS-02 done; nothing confirmed. | The command exits with '409 mapping_incomplete:' followed by what is missing. |
| CONS-05 | Confirm and validate | P1 | CONS-02 done; MCP Inspector or an AI client connected (MCP-01). | The last line reads 'Ready to consolidate.' |
| CONS-06 | Consolidate the demo group | P1 | CONS-05 done. | The output's trial_balance.balanced is true. |
| CONS-07 | Group lines equal the member accounts behind them | P1 | CONS-06 done. | Every standard line equals the sum of its mapped demo accounts, to the cent. |
| CONS-08 | Excel workbook for a group | P1 | CONS-06 done. | The workbook has four sheets: Trial Balance, P&L by Month, Balance Sheet and About. |
| CONS-09 | Ledger templates are refused for a group | P2 | CONS-06 done. | The command exits with 'group-demo is a consolidation group; it has the trial-balance, pnl-monthly, balance-sheet templates, not general-ledger'. |
| CONS-10 | A group is never synced | P2 | CONS-01 done. | The command exits with an error that names groups_are_not_synced. |
| CONS-11 | Missing exchange rates are named | P1 | Two live companies in different currencies (for example a US and a UK QuickBooks sandbox) synced; a USD group of both with every account mapped and confirmed; no rates entered. | The command exits with '409 missing_rates:' and the message names the GBP closing rate at 2026-10-31, the GBP average for the year to date and a GBP average for each month. |
| CONS-12 | Translation at the rates entered | P1 | CONS-11 group; every rate it named entered with sync_coa_map set_fx_rate; consolidated. | The contribution's amount equals local_amount times rate, to the cent. |
| CONS-13 | An elimination entry | P1 | CONS-12 done. | On lines 1400 and 2400 the Eliminations column reduces each line by 5,000.00, and Total equals the member columns plus Eliminations. |
| CONS-14 | Preview with unconfirmed suggestions | P2 | A group with suggestions not yet confirmed. | The output shows include_suggested true and trial_balance.balanced true. |
| CONS-15 | Who confirmed a rule | P3 | CONS-05 done. | Each confirmed rule's confirmed_by is the Windows user name running the app. |

### MCP

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| MCP-01 | Add the server to an AI client | P1 | Source install; app running; Claude Desktop installed. | Claude Desktop lists the yoraito-sync server with 11 tools. |
| MCP-02 | Read-only and changing tools are marked | P1 | MCP Inspector started on the command mcp config printed. | sync_status, sync_reports, sync_report, sync_query, sync_diff and sync_lineage have readOnlyHint true; sync_connect, sync_pull, sync_schedule, sync_export and sync_coa_map have readOnlyHint false. |
| MCP-03 | sync_status | P1 | A connected company, and the demo loaded. | The result lists the connected company's tenant_id with its last_sync under companies, and demo under stored_companies. |
| MCP-04 | sync_report | P1 | Demo loaded. | The result has total_rows 12 and truncated false. |
| MCP-05 | sync_query returns exact amounts | P1 | Demo loaded (variant 1). | The rows are [35, 48150.2500] and [7, 24000.0000], amounts as text. |
| MCP-06 | sync_diff between two syncs | P1 | yoraito-sync demo load, then demo load --variant 2. | The changes list holds exactly two accounts: 35 from 48150.25 to 47900.25 and 7 from 24000 to 24250. |
| MCP-07 | sync_lineage of an income account | P1 | Demo loaded. | ledger.difference_from_trial_balance is 0.0000. |
| MCP-08 | sync_pull and wait | P1 | A connected company. | The result has status finished and result.ok true. |
| MCP-09 | sync_connect returns a login link | P1 | QuickBooks set up as in QBO-01. | The result holds an authorize_url and the next_step 'Open this link in a browser on this computer, sign in and choose the company.' |
| MCP-10 | sync_connect for a system that is not set up | P2 | No Sage app saved. | The tool error says 'Sage Accounting is not set up yet' and names yoraito-sync sage set-app. |
| MCP-11 | sync_connect for TallyPrime without a company | P2 | TallyPrime running with one company open. | The tool error starts 'TallyPrime needs company' and names the open company. |
| MCP-12 | sync_export writes a CSV | P2 | Demo loaded. | %USERPROFILE%\.yoraito\sync\exports\pnl-test.csv exists with a header row and 12 data rows. |
| MCP-13 | sync_export never overwrites | P2 | MCP-12 done. | The tool error says 'pnl-test.csv already exists in the exports folder; choose another file_name'. |
| MCP-14 | The AI asks before changing actions | P2 | Claude Desktop with the server; demo loaded; no groups. | Claude states what it will create or change and waits for a yes before each changing sync_coa_map call. |
| MCP-15 | Figures come from tool results | P2 | Claude Desktop with the server; demo loaded. | Every figure in the answer appears in a tool result of the same conversation. |
| MCP-16 | The audit log records calls | P1 | Several MCP calls made. | The first line reads 'audit log intact' and the calls are listed with their tool names. |
| MCP-17 | App not running | P2 | MCP client connected; app quit from the tray. | The tool error contains 'Start it with: yoraito-sync serve'. |

### Command line

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| CLI-01 | Help lists every command | P1 | Source install. | The help lists 19 commands: serve, key, demo, excel, qbo, sync, xero, zoho, tally, netsuite, sage, google, sheets, microsoft, excel-online, groups, open, gui, mcp. |
| CLI-02 | The daemon is not running | P1 | Source install; no daemon running. | It prints 'yoraito-sync is not running. Start it with: yoraito-sync serve' and exits with code 1. |
| CLI-03 | Serve and read the status | P1 | Source install. | The status prints JSON with interval_minutes and a companies list. |
| CLI-04 | Show and rotate the key | P1 | Source install. | key show after the rotation prints the value key rotate printed, which differs from the first key show. |
| CLI-05 | Load the demo | P1 | Source install; no demo data yet. | It prints JSON with rows 8 and created true. |
| CLI-06 | List the templates | P1 | Source install. | It prints 22 lines, one per template id. |
| CLI-07 | Build a workbook from the command line | P1 | Source install; PC with Excel; daemon running; demo loaded. | It prints one '&lt;sheet&gt;: &lt;n&gt; rows' line per sheet and ends with 'Saved' and the file's path. |
| CLI-08 | Missing --out | P2 | Source install. | It exits with '--out is required, for example --out Yoraito-Reports.xlsx'. |
| CLI-09 | Unknown template | P2 | Source install. | It exits with a message starting 'unknown template(s): nope; choose from'. |
| CLI-10 | Sync now and sync log | P1 | Source install; a connected company. | sync now prints started true with mode full, and the newest log entry has mode full and reason 'requested'. |
| CLI-11 | Open the daemon's pages | P1 | Source install; daemon running. | The browser shows the page titled 'yoraito-sync' with 'Companies with data:'. |
| CLI-12 | MCP config | P2 | Source install. | It prints an mcpServers entry named yoraito-sync whose args are -m, yoraito_sync.cli and mcp. |
| CLI-13 | NetSuite redirect must be https | P2 | Source install. | It exits with 'The redirect URI must be https:// (NetSuite refuses http://).' followed by the hosting hint. |
| CLI-14 | Groups list | P2 | Source install; CONS-01 done. | The JSON lists group-demo. |

### Errors and messages

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| ERR-01 | Port already in use | P1 | Another program listens on 127.0.0.1:8765, for example python -m http.server 8765 --bind 127.0.0.1; Yoraito Sync not running. | The header shows 'Could not start on port 8765' in red and a dialog says 'yoraito-sync could not start on port 8765. Another program may be using it; set another port in settings.json and start again.' |
| ERR-02 | QuickBooks login not set up | P1 | Source install with empty settings (no hosted exchange, no Intuit app). | A dialog starts 'Could not start the QuickBooks Online login: the hosted QuickBooks login is not set up.' and names the QuickBooks tab of Settings. |
| ERR-03 | Reusing a finished login link | P1 | QBO-01 completed in this browser tab. | The page reads 'Login link expired' with 'Start the connection again from yoraito-sync.' |
| ERR-04 | Cancelling a login | P1 | Xero set up (XERO-01 preconditions). | The page reads 'Xero login cancelled' with 'Nothing was connected.' and sync status lists no new organisation. |
| ERR-05 | A failed sync is visible in the window | P1 | A connected company. | The Sync box shows 'Last sync &lt;time&gt;: failed.' followed by the error. |
| ERR-06 | A revoked login | P1 | A QuickBooks company connected; the app disconnected from QuickBooks' list of connected apps. | The newest entry has ok false and an error, and the company stays in the Company list. |
| ERR-07 | Reconnecting the same company | P1 | ERR-06 done. | The Company list shows one entry for the company, and its newest log entry has ok true. |
| ERR-08 | TallyPrime company not open | P2 | TallyPrime running with a different company open. | It exits with '409 tally_company_not_open:' and names the companies that are open. |
| ERR-09 | TallyPrime not running | P2 | TallyPrime closed. | It exits with '502 tally_unavailable:' followed by the reason. |
| ERR-10 | Xero not set up | P2 | xero_client_id empty. | It exits with an error that names xero_client_not_configured. |
| ERR-11 | Sync while a sync runs | P2 | A connected company with a full sync running. | A dialog says 'Could not start the sync: a sync for that company is already running.' |
| ERR-12 | Google not set up | P2 | google_client_id empty; demo loaded. | A dialog says 'Could not push to Google Sheets: Google is not set up. Fill in google_client_id and google_client_secret in settings.json.' |
| ERR-13 | Google set up but not connected | P2 | google_client_id and secret set; Connect Google never done; demo loaded. | A dialog says 'Could not push to Google Sheets: Google is not connected'. |
| ERR-14 | The window loses the daemon | P2 | Source install; yoraito-sync serve started first, then yoraito-sync gui. | The window's header shows 'Not reachable' in red. |
| ERR-15 | Session link expired | P2 | Source install; daemon running; $k = yoraito-sync key show. | The page reads 'Link expired' and says to choose Open dashboard in the menu of the Yoraito Sync tray icon. |

## 5. Live verification checklists

Each check comes from what yoraito-core's connector docstrings say is unverified, assumed or undocumented, and from the limits in connect.md. The core pull requests' "To check with a real ... account" lists were not available when this plan was written from the code; compare them with these checklists and add anything missing.

How to compare:
- Read a company's trial balance date (`as_of`): after tray > Open dashboard, open `http://127.0.0.1:8765/api/v1/tenants/<tenant id>/trial-balance` in the same browser.
- Export the accounting system's report to Excel, put it beside the template sheet, and match rows by account code or name with XLOOKUP.
- "To the cent" means the two amounts are equal when both are shown with two decimals.
- sync_query runs from MCP Inspector or an AI client (section 3).
- A system passes when every P1 check in its table passes. A failed P2 check needs an issue and a release-owner decision.

### 5.1 QuickBooks Online

Unverified in core: the hosted exchange end to end and its token refreshes (auth.py); whether `Active IN (true, false)` works for Term, PaymentMethod, TaxCode and TaxRate (masterdata.py); behaviour under Intuit's limit of 500 calls a minute (client.py). The spike proved both login flows against a fake Intuit only.

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| QBO-L01 | Trial balance ties | P1 | Company synced; its trial balance as_of read from http://127.0.0.1:8765/api/v1/tenants/&lt;id&gt;/trial-balance after tray &gt; Open dashboard. | Every account's debit and credit equal QuickBooks' Trial Balance to the cent, and both list the same accounts. |
| QBO-L02 | P&L by month ties | P1 | Company synced. | Every line in every month equals QuickBooks' report to the cent. |
| QBO-L03 | Balance sheet ties | P1 | Company synced. | Every line at every month end equals QuickBooks' report to the cent. |
| QBO-L04 | General ledger month ties | P1 | Company synced. | Each account's debits and credits for the month equal QuickBooks' General Ledger to the cent. |
| QBO-L05 | Aging ties | P1 | Company synced. | Every customer's and vendor's amount in every bucket equals QuickBooks' reports to the cent. |
| QBO-L06 | Cash flow ties | P2 | Company synced. | Every line in every month equals QuickBooks' report to the cent. |
| QBO-L07 | Budget ties | P2 | A budget for this fiscal year in the sandbox; synced. | Each month's budgeted revenue and expenses equal QuickBooks' Budget Overview totals. |
| QBO-L08 | An edited earlier transaction is picked up | P1 | Company synced in the last 30 days. | The income account's credit on the Trial Balance sheet rose by 100.00 and the newest log entry lists last month in months. |
| QBO-L09 | A deleted transaction is removed | P1 | Company synced. | The trial balance equals QuickBooks' Trial Balance again, without the deleted bill. |
| QBO-L10 | The login survives the access token's hour and a restart | P1 | Company connected more than 61 minutes ago. | The sync ends 'done' without a browser login. |
| QBO-L11 | Inactive customers are kept | P2 | A customer made inactive in QuickBooks; synced. | sync_query returns one row for the customer, with active false. |
| QBO-L12 | Terms list | P3 | A term made inactive in QuickBooks; synced. | master_data holds exactly QuickBooks' active terms. |
| QBO-L13 | Multicurrency company ties in home currency | P1 | A sandbox company with multicurrency on and foreign-currency invoices; synced. | Every account equals QuickBooks' Trial Balance in home currency to the cent. |
| QBO-L14 | A fiscal year that starts in April | P2 | A sandbox company with first fiscal month April; connected for the first time. | sync status shows history_start 2025-04-01 and the first quarter on P&L by Quarter covers April to June. |
| QBO-L15 | No throttling during a full sync | P2 | Source install run through the proxy (section 7). | No QuickBooks response has status 429. |
| QBO-L16 | Hosted login and token refresh | P1 | QBO-02 done more than 61 minutes ago. | The sync ends 'done' without a browser login. |
| QBO-L17 | Classes and locations | P2 | A sandbox company tracking classes and locations; synced. | The number of ledger lines with a class_name equals the number of lines that carry a class in QuickBooks' General Ledger for the same period. |

### 5.2 Xero

Unverified in core: the Journals endpoint and its Advanced tier; P&L months built from 12-month requests that end in a 31-day month; aging computed from open invoices instead of Xero's own report; refresh-token rotation; the `authEventId` filter on reconnect (connector.py, client.py, auth.py).

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| XERO-L01 | Trial balance ties | P1 | Organisation synced; as_of read as in QBO-L01. | Every account's debit and credit equal Xero's Trial Balance to the cent. |
| XERO-L02 | P&L by month ties, short months included | P1 | Organisation synced. | Every line for February, April and the last complete month equals Xero's single-month report to the cent. |
| XERO-L03 | Balance sheet ties | P1 | Organisation synced. | Every line equals Xero's report to the cent. |
| XERO-L04 | Aging ties in base currency | P1 | A multicurrency organisation with open foreign-currency invoices and bills; synced. | Every contact's amount in every bucket equals Xero's reports in base currency to the cent. |
| XERO-L05 | Below the Advanced tier the ledger is skipped and said so | P1 | App below the Advanced tier; organisation synced. | The full sync's notes contain 'Xero did not allow the Journals endpoint (Advanced tier and above); the general ledger was not pulled' and ok is true. |
| XERO-L06 | General ledger ties (Advanced tier) | P1 | App with Journals access; organisation synced. | Each account's debits and credits for the month equal Xero's report to the cent. |
| XERO-L07 | Token rotation over time and a restart | P1 | Organisation connected more than 31 minutes ago. | The sync ends ok without a browser login. |
| XERO-L08 | Reconnecting adds only the organisations ticked | P2 | Organisation A connected and synced; organisation B not connected. | sync status gains B, and A has no new full sync started at the time of the reconnect. |
| XERO-L09 | Tracking categories | P2 | App with Journals access; transactions with two tracking categories; synced. | The number of ledger lines with a class_name or location_name equals the number of tracked lines in Xero's Account Transactions report for the same period. |
| XERO-L10 | Budget ties | P2 | An overall budget for this year in Xero; synced. | Each month's budgeted revenue and expenses equal Xero's Budget Summary totals. |
| XERO-L11 | Receivables in the ratios come from aging | P2 | Organisation synced. | Receivables on the Current Quick Ratio sheet equal the AR Aging sheet's total. |
| XERO-L12 | Archived accounts are kept | P3 | An account archived in Xero; synced. | sync_query returns one row for the account, with active false. |

### 5.3 Zoho Books

Unverified in core: logins and API calls in other data centres; the trial balance, P&L and balance sheet computed from the ledger, because Zoho's API has no report endpoints; earlier years' profit shown as retained earnings; aging from open invoices and bills; the 1,000-calls-a-day budget (auth.py, reports.py, connector.py, client.py).

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| ZOHO-L01 | Login in another data centre | P1 | A Zoho Books organisation in the EU or India data centre. | sync status lists the organisation and its first log entry has ok true. |
| ZOHO-L02 | Trial balance ties | P1 | Organisation synced; as_of read as in QBO-L01. | Every account's debit and credit equal Zoho's Trial Balance to the cent. |
| ZOHO-L03 | P&L by month ties | P1 | Organisation synced. | Every line in every month equals Zoho's report to the cent. |
| ZOHO-L04 | Balance sheet ties, equity included | P1 | An organisation with at least one closed earlier year; synced. | Every line, total equity included, equals Zoho's report to the cent. |
| ZOHO-L05 | Aging ties | P1 | Open invoices and bills in several statuses (sent, overdue, partially paid); synced. | Every customer's and vendor's amount in every bucket equals Zoho's reports to the cent. |
| ZOHO-L06 | Foreign-currency invoice in base currency | P1 | An invoice in a foreign currency; synced. | The receivable line's amount equals Zoho's base-currency total to the cent. |
| ZOHO-L07 | Change two months back is picked up | P1 | Organisation synced. | The income account on the Trial Balance sheet rose by 100.00. |
| ZOHO-L08 | Change five months back waits for a full sync | P2 | Organisation synced. | The income account is unchanged after the incremental sync and 100.00 higher after sync now --full. |
| ZOHO-L09 | A fiscal year that starts in April | P2 | An organisation with fiscal year April to March; connected for the first time. | sync status shows history_start 2025-04-01. |
| ZOHO-L10 | Reconnecting revokes the unused login | P3 | Organisation connected. | The user's connected apps list on accounts.zoho.&lt;data centre&gt; shows the app once. |

### 5.4 TallyPrime

Unverified in core: the HTTP server's menu path (Tally's own pages disagree); the date format for SVFROMDATE and SVTODATE; the answer when a company is not open; the classification of Suspense A/c, Branch / Divisions, renamed predefined groups (RESERVEDNAME) and user-created primary groups; how item invoices list the sales ledger; closing stock, which is not pulled; aging matched first in, first out from ledger balances (client.py, masters.py, vouchers.py, reports.py).

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| TALLY-L01 | HTTP server setting where connect.md says | P1 | The TallyPrime release used for testing; its version recorded. | The setting is where connect.md says for this release, and TALLY-01 works afterwards. |
| TALLY-L02 | Day Book month boundaries | P1 | Company synced; vouchers on the first and last day of last month. | The number of distinct vouchers in general_ledger for last month equals the number of accounting vouchers in Tally's Day Book for that month. |
| TALLY-L03 | Trial balance ties | P1 | A company with integrated inventory; synced. | Every ledger equals Tally to the paisa except Stock-in-Hand ledgers, which the sync log notes list. |
| TALLY-L04 | Debit and credit sides | P1 | A bank ledger with an opening debit balance; synced. | The bank ledger's balance is in the Debit column. |
| TALLY-L05 | Income and expense ledgers by month | P1 | Company synced. | Each sampled ledger's monthly totals equal Tally's monthly summary to the paisa. |
| TALLY-L06 | Difference in opening balances | P2 | A company where Tally shows 'Difference in opening balances'; synced. | The Trial Balance sheet has a row holding the same amount as Tally's 'Difference in opening balances'. |
| TALLY-L07 | Renamed predefined group | P2 | In a copy of the test company, Sundry Debtors renamed to Trade Receivables; full sync. | A debtor ledger under the renamed group is classified Asset and appears on AR Aging. |
| TALLY-L08 | Suspense and branch ledgers | P2 | Suspense A/c and a Branch / Divisions ledger with balances; synced. | Suspense A/c and the Branch / Divisions ledger sit on the same side of the Balance Sheet sheet as in Tally's Balance Sheet. |
| TALLY-L09 | User-created primary group | P2 | A primary group created by the user with the nature Assets, holding one ledger; synced. | The ledger under that group is classified Asset. |
| TALLY-L10 | Item invoices balance | P1 | Sales and purchase item invoices with inventory in last month; synced. | The notes report no unbalanced vouchers and the sales ledger's line equals the invoice's sales amount. |
| TALLY-L11 | Vouchers that do not post are left out | P1 | Last month holds a cancelled voucher, an optional voucher, a sales order and a memorandum voucher; synced. | None of the four vouchers is in general_ledger. |
| TALLY-L12 | Names outside ASCII | P2 | Ledgers named in Hindi and with an ampersand; synced. | The Hindi name and the name with an ampersand show exactly as in Tally. |
| TALLY-L13 | Aging totals match ledger balances | P1 | Sundry Debtors with several open bills; synced. | Every customer's aging total equals the ledger's closing balance. |
| TALLY-L14 | Working in TallyPrime during a sync | P2 | A full sync running on TALLY-05's remote company. | The voucher entered during the sync saves, and the sync's log entry has ok true. |
| TALLY-L15 | Base currency | P2 | A company with base currency INR (rupee symbol); synced. | The currency is INR and no note says INR was assumed. |
| TALLY-L16 | Renaming the company keeps its tenant | P2 | Company connected and synced. | tally companies shows the new name with the same tally-&lt;guid&gt;, and the Company list gains no second entry. |

### 5.5 NetSuite

Unverified in core: the relay page (the hosted copy forwards to the wrong port and path until netsuite-relay#1 merges); sandbox domains; the SuiteQL ids of most account types; Multi-Book filtering; the time zone of `lastmodifieddate`; whether a 429 carries Retry-After; how amounts are typed in results; refresh-token lifetimes (auth.py, client.py, reports.py, connector.py).

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| NS-L01 | Login through the hosted relay | P1 | netsuite-relay#1 deployed; the hosted page's address set as the integration record's redirect and as netsuite_redirect_uri. | The browser ends on 'NetSuite connected'. |
| NS-L02 | Sandbox account id | P1 | A sandbox account whose id looks like 1234567_SB1. | The login page opens on the account's own domain and the browser ends on 'NetSuite connected'. |
| NS-L03 | One company per subsidiary | P1 | OneWorld account with two or more active subsidiaries and an elimination subsidiary; connected. | Each active non-elimination subsidiary appears once with its NetSuite name, and the elimination subsidiary does not appear. |
| NS-L04 | Trial balance ties per subsidiary | P1 | Subsidiaries synced. | Every account equals NetSuite's report in the subsidiary's base currency to the cent, apart from lines the sync notes list as dated outside their posting period. |
| NS-L05 | P&L and balance sheet tie per subsidiary | P1 | Subsidiaries synced. | Every line equals NetSuite's report to the cent, apart from lines the sync notes list as dated outside their posting period. |
| NS-L06 | Account types classify correctly | P1 | Accounts of each type in use: Bank, Fixed Asset, Other Asset, Credit Card, Other Current Liability, Long Term Liability, Equity, Income, Other Income, Expense, Other Expense, Statistical, Non Posting. | Each account's classification matches its NetSuite type, and no Statistical or Non Posting account is on the trial balance. |
| NS-L07 | Secondary book does not double lines | P2 | Multi-Book Accounting with a secondary book; synced. | Last month's ledger line count equals the line count of the primary book's General Ledger in NetSuite. |
| NS-L08 | A deleted transaction is removed | P1 | Subsidiary synced. | The trial balance equals NetSuite's again, without the transaction. |
| NS-L09 | A change near midnight is picked up | P2 | Subsidiary synced. | The newest log entry lists the transaction's month in months. |
| NS-L10 | Syncs keep the login alive past 48 hours | P2 | Public client with default token settings; schedule on. | Every scheduled sync over 72 hours of running has ok true. |
| NS-L11 | An idle login expires and says so | P2 | Public client; app stopped for 49 hours after a sync. | The newest entry has ok false and its error tells the user to connect again. |
| NS-L12 | Confidential integration record | P2 | A second integration record without Public Client; set-app done with its secret. | The browser ends on 'NetSuite connected' and the first sync has ok true. |
| NS-L13 | An account without OneWorld | P3 | A NetSuite account without OneWorld. | sync status lists one company, netsuite-&lt;account&gt;. |

### 5.6 Sage Accounting

Unverified in core: whether Sage accepts an `http://localhost` callback (connect.md says it has not been tried with a live app); the ledger account type list, which comes from a third party; the currency of ledger entries; the shape of `/trial_balance`, taken from a community copy of Sage's OpenAPI file; whether deleting a transaction moves its `updated_at`; aging, which leaves out unallocated credit notes, payments on account and opening-balance invoices (auth.py, reports.py, connector.py).

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| SAGE-L01 | The localhost callback is accepted | P1 | Sage Developer Self Service app. | Developer Self Service saves the address and the browser ends on 'Sage Accounting connected'. |
| SAGE-L02 | UK trial balance ties | P1 | UK business synced. | The notes list no account where Sage's trial balance and the ledger differ, and every account equals Sage's report to the penny. |
| SAGE-L03 | US trial balance ties | P1 | US business synced. | Every account equals Sage's report to the cent. |
| SAGE-L04 | Ledger account types classify correctly | P1 | A business using every ledger account type in its chart. | Each account's classification matches its group in Sage's chart of accounts. |
| SAGE-L05 | P&L and balance sheet tie | P1 | Business synced. | Every line equals Sage's reports to the penny. |
| SAGE-L06 | A deleted transaction is removed | P1 | Business synced. | The trial balance equals Sage's again, without the transaction. |
| SAGE-L07 | Foreign-currency invoice in base currency | P2 | A multi-currency business with a euro invoice; synced. | The invoice's ledger lines equal Sage's GBP amounts to the penny. |
| SAGE-L08 | Cash-basis business | P2 | A UK business on cash accounting; synced. | Every line equals Sage's cash-basis report to the penny. |
| SAGE-L09 | Aging ties without credit notes | P1 | Open invoices and bills, including part-paid ones; no unallocated credit notes, payments on account or opening-balance invoices; synced. | Every contact's total equals Sage's reports to the penny. |
| SAGE-L10 | An unallocated credit note | P2 | SAGE-L09 setup plus one unallocated credit note of 50.00 for a customer. | The yoraito-sync total is 50.00 higher than Sage's. |
| SAGE-L11 | Token rotation and a restart | P1 | Business connected more than 10 minutes ago. | The sync ends ok without a browser login. |
| SAGE-L12 | Role without products | P3 | A Sage user whose role cannot see products and services. | The sync has ok true and its notes say products and services were skipped. |

## 6. Security tests

docs/how-it-works.md lists what the daemon promises: it listens on 127.0.0.1 only; every request passes a Host check, an Origin check and the install key; read-only SQL runs in a sandbox; secrets live in the keychain; TallyPrime requests go only to this computer and the private network; every MCP call is logged in a hash chain. Each case below checks one of these against the running app.

Optional Strix scan (SEC-30). Strix is the team's pentest tool; self-hosted mode needs Docker and an LLM key in `STRIX_LLM` and `LLM_API_KEY`. A black-box scan of the running daemon does not work as is: containers cannot reach the host's 127.0.0.1, and the Host check refuses any other name. Run it white-box on clean checkouts of yoraito-sync and yoraito-core, on a test machine that holds no client data, for example `strix -n -t ./yoraito-sync -t ./yoraito-core --scan-mode standard --max-budget 20 --instruction-file scope.txt`. scope.txt says the target is our own code, asks the agents to start the daemon with the demo company inside the sandbox, and names what to look for: a way past the local guard, an escape from the read-only SQL sandbox, path traversal through tenant ids, SSRF through the TallyPrime host, open redirects through session links, and secrets written to files or logs. Log each validated finding as in section 9.

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| SEC-01 | The daemon listens on loopback only | P1 | App running. | The only listening line is 127.0.0.1:8765; there is no 0.0.0.0:8765 line. |
| SEC-02 | Another PC cannot reach it | P1 | App running; LAN-PC on the same network. | curl on LAN-PC fails to connect to port 8765 on this PC. |
| SEC-03 | Foreign Host header refused | P1 | App running. | The answer is 403 with error host_not_allowed. |
| SEC-04 | A DNS-rebinding style host refused | P2 | App running. | The answer is 403 with error host_not_allowed. |
| SEC-05 | Foreign Origin refused even with the key | P1 | Source install; $k = yoraito-sync key show. | The answer is 403 with error origin_not_allowed. |
| SEC-06 | A page on another site cannot read the daemon | P1 | App running; Chrome or Edge. | The fetch rejects with an error and no tenant list is printed. |
| SEC-07 | The install key is required | P1 | Source install; $k = yoraito-sync key show. | Without a key and with a wrong key the answer is 401 with error install_key_required; with the right key it is 200. |
| SEC-08 | Only health and login callbacks are open | P1 | App running; demo loaded. | Without a key, /, /drill/tb/demo/x/35, /sheets/pick?tenant=demo, /api/v1/connections and POST /api/v1/session-code each answer 401 with error install_key_required. |
| SEC-09 | Security headers | P2 | App running. | The answer carries X-Frame-Options DENY, X-Content-Type-Options nosniff, Cache-Control no-store and Referrer-Policy no-referrer. |
| SEC-10 | Read-only SQL refuses writes and extensions | P1 | Demo loaded; MCP Inspector connected. | The COPY, ATTACH, INSTALL and CREATE statements each return an error containing query_refused, and neither C:\Users\Public\tb.csv nor x.duckdb exists. |
| SEC-11 | Read-only SQL refuses file reads | P1 | Demo loaded and a second tenant with data, for example group-demo from CONS-06; MCP Inspector connected. | read_csv, read_parquet on the other tenant's file and glob each return an error containing query_refused. |
| SEC-12 | Read-only SQL takes one statement | P2 | Demo loaded; MCP Inspector connected. | Two statements in one call return an error containing query_refused. |
| SEC-13 | TallyPrime host rule refuses public and link-local addresses | P1 | Source install; tally_allowed_hosts empty. | 8.8.8.8, 169.254.169.254 and example.com are each refused with '400 tally_host_not_allowed:' and the sentence that the host is not on this computer or the local network. |
| SEC-14 | tally_allowed_hosts widens the rule | P2 | tally_allowed_hosts set to [203.0.113.7] in settings.json; app restarted. | Connecting to 203.0.113.7 fails with tally_unavailable, not tally_host_not_allowed. |
| SEC-15 | The host rule is checked before every sync | P2 | TALLY-05 done by PC name. | The newest entry has ok false and an error saying the host is not on this computer or the local network. |
| SEC-16 | The NetSuite relay forwards to this computer only | P1 | netsuite-relay#1 deployed. | The browser lands on http://127.0.0.1:8765/oauth/netsuite/callback with code, state and company unchanged, and the page reads 'Login link expired'. |
| SEC-17 | The NetSuite relay refuses a state it did not make | P1 | netsuite-relay#1 deployed. | For a state with port 80, a state starting v2 and no state, the page says 'This link did not come from yoraito-sync. Start the connection again from the app.' and stays on the relay. |
| SEC-18 | The hosted relay is the reviewed page | P2 | netsuite-relay#1 merged. | The hosted page's script is identical to the one in spike/relay/netsuite.html. |
| SEC-19 | Secrets stay out of files | P1 | Every available system, Google and Microsoft connected and synced; source install. | No file under %USERPROFILE%\.yoraito contains any of the values, except workbooks in sync\exports, which hold the install key by design. |
| SEC-20 | settings.json holds no token or app secret | P1 | SEC-19 setup. | settings.json holds no install key, refresh or access token, and no Intuit, Zoho, NetSuite or Sage client secret. |
| SEC-21 | Another Windows user gets nothing | P2 | App running for user A; user B signed in on the same PC (fast user switching). | The answer is 401 with error install_key_required. |
| SEC-22 | Formula text stays text in Google Sheets | P1 | A synced test company with an account named =1+1 and another named @SUM(1,2) (QuickBooks sandbox, or any system that accepts the names). | Both account names show as text in the Account column, and the formula bar shows the text, not a computed value. |
| SEC-23 | Formula text stays text in Excel for the web | P1 | SEC-22 company; Microsoft connected. | Both account names show as text and neither cell holds a formula. |
| SEC-24 | Formula text stays text in desktop templates | P2 | SEC-22 company. | Both account names show as text and neither cell holds a formula. |
| SEC-25 | The audit log shows an edited entry | P1 | At least 5 MCP calls logged; a copy of mcp_tool_calls.jsonl saved. | The first line reads 'audit log BROKEN at line 3: edited or deleted entries'. |
| SEC-26 | The audit log shows a deleted entry | P1 | The saved copy from SEC-25 restored. | The first line reads 'audit log BROKEN at line 2: edited or deleted entries'. |
| SEC-27 | A browser session link works once | P2 | Source install; daemon running; $k = yoraito-sync key show. | The private window shows 'Link expired'. |
| SEC-28 | Scopes asked for at each login | P2 | Each system set up. | Zoho and Sage ask for read-only access; Google asks only for files the app uses (drive.file); Microsoft asks for Files.ReadWrite, User.Read and offline access; Xero asks for no write access. |
| SEC-29 | The key is not on the builder's command line | P3 | Demo loaded. | No command line contains the install key. |
| SEC-30 | Optional: Strix scan | P3 | A test machine with Docker and an LLM key; a clean checkout of yoraito-sync and yoraito-core; never a machine with client data. | The report lists no validated finding of high or critical severity. |

## 7. Performance and limits

The limits the app works within, from connect.md and the core client docstrings:

| System | Limit | What the app does |
|---|---|---|
| QuickBooks Online | 500 calls a minute and 10 a second per company | One rate limiter for every QuickBooks call; syncs hourly |
| Xero | 1,000 calls a day per organisation on the free tier; 60 a minute; 5 at a time | Stays under 55 a minute; stops before the daily allowance runs out; syncs every 4 hours |
| Zoho Books | 1,000 calls a day on the Free plan; 100 a minute | About one call per account plus 15 per sync; stops on the daily-limit answer; syncs every 6 hours |
| NetSuite | No daily limit; one concurrency pool per account (5 on Standard and developer accounts), shared with the account's other integrations | At most 2 requests in flight per account; syncs every 2 hours |
| Sage Accounting | 1,296,000 calls a day and 150 at once per app and user | Syncs hourly |
| TallyPrime | One request at a time, while someone may be working in it | One request at a time and one month of vouchers per request; syncs every 2 hours |

Every Xero sync, incremental ones included, pulls the reports again for the whole history window (`pull_recent` in the Xero connector), so an incremental Xero sync costs nearly as many calls as a full one. PERF-03 measures it.

The large company:
- For sync times (PERF-01, PERF-02): the largest live company available, topped up to 50,000 or more ledger lines where the system allows bulk entry, for example vouchers imported into TallyPrime as XML, or transactions posted to the QuickBooks sandbox by a script using a separate write-scoped test app. yoraito-sync itself never writes.
- For Excel and queries (PERF-06 to PERF-09): a synthetic company with 60,000 ledger lines over 24 months, written into a separate `YORAITO_HOME` by a script modelled on demo.py (the demo's trial balance and reports, plus a generated ledger). The script is test tooling and does not ship.
- Record the PC's CPU, memory and disk type with each result.

To count calls, run the source install through PROXY and count requests by host, and by organisation where one login reaches several (Xero's `xero-tenant-id` header, Zoho's `organization_id` parameter).

Proposed targets (decision 11):

| Measure | Case | Target |
|---|---|---|
| First full sync of the 50,000-line company | PERF-01 | 30 minutes |
| Incremental sync of the same company | PERF-02 | 5 minutes |
| Xero calls in 24 hours at the default schedule, first full sync included | PERF-03 | 800 (80% of 1,000, leaving room for the organisation's other apps) |
| Zoho calls in 24 hours, counted the same way | PERF-04 | 800 |
| NetSuite requests in flight per account | PERF-05 | 2 (built into the client) |
| Building every template | PERF-06 | Under 600 seconds, the builder's hard limit in `excel.build_workbook` |
| Refresh All of that workbook | PERF-07 | 60 seconds |
| One query over the whole ledger | PERF-08 | Under 30 seconds, the query limit |
| Excel for the web push of every template | PERF-09 | 15 minutes |
| yoraito-sync.exe memory after a full sync | PERF-10 | 1 GB |

| ID | Title | Pri | Preconditions | Expected result |
|---|---|---|---|---|
| PERF-01 | First full sync of the large company | P2 | The large company (section 7) connected through the proxy. | The first full sync finishes within the target in section 7. |
| PERF-02 | Incremental sync of the large company | P2 | PERF-01 done. | The incremental sync finishes within the target in section 7. |
| PERF-03 | Xero calls per day | P1 | The largest available Xero organisation, with at least 12 months of activity, connected through the proxy; default schedule. | Requests to Xero for the organisation in 24 hours stay within the target in section 7. |
| PERF-04 | Zoho calls per day | P1 | A Free-plan organisation with Zoho's default chart of accounts and at least 12 months of activity, connected through the proxy; default schedule. | Requests to Zoho for the organisation in 24 hours stay within the target in section 7. |
| PERF-05 | NetSuite concurrency | P1 | A OneWorld account with 3 subsidiaries connected through the proxy. | At no moment are more than 2 requests in flight, and no response is 429 CONCURRENCY_LIMIT_EXCEEDED. |
| PERF-06 | Building every template for the large company | P1 | The synthetic 60,000-line company loaded (section 7). | The build finishes in under 600 seconds, the builder's hard limit. |
| PERF-07 | Refresh All on the largest workbook | P1 | PERF-06 workbook. | Refresh All finishes within the target in section 7. |
| PERF-08 | Query over the whole ledger | P2 | Synthetic company loaded. | A GROUP BY over the whole general_ledger returns within the 30-second query limit. |
| PERF-09 | Excel for the web push of the large company | P2 | Synthetic company loaded; Microsoft connected. | The push ends with a link and no 'Microsoft Graph asked to wait' error, within the target in section 7. |
| PERF-10 | Memory and disk | P3 | PERF-01 done. | Memory stays within the target in section 7; the storage size is recorded in the results. |

## 8. Entry and exit criteria

### Entry: before manual testing starts on a build

- The Tests and Windows build workflows passed on the build's commit.
- The installer (artifact or release) and its commit are recorded.
- For a system's live tests, its account exists with the data in section 3.
- The test PCs in section 3 are ready, with their VM checkpoints.

### Exit: before the release

- Every P1 case in sections 4 to 7 passes on the release candidate (the installer that will ship, or a build of the same commit), apart from the cases of a system that ships as beta (its connect cases in section 4 and its checklist in section 5). A case that no longer applies after a decision, such as XERO-03 or XERO-04 depending on the Xero tier, is marked Not run with the reason.
- No Blocker defect is open.
- A system ships as fully supported only if every P1 check in its section 5 checklist passes; otherwise it is marked beta in the release notes and in docs/connect.md (RELEASE-PLAN section 1).
- Every open Major defect has a release-owner decision in its issue: fix before release, or ship with a line under known issues in the release notes.
- Every failed P2 case has an issue.
- Both automated suites pass on the release commit.
- Each UAT accountant finished UAT-1 to UAT-4 (section 2.8).
- The release checklist below passed on the downloaded installer.

### Severity

| Level | Meaning | Effect on the release |
|---|---|---|
| Blocker | A figure differs from the accounting system without a documented reason; data or sync history is lost; a ledger or secret can be read by another site, Windows user, PC or file; the installer or the app does not install or start; a P1 case fails with no workaround | The release waits for the fix |
| Major | A feature fails or misleads and the manual offers a workaround; a non-P1 feature fails outright; a message sends the user to the wrong action | Fixed, or shipped with a release-owner decision and a known-issues line |
| Minor | Wording, layout, or a message that is clear but could be clearer | Can ship; logged for a later release |

### Release checklist

For step 3 of RELEASE-PLAN section 7, on the release candidate: INS-01 to INS-03, INS-09, INS-11 to INS-16, INS-20, WIN-01, WIN-03, WIN-04, DEMO-01, DEMO-04 to DEMO-07, XL-02, XL-13, QBO-02, QBO-03, SEC-01, SEC-03 and SEC-07.

For step 6, on the downloaded file and a clean VM: INS-01 (with a signed build, SmartScreen names the publisher instead of 'Unknown publisher'), INS-02, INS-03, DEMO-01, DEMO-04 and QBO-02.

## 9. Defect handling

- Log defects as GitHub issues on YoraitoAI/yoraito-sync. When the cause is in yoraito-core (a connector, storage, the guard), open a second issue on YoraitoAI/yoraito-core and link the two.
- Labels, created once: `bug`; `severity: blocker`, `severity: major` or `severity: minor`; an area (`installer`, `window`, `excel`, `excel-web`, `sheets`, `consolidation`, `mcp`, `cli`, `schedule`, `security`, `performance`); a system (`quickbooks`, `xero`, `zoho`, `tally`, `netsuite`, `sage`); and `found-in: test-plan` or `found-in: uat`.
- Title: the case ID and what went wrong, for example "XL-12: Generate workbook fails for a Zoho company".
- Body:
  - the case ID, and the steps as run if they differed from the CSV;
  - the build: installer version and commit;
  - the Windows version, and Excel's version and build where Excel is involved;
  - the system and tenant id (never a login);
  - the expected result, copied from the CSV, and what happened instead;
  - the window's message, or the sync log entry from `yoraito-sync sync log --tenant <id>` (the log holds no secrets);
  - for a figure that differs: both amounts, and the report's name, date and basis in the accounting system;
  - screenshots, with client names blurred.
- Never attach the install key, tokens, client secrets, proxy captures, or a settings.json that still holds `google_client_secret` and `google_api_key`.
- Security defects get the `security` label. The repositories are private today; if they become public, send security defects to the release owner instead of opening an issue.
- When a fix merges, the tester reruns the case on a build that contains it and closes the issue. A fix in shared code (yoraito-core, the daemon, the workbook builder) also means rerunning the P1 cases of the areas it touches. Record the issue number in the CSV's Defect column.

## 10. Schedule and roles

Week 1 starts when a build passes the entry criteria. A system whose account arrives late moves to the next week; one not tested by the end of week 3 ships as beta.

| Week | Work |
|---|---|
| 1 (no accounts needed) | Both automated suites on main. INS on VM-W11 and VM-W10; WIN; DEMO; XL with the demo; CLI; MCP with the demo; CONS-01 to CONS-10 with a demo group; the ERR cases that need no account; SEC-01 to SEC-14, SEC-21, SEC-25 to SEC-27 and SEC-29. Ask every account provider for access on day 1. |
| 2 | QuickBooks sandbox: QBO, QBO-L, SCH-01 and SCH-05 to SCH-07, ERR-02 to ERR-07. Xero: XERO, XERO-L, PERF-03. Zoho: ZOHO, ZOHO-L, PERF-04. Google Sheets and Picker (GS); Excel for the web (XLW); SEC-22 to SEC-24 on the QuickBooks sandbox. Start SCH-02 running in the background. |
| 3 | TallyPrime: TALLY, TALLY-L, SEC-15. NetSuite with the corrected relay: NS, NS-L, SEC-16 to SEC-18, PERF-05. Sage: SAGE, SAGE-L. CONS-11 to CONS-15 with two currencies. SEC-19, SEC-20 and SEC-28 once everything is connected. PERF-01, PERF-02 and PERF-06 to PERF-10 with the large company. The hosted QuickBooks login (QBO-02, QBO-L16) once the exchange is deployed. The optional Strix scan (SEC-30). |
| 4 | UAT with 2 or 3 accountants. Retests. The release checklist on the release candidate. Exit review with the release owner. |

| Role | Who | Does |
|---|---|---|
| Tester | To be named; for a system's live checks, preferably not the developer who wrote that connector | Runs the cases, keeps the CSV, logs defects, retests fixes |
| Developer | Vyom | Keeps CI green, fixes defects, sets up the source install and the proxy, answers questions about expected behaviour |
| Release owner | Vikash | Decides section 11, decides on Major defects and beta labels, signs off the exit criteria |
| QuickBooks sandbox and Intuit app | Neeraj | Provides the sandbox companies and the app keys, and loads the data in section 3 |
| Xero, Zoho Books, TallyPrime, NetSuite, Sage, Google Cloud, Microsoft tenant | To be named (decision 12) | Create the account, load the data in section 3, invite the tester |
| UAT accountants | 2 or 3 beta firms | Do UAT-1 to UAT-5 and report what stopped them |

## 11. Decisions needed

1. A command line on installed PCs. The installer ships only yoraito-sync.exe, whose entry point opens the window and ignores arguments, and nothing puts a `yoraito-sync` command on PATH. On an installer-only PC there is therefore no way to connect Xero, Zoho Books, TallyPrime, NetSuite or Sage, to run `qbo set-app`, to push to Excel for the web, to choose a sheet with Google Picker, or to start the MCP server (`mcp config` would print the exe, which opens the window instead). The setup guide and packaging/README.txt tell users to run these commands. Ship a command line in 0.1 (for example the exe passing its arguments to the CLI, or a second console exe), or document these features as needing a source install. Until this is decided, those cases run on SRC. **Decided in this PR:** the window covers these tasks (Connect..., Settings, Full sync, Sync log..., Choose spreadsheet..., Connect Microsoft and Push to Excel for the web, Install key..., Set up AI assistant...), and `yoraito-sync.exe mcp` runs the MCP server. Cases marked SRC for these tasks can run on the installed app; setting up a consolidation still needs SRC or an AI client.
2. Templates a system has no data for. "All templates" asks for all 22 for every company, but the cash flow reports exist only for QuickBooks, budgets only for QuickBooks and Xero, aging detail for every system but Xero, and the ledger templates for Xero only with the Journals endpoint. The daemon answers 404 for those, and the workbook builder refreshes every query while it builds, so a build for such a company may stop at the first one (XL-12 checks this). Decide what such a sheet shows, a "no data" line or nothing because "All templates" leaves it out, so XL-12 can also check the content. **Decided in this PR:** "All templates" leaves those templates out and names them with the reason; one template without data is refused before Excel starts (XL-12).
3. A per-system interval of 0. docs/how-it-works.md says setting an interval to 0 turns the schedule off. In the code only `sync_interval_minutes` does that; `xero_sync_interval_minutes` or any other per-system interval set to 0 makes those companies sync at every tick of the main schedule. Pick one behaviour; SCH-03 tests the main interval only. **Decided in this PR:** the code's behaviour stays, and docs/how-it-works.md now says so: only `sync_interval_minutes` = 0 turns the schedule off, and a per-system 0 means "at every check".
4. The "open" links in Google Sheets. The drill page sits behind the install key, so in a browser that has not used tray > Open dashboard or `yoraito-sync open`, a link answers `{"error":"install_key_required"}`. Document "Open dashboard first" (GS-05 assumes this), or make the page explain how to sign in.
5. Google values in settings.json. docs/how-it-works.md says settings.json holds no secrets, but the setup guide puts `google_client_secret` (a desktop client's secret, which Google treats as not confidential) and `google_api_key` (a browser key) there. Accept them as documented exceptions (SEC-20 assumes so), or move them to the keychain. **Decided in this PR:** documented exceptions, in docs/how-it-works.md, the setup guide and the manual.
6. Changes to the newest audit-log line. `mcp log` finds an edited or deleted line through the hash the next line carries, so an edit to the newest line, or its deletion, is never reported. Accept, or keep the last hash somewhere else as well.
7. Formula text in CSV exports. `sync_export` with format csv writes text as it is, so a name such as `=HYPERLINK(...)` becomes a live formula when the file is opened in Excel. The Excel for the web push already puts an apostrophe before such text. Do the same in CSV exports, or accept it. **Decided in this PR:** CSV exports put an apostrophe before such text too.
8. Uninstall and Credential Manager. Uninstalling keeps `%USERPROFILE%\.yoraito`, as documented, and also keeps the yoraito entries in Credential Manager, which no document mentions. Remove them on uninstall, or tell users how to (for example with `cmdkey /delete`). **Decided in this PR:** documented (manual, setup guide, how-it-works, the installed read-me); the uninstaller leaves them because other Yoraito tools share them.
9. Starting the app twice. A second start opens a second window and a second tray icon on the same daemon (WIN-14). Keep this, or bring the first window forward instead. **Decided in this PR:** a second start brings the first window forward.
10. A broken settings.json. A JSON syntax error in settings.json stops the app before the window opens (`Settings.load` raises), and the windowed exe shows only PyInstaller's traceback dialog. Decide what the user should see. **Decided in this PR:** a dialog (and the command line) says "settings.json is not valid JSON at line N (...); fix or delete it" and where the file is.
11. Performance targets: confirm or change the proposed targets in section 7.
12. Account owners for Xero, Zoho Books, TallyPrime, NetSuite, Sage, the Google Cloud project and the Microsoft tenant.

RELEASE-PLAN section 10 holds two more open decisions that change this plan: Xero's Journals tier (its decision 3, which decides between XERO-03 and XERO-04 and whether XERO-L06 and XERO-L09 apply) and who holds the Zoho and Sage client secrets (its decision 4, which changes the preconditions of ZOHO-01 and SAGE-01).

## 12. Found while writing this plan

Differences between the code and the docs, to log as issues once a tester confirms them:

- Fixed in this PR: the Google Sheets push wrote "Source: QuickBooks Online - snapshot ..." on row 2 for every company, whatever its system. Row 2 now names the company's system.
- The version lives in two places: pyproject.toml, which sets the installer's version, and src/yoraito_sync/__init__.py, which the window's footer shows. Step 1 of RELEASE-PLAN section 7 names only pyproject.toml; INS-10 catches a mismatch.
- Fixed: the MCP tool `sync_status` listed connected companies only, so an AI client with only the demo loaded found no company, although the skill tells it to start there. It now also lists stored companies that aren't connected (`stored_companies`) and consolidation groups (`groups`). The daemon's `/api/v1/sync/status` still lists connected companies only.
- Fixed in this PR: the workbook's About sheet called the Key column "the QuickBooks id", and the P&L by Month description said "in QuickBooks' layout", for every system. packaging/README.txt and the first paragraph of the setup guide described QuickBooks only; they now name every system.
- The demo ledger ends in October 2026. From 1 February 2027 its fiscal-year-to-date tables have no rows, so DEMO-07 fails for that reason alone, and DEMO-04 too if the builder stops on an empty table (decision 2).
- Fixed in this PR: a workbook build that ran past 600 seconds showed Python's "timed out after 600 seconds" text with the builder's command line. It now says Excel did not finish within 10 minutes, and that the hidden Excel may still be running and should be ended in Task Manager.
