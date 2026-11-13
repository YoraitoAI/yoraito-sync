# Release plan: Yoraito Sync 0.1 for Windows

This plan covers what's left between today's main and a first release that customers can download and install: code signing, app registrations with each accounting system, legal pages, distribution, the release process, and the order to do it in. Testing is in [TEST-PLAN.md](TEST-PLAN.md); the user manual is [USER-MANUAL.md](USER-MANUAL.md).

## 1. What ships in 0.1

- **The app:** a per-user Windows installer, `yoraito-sync-setup.exe`. It installs the window, the tray icon and the daemon, without admin rights.
- **Accounting systems:** QuickBooks Online, Xero, Zoho Books, TallyPrime, NetSuite and Sage Accounting. Any system that hasn't passed its live checklist ([TEST-PLAN.md](TEST-PLAN.md)) ships marked **beta** in the release notes and in docs/connect.md.
- **Outputs:** Excel templates (Power Query), Excel for the web (work or school Microsoft accounts), the Google Sheets push, consolidation, and the MCP server for AI clients.
- **Not in 0.1:** automatic updates, a mapping editor screen, sidebars inside Excel or Sheets, macOS.

## 2. Where things stand (11 Nov 2026)

| Item | State |
|---|---|
| CI (lint and the full test suite, Linux and Windows) | Runs on every PR and push. On main it now gets past the install step; the Linux tray-import failure is fixed in #23. |
| Windows build workflow (exe and installer, silent install and uninstall check) | Builds on every push to main. Uploading hit the account's Actions storage quota; #23 uploads only the installer, for 7 days. |
| Installer | Compiles with Inno Setup 6.7, has a fixed AppId (upgrades replace the old install), and silent install and uninstall were tested on Windows 11. |
| `YORAITO_CORE_TOKEN` secret | Set |
| NetSuite relay page | Hosted at https://yoraitoai.github.io/netsuite-relay/, but the page there forwards to the wrong port and path. netsuite-relay#1 replaces it with the reviewed page; sync#24 makes it the default. |
| Code signing | Not done (section 3) |
| Live tests against real accounting accounts | None yet ([TEST-PLAN.md](TEST-PLAN.md)) |
| Production app registrations | None yet (section 4) |
| Download location for customers | None yet (section 6) |

### Gaps found while writing the user manual, to close before release

| Gap | Effect | Fix |
|---|---|---|
| The installed app has no command line: the exe always opens the window, and nothing is added to PATH | An accountant can't connect Xero, Zoho Books, TallyPrime, NetSuite or Sage, set up app keys, run a full sync, pick a Google Sheet, push to Excel for the web, consolidate, or set up an AI client. All of these need `yoraito-sync` commands from a source install, which needs access to the private yoraito-core repository. | **Fixed in this PR.** The window covers the tasks: **Connect...** for all six systems, a **Settings** dialog for the app keys and settings, **Full sync** and **Sync log...**, **Choose spreadsheet...**, **Connect Microsoft** and **Push to Excel for the web**, **Install key...** and **Set up AI assistant...**; `yoraito-sync.exe mcp` runs the MCP server for AI clients. Still needing the command line or an AI client: setting up and running a consolidation (the window lists groups and builds their workbooks). There is no **Remove company**: the daemon has no route for it (see below). |
| Connecting QuickBooks Online fails on a fresh install with "not set up" | The hosted login's address and client id default to empty. | After the hosted exchange is deployed (section 4), put its URL and Yoraito's Intuit client id in the defaults. **Blocker.** |
| **All templates** stops at the first template a company has no data for | Xero, Zoho, Tally, NetSuite and Sage have no cash flow report, so All templates always fails for them; QuickBooks fails without a budget for the year. | **Fixed in this PR.** All templates (the window, `excel template`, the MCP export) builds the templates the company has data for and names the others with the reason; one template without data is refused before Excel starts. |
| The Google Sheets header row says "Source: QuickBooks Online" for every system | Wrong label on Xero, Zoho, Tally, NetSuite and Sage sheets | **Fixed in this PR.** Row 2 names the company's system, or Consolidation group. |
| The "open" links in Google Sheets work only after **Open dashboard** in the tray | Without a browser session they return `install_key_required` | Make the link start a session, or say so on the sheet. |
| The dashboard's "link expired" page tells users to run a command | The installed app has no command line | **Fixed in this PR.** The page points at Open dashboard in the tray menu. |
| Workbooks say "QuickBooks id" for every system | Wrong wording in Xero, Zoho, Tally, NetSuite and Sage workbooks | **Fixed in this PR.** The About sheet and the template descriptions say "the source system's id". |
| Consolidation groups aren't in the window's company list | A group's workbook needs the command line | **Fixed in this PR.** Groups are listed as "Consolidation group: ..."; workbooks and pushes work for them, and the Sync buttons are greyed out. |
| There's no way to disconnect a company | A company connected by mistake keeps syncing | **Fixed:** **Remove...** in the Company box. It stops the syncs, revokes the login unless another company shares it, and optionally deletes the stored books (`DELETE /api/v1/connections/{tenant}`). |
| The AI tool's CSV export writes text that starts with `=` as it is (found by the test plan) | Excel would run it as a formula | **Fixed in this PR.** Text that would start a formula gets a leading apostrophe; numbers are left alone. |
| Starting the app twice opens a second window and tray icon (found by the test plan) | Two windows and two tray icons share one service | **Fixed in this PR.** A second start brings the first window forward. |
| A broken settings.json stops the app with a Python traceback (found by the test plan) | The app does not start, and the user is not told why | **Fixed in this PR.** A dialog (or the command line) says "settings.json is not valid JSON at line N ...; fix or delete it" and where the file is. |
| Uninstalling leaves the saved logins in Windows Credential Manager, which no document mentions (found by the test plan) | Logins stay after the app is gone | **Documented in this PR** (the manual, the setup guide, how-it-works and the installed read-me): how to remove the entries. The uninstaller leaves them because other Yoraito tools share them. |

## 3. Code signing

Until the exe and installer are signed, Windows SmartScreen shows "Windows protected your PC", and users have to click **More info → Run anyway**. Some companies' IT policies block unsigned installers outright.

### Facts that decide the approach

- **The key must stay in hardware.** Since 1 June 2023, the CA/Browser Forum's code-signing requirements say the private key for OV and EV certificates must be generated and kept in a hardware crypto module: a USB token or a cloud HSM ([CA/B Forum code signing requirements](https://cabforum.org/working-groups/code-signing/requirements/)). A new certificate therefore can't be exported as a `.pfx` file. Storing a certificate and password as GitHub secrets (`CODESIGN_CERT`, `CODESIGN_PASSWORD`), as ADMIN_GUIDE.md suggests, won't work. Signing in CI has to go through the CA's cloud signing service or Azure.
- **EV no longer skips SmartScreen.** Microsoft's SmartScreen documentation says EV certificates no longer get positive reputation by default. Reputation builds up per publisher and per file as people download and run it ([Microsoft Learn: SmartScreen reputation](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation)). An OV certificate is enough. EV costs more and only helps where a customer's procurement asks for it.
- **The name on the certificate is the verified legal name** of the organisation. The installer's `AppPublisher` should match it.

### Options

| Option | Cost | Who can use it | Fit |
|---|---|---|---|
| **Azure Artifact Signing** (formerly Trusted Signing) | Basic plan about US$9.99 a month for 5,000 signatures ([Azure pricing](https://azure.microsoft.com/en-us/pricing/details/trusted-signing/)) | Public-trust certificates only for organisations in the US, Canada, the EU, the UK, Australia, New Zealand, Japan, South Korea, Singapore, Switzerland, Norway or Israel; individuals only in the US or Canada ([Microsoft Learn: quickstart](https://learn.microsoft.com/en-us/azure/artifact-signing/quickstart)). Identity validation takes 1 to 20 business days. | Cheapest, and signs from GitHub Actions with no certificate files. **Only possible if the Yoraito legal entity is registered in one of those countries**; an India-registered company isn't eligible. |
| **OV certificate from a CA with cloud signing** (for example DigiCert KeyLocker, SSL.com eSigner, Sectigo or GlobalSign cloud signing) | Get quotes; usually a yearly certificate plus a cloud-signing subscription | Any registered organisation | Works from GitHub Actions through the CA's signing tool. The fallback if Azure isn't available. |
| **OV or EV on a USB token** | Certificate price | Any registered organisation | Signing happens on one PC where the token is plugged in, so CI can't sign. Only worth it if releases are rare and built by hand. |

**Recommendation:**
- If the legal entity is in an eligible country, use Azure Artifact Signing.
- Otherwise, use an OV certificate with the CA's cloud signing.
- Either way, start identity validation now: it takes days to weeks.

### What changes in the repo once a route is chosen (one PR)

1. Sign `dist/yoraito-sync.exe` after PyInstaller and before Inno Setup packs it.
2. Sign the installer and uninstaller through Inno Setup's `SignTool` directive in `packaging/yoraito-sync.iss`, so the uninstaller inside the installer is signed too.
3. Timestamp every signature with the CA's RFC 3161 server, so signatures stay valid after the certificate expires.
4. In `windows-build.yml`, run signing only when the signing secrets exist, then check the result with `signtool verify /pa /v` on both files. Unsigned builds keep working for PRs.
5. Set `AppPublisher` to the certificate's organisation name.

## 4. App registrations and approvals per system

Each system needs an app registered by Yoraito (or by the customer firm, for the bring-your-own options). Each needs production settings, and some need a review. Start the slow ones first.

| System | What to do before release | Review or limit to plan for |
|---|---|---|
| **QuickBooks Online** | Production keys for Yoraito's Intuit app; deploy the hosted token exchange (`deploy/exchange/` in yoraito-core) on a domain with HTTPS, and set its URL and client id in the app's defaults. | Intuit asks for production app details (including privacy policy and EULA links) before issuing production keys. Neeraj has the developer account. |
| **Xero** | Register the PKCE app with the localhost redirect; put its client id in the app's defaults. | Uncertified apps are limited to 25 connected organisations ([Railz](https://docs.railz.ai/docs/xero), [Fivetran](https://fivetran.com/docs/connectors/applications/xero); check Xero's own terms). Certification is needed beyond that. The general ledger needs Xero's Journals endpoint (Advanced tier, about A$1,445 a month plus a security assessment); without it the Xero ledger is skipped and ledger-based templates are empty. Decide whether 0.1 ships Xero without the ledger. |
| **Zoho Books** | Register a server-based client with Multi DC turned on. Decide whether Yoraito ships its own client (a secret inside a desktop app), runs a hosted exchange like QuickBooks, or has each firm bring its own (as today). | Check Zoho's terms for distributing a client secret. |
| **Sage Accounting** | Register the app; confirm the localhost redirect is accepted (sync#22 marks it untested). Same decision as Zoho about who holds the client secret. | Check Sage's production requirements. |
| **NetSuite** | An integration record in each customer's account (or a SuiteApp with auto-installation, later); the hosted relay (netsuite-relay#1, sync#24). | None for 0.1; customers create the record. |
| **TallyPrime** | Nothing to register. | None |
| **Google Sheets** | Publish the OAuth consent screen with the app name, logo, homepage, privacy policy and a verified domain. | `drive.file` is a non-sensitive scope, so only basic app verification is needed, with no security assessment ([Google: Drive API scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)). |
| **Excel for the web** | Register the multi-tenant Entra app; set its publisher domain. | Users in other tenants can't consent to a multi-tenant app from an unverified publisher that asks for more than basic sign-in ([Microsoft Learn: publisher verification](https://learn.microsoft.com/en-au/entra/identity-platform/publisher-verification-overview)). Publisher verification is free but needs a Microsoft Cloud Partner Program account. |

## 5. Legal and licences

- **Privacy policy and terms of use** on yoraito.ai. Intuit, Google, Microsoft and Xero all ask for these links. The privacy policy should say what the app does: data stays on the user's computer; no telemetry; the QuickBooks token exchange handles tokens but no ledger data.
- **Licence of yoraito-sync itself:** `pyproject.toml` says MIT. Confirm that's intended for a downloadable product, and that "Yoraito" is the right copyright holder (the yoraito-mcp LICENSE has the same open question).
- **Third-party licences inside the exe:**
  - Most bundled packages are MIT, BSD or Apache.
  - **pystray** (the tray icon) is **LGPL-3.0**: bundling it inside a single-file exe comes with conditions about letting users replace the library.
  - **certifi** is **MPL-2.0**.

  **Done:** the build writes `THIRD-PARTY-NOTICES.txt` (every bundled package with its version, licence and licence text) and the installer puts it next to the exe. Still needed: a decision on pystray: keep it and meet the LGPL conditions (for example, ship the exe as a folder build instead of one file), or replace it.
- **Trimming the exe:** **Done:** the spec excludes `pytest`, `setuptools` and `pip`, which PyInstaller picked up from the build environment (about 80 and 145 modules).

## 6. Distribution and updates

- **Download location:** the repositories are private, so customers can't download from GitHub releases there. Choose one:
  - a public `YoraitoAI/yoraito-sync-releases` repository that receives the signed installer from the tag workflow;
  - a download page on yoraito.ai backed by object storage.
- **What each release provides:** the installer, its SHA-256 and release notes.
- **Upgrades:** the installer's fixed AppId means a new version installs over the old one, and user data in `%USERPROFILE%\.yoraito` is kept. The app has no update check yet, so users install new versions themselves. Add a check against the release feed in a later version.
- **Rollback:** previous installers stay on the download page, and Inno Setup lets an older version install over a newer one. Whether the older version reads data the newer one wrote isn't guaranteed; test it before each release, and say in the release notes when a rollback isn't safe.

## 7. Release process

1. Set the version in `pyproject.toml` (SemVer; 0.1.0 for the first release) and write the release notes: what's new, beta systems, known issues.
2. Merge to main. CI and the Windows build must pass.
3. Run the release checklist from [TEST-PLAN.md](TEST-PLAN.md) on the main build: installer on a clean Windows 10 and 11 VM, upgrade from the previous version, and the P1 cases.
4. Push the tag `v0.1.0`. The workflow builds, signs (once section 3 is done), checks the silent install, and creates the GitHub release with both files.
5. Copy the signed installer and its SHA-256 to the download location (section 6).
6. Smoke test the downloaded file on a clean VM: SmartScreen shows the publisher name, the install works, the demo company loads, and one real company connects.
7. Announce: send the download link and the user manual to the beta firms.

## 8. Support and operations

- **Where problems show up:** the sync log (`%USERPROFILE%\.yoraito\sync\sync_log.jsonl`) and the window's status. Add a "copy diagnostics" action later. For now, ask users for the sync log, which holds no secrets.
- **Hosted pieces to monitor:**
  - the QuickBooks token exchange: its `/health` endpoint, TLS expiry and its server;
  - the NetSuite relay on GitHub Pages: uptime, and that `index.html` matches the reviewed copy.
- **Issues:** GitHub issues on YoraitoAI/yoraito-sync, labelled by system.

## 9. Order and owners

| When | What | Owner |
|---|---|---|
| This week | Pick the signing route (needs the legal entity's country) and start identity validation; merge #23, #24 and netsuite-relay#1; decide pystray | Vikash; Vyom for the PRs |
| This week | Privacy policy and terms on yoraito.ai; the Google consent screen; the Entra app and publisher verification | Vikash |
| Week 2 | Intuit production keys and the hosted exchange deployed; Xero app (and the decision on Journals) | Neeraj, Vikash |
| Weeks 1-3 | Live tests per [TEST-PLAN.md](TEST-PLAN.md): QuickBooks, Xero and Zoho first, then Tally, NetSuite and Sage | Vyom; account owners |
| Weeks 1-2 | The window covers every connect flow and the other command-line-only tasks; All templates skips templates without data; the Sheets label fix | Vyom |
| Week 3 | Signing wired into the workflow; download location (THIRD-PARTY-NOTICES and the exe trim are done) | Vyom |
| Week 4 | Beta with 2 or 3 accountant firms (installer, demo, one real company each); fix what they find | Everyone |
| After beta | v0.1.0 tag and release; systems without a passed live checklist stay marked beta | Vikash decides |

## 10. Decisions needed

1. Which country is the Yoraito legal entity registered in? This decides Azure Artifact Signing versus a CA's cloud signing.
2. OV or EV? EV no longer helps with SmartScreen; choose it only if a customer requires it.
3. Xero for 0.1: ship without the ledger (Starter tier), or apply for the Advanced tier?
4. Zoho and Sage: Yoraito's own app (secret in the app, or a hosted exchange) or bring-your-own only?
5. pystray: meet the LGPL conditions, or replace it?
6. Where customers download the installer.
7. The licence and copyright holder for yoraito-sync and yoraito-mcp.
