# Yoraito Sync user manual

This manual is for accountants and finance teams who use the Yoraito Sync app on Windows. It describes version 0.1.0.dev0, the version printed in the bottom-left corner of the window.

The [setup guide](SETUP-GUIDE.md) covers the same app more briefly, plus the developer-console steps for Google and Microsoft. [Connecting accounting systems](connect.md) has the full one-time setup for each accounting system.

1. [What Yoraito Sync does](#1-what-yoraito-sync-does)
2. [Install, first start and uninstall](#2-install-first-start-and-uninstall)
3. [The window and the tray icon](#3-the-window-and-the-tray-icon)
4. [Try it with the demo company](#4-try-it-with-the-demo-company)
5. [Connect your accounting system](#5-connect-your-accounting-system)
6. [Syncing](#6-syncing)
7. [Excel](#7-excel)
8. [Google Sheets](#8-google-sheets)
9. [Consolidation (several companies)](#9-consolidation-several-companies)
10. [Using an AI assistant (MCP)](#10-using-an-ai-assistant-mcp)
11. [Your data and security](#11-your-data-and-security)
12. [Troubleshooting](#12-troubleshooting)
13. [Glossary](#13-glossary)

## 1. What Yoraito Sync does

Yoraito Sync copies a company's books from its accounting system to your computer and keeps that copy up to date. It works with QuickBooks Online, Xero, Zoho Books, TallyPrime, NetSuite and Sage Accounting.

From each connected company it copies:

- the chart of accounts and the other lists, such as customers and vendors;
- every transaction header: invoices, bills, payments, credit notes, orders, journals and bank transactions;
- the general ledger, month by month;
- the trial balance;
- the profit and loss and the balance sheet, by month;
- the statement of cash flows (QuickBooks Online only);
- accounts receivable and accounts payable aging;
- budgets (QuickBooks Online, Xero and NetSuite only);
- a cash movement summary and, where the ledger has them, class, department or location segments.

Every sync is kept as a dated snapshot. Earlier snapshots stay on your computer, so two syncs can be compared and a figure can be traced to the ledger lines and the source record behind it.

You use the copy in three places:

- **Excel for Windows:** workbooks built from 25 report templates. Data > Refresh All reads the latest sync from Yoraito Sync on your computer.
- **Google Sheets:** Yoraito Sync writes the latest trial balance into a spreadsheet.
- **Excel for the web:** Yoraito Sync writes the trial balance and template tables into a workbook in your OneDrive.

Yoraito Sync only reads from your accounting systems. Nothing in it writes back to them.

The copied books, the settings and the sync history stay in the `.yoraito` folder in your Windows user folder, and logins stay in Windows Credential Manager. Your books do not pass through a Yoraito server. Two logins take a detour, and no accounting data goes with them: the hosted QuickBooks login passes through Yoraito's token exchange, and a NetSuite login comes back through a relay page Yoraito hosts (or your firm's own copy). Section 11 lists everything that leaves the computer.

### What the window does, and what needs the command line

The window covers everything an accountant needs, and its **Settings** dialog everything an administrator sets up. The `yoraito-sync` command does the same from a copy installed from the source code ([Using the command line](#using-the-command-line)). One task still needs the command line or an AI assistant: setting up and running a consolidation. The window lists consolidation groups and builds their workbooks.

| Task | In the window | On the command line |
|---|---|---|
| Load the demo company | **Load demo company** | `yoraito-sync demo load` |
| Remove a company, or delete a company's stored books | **Remove...** | the window only |
| Connect QuickBooks Online, Xero, Zoho Books, TallyPrime, NetSuite or Sage Accounting | **Connect...**, then the system | `yoraito-sync qbo connect`, `xero connect`, `zoho connect`, `tally connect`, `netsuite connect`, `sage connect` |
| Enter app keys and settings (administrator) | **Settings** | `yoraito-sync qbo set-app` (and `zoho`, `netsuite`, `sage`), or settings.json |
| Sync one company now | **Sync now** | `yoraito-sync sync now --tenant ID` |
| Sync every company now | **Sync all companies** in the tray menu | no |
| Run a full sync | **Full sync** | `yoraito-sync sync now --tenant ID --full` |
| See past syncs and their notes | **Sync log...**: the last 10 | `yoraito-sync sync log --tenant ID` |
| Build an Excel workbook | **Generate workbook**: all templates the company has data for, or one | `yoraito-sync excel template`: any set of templates |
| Connect Google and push the trial balance | **Connect Google**, **Push to Google Sheets** | `yoraito-sync google connect`, `yoraito-sync sheets push` |
| Choose an existing Google Sheet | **Choose spreadsheet...** | `yoraito-sync sheets pick` |
| Push to Excel for the web | **Connect Microsoft**, **Push to Excel for the web** | `yoraito-sync microsoft connect`, `yoraito-sync excel-online push` |
| Consolidate several companies | no; groups are listed, and their workbooks built | `yoraito-sync groups ...`, or an AI assistant |
| Show or replace the install key | **Install key...**: **Copy**, **Replace key...** | `yoraito-sync key show`, `yoraito-sync key rotate` |
| Set up an AI assistant | **Set up AI assistant...** | `yoraito-sync mcp config` |

`ID` is the company id shown in the window's Company list, for example `qbo-9341453045571234`.

## 2. Install, first start and uninstall

### Get the installer

The installer is `yoraito-sync-setup.exe`. There is no public download page yet. Your firm's administrator gets the installer from the Yoraito Sync project's builds and gives it to you.

### The Windows SmartScreen warning

The installer is not code-signed yet, so Windows SmartScreen stops it the first time you run it:

1. A window titled **Windows protected your PC** appears.
2. Click **More info**. The window now shows the file name `yoraito-sync-setup.exe` and **Publisher: Unknown publisher**.
3. Click **Run anyway**.

Expect this warning until the files are code-signed. If the file did not come from your administrator, do not run it. Your browser may also warn when you download it; keep the file only if it came from your administrator.

### Install

1. Run `yoraito-sync-setup.exe`. It installs for your Windows user only, into `%LOCALAPPDATA%\Programs\Yoraito Sync`, so it does not ask for admin rights.
2. On the tasks page, both choices are ticked. Untick any you don't want:
   - **Create a desktop shortcut**
   - **Start Yoraito Sync when I sign in to Windows**. Keep this ticked if you want the schedule to run, and Excel to refresh, without starting Yoraito Sync yourself each day. Excel can only refresh while Yoraito Sync is running.
3. On the last page, leave **Launch Yoraito Sync** ticked and click **Finish**.

The Start menu gets a **Yoraito Sync** folder with **Yoraito Sync**, **Read me** and **Uninstall Yoraito Sync**. The sign-in option adds Yoraito Sync to your Windows startup apps; you can turn it off there later.

### First start

The Yoraito Sync window opens. The top-right corner says **Starting...**, then **Running** in green. A round blue icon with a white "Y" appears in the notification area by the clock. Windows may put it among the hidden icons under the **^** arrow.

On a new installation the Company list is empty and the Connections box says **No company connected yet**. Section 4 shows how to try the app with the demo company, and section 5 how to connect your books.

After that, start Yoraito Sync from the Start menu or the desktop shortcut. If it is already running, starting it again brings its window to the front instead of opening a second one.

### What runs in the background

Yoraito Sync is one program: the window, the tray icon, and a small service that holds your logins, runs the sync schedule and answers Excel. The service listens on `127.0.0.1`, port 8765 (the `port` setting), and only programs on your own computer can reach it. When you quit Yoraito Sync, the service stops with it: nothing syncs and Excel cannot refresh until you start it again.

### Upgrade

Quit Yoraito Sync from the tray, then run the new `yoraito-sync-setup.exe`. It replaces the installed version and keeps your data, settings and logins.

### Where your data lives

| Where | What |
|---|---|
| `%USERPROFILE%\.yoraito\storage` | The copied books, with every earlier snapshot |
| `%USERPROFILE%\.yoraito\sync\settings.json` | Settings; no passwords or tokens |
| `%USERPROFILE%\.yoraito\sync\connections.json` | The connected companies |
| `%USERPROFILE%\.yoraito\sync\sync_log.jsonl` | One line per sync: what was pulled, notes and errors |
| `%USERPROFILE%\.yoraito\sync\state\` | Where each company's syncing has got to |
| `%USERPROFILE%\.yoraito\sync\sheet_targets.json` | The Google Sheet chosen for each company |
| `%USERPROFILE%\.yoraito\sync\excel_online.json` | Each company's OneDrive workbook and its last push |
| `%USERPROFILE%\.yoraito\sync\mcp_tool_calls.jsonl` | Every tool call an AI assistant made |
| `%USERPROFILE%\.yoraito\sync\exports\` | Files an AI assistant exported |
| Windows Credential Manager, **Windows Credentials**, under **Generic Credentials**: entries named `yoraito` or ending in `@yoraito` | Logins, app secrets your administrator saved, and this installation's install key |

Other Yoraito tools share the `.yoraito` folder.

### Uninstall

1. Right-click the tray icon and choose **Quit**.
2. In Windows Settings, open **Apps**, find **Yoraito Sync** and choose **Uninstall**. **Uninstall Yoraito Sync** in the Start menu does the same.

The uninstaller removes the program and the start-at-sign-in entry. It keeps your data: the `%USERPROFILE%\.yoraito` folder and the Credential Manager entries. To remove them as well, delete the folder, then open Credential Manager (search for it in the Start menu), choose **Windows Credentials** and remove each entry named `yoraito` or ending in `@yoraito`. Other Yoraito tools use the same folder and entries, which is why the uninstaller leaves them.

### Using the command line

The installer does not add a `yoraito-sync` command, and the window covers what an accountant needs. Starting `yoraito-sync.exe` with words after it opens the window and ignores the words, except `yoraito-sync.exe mcp`, which an AI client runs (section 10). The commands in this manual are for a copy of yoraito-sync installed from its source code, next to the app:

- Python 3.11 or later, and uv;
- `uv sync`, run once in the source folder (it fetches the public `yoraito-core` dependency).

Your firm's administrator sets this up. Then open a Command Prompt in that folder and type each command with `uv run` in front, for example `uv run yoraito-sync xero connect`. This manual leaves out `uv run`.

The commands work with the Yoraito Sync that is already running: they read the same settings and use the same install key. Start the app first. If it is not running, a command stops with "yoraito-sync is not running. Start it with: yoraito-sync serve"; start the app from the Start menu instead.

`yoraito-sync --help` and `yoraito-sync <command> --help` list every option.

## 3. The window and the tray icon

![The Yoraito Sync window on a new installation](manual/window-first-start.png)

### The window, from top to bottom

| Box | Control | What it does |
|---|---|---|
| Header | status, top right | **Starting...**, then **Running** in green. **Not reachable** in red when the window cannot reach the background service, and **Could not start on port 8765** in red when another program holds the port (section 12). |
| Company | list | Every company with data on this computer, and every connected company whose first sync has not finished yet. A connected company shows as its name and id, for example `Acme Ltd (qbo-9341453045571234)`; the demo company shows as `demo`. Consolidation groups follow, as `Consolidation group: <name> (group-<name>)`. The boxes below act on the company or group chosen here. |
| | **Load demo company** | Adds the sample company `demo` (section 4). |
| | **Remove...** | Removes the company chosen in the list: it stops syncing and its login is forgotten. You choose whether its stored books stay on this computer (section 5, "Connecting again, and removing a company"). |
| Connections | status | How many companies are connected, for example **2 companies connected**, or **No company connected yet**. |
| | **Connect...** | Opens a box to choose QuickBooks Online, Xero, Zoho Books, TallyPrime, NetSuite or Sage Accounting, then opens that system's sign-in in your browser; TallyPrime connects without one (section 5). |
| | **Connect Google** | Opens the Google login in your browser, so Yoraito Sync can write to Google Sheets (section 8). |
| Sync | status | For the chosen company: **Last sync 11 Nov 2026 09:15: done.**, or **failed.** followed by the error; **Syncing...**; **Not synced yet.**; **Not connected, so it does not sync.** for a company with no accounting system behind it, such as the demo. With no company at all it says **Click Connect... to connect a company, or load the demo company.**, and for a consolidation group **A consolidation group is not synced: its figures come from consolidating its companies.** |
| | **Sync now** | Starts a sync of the chosen company (section 6). The Sync buttons are greyed out for a consolidation group. |
| | **Full sync** | Starts a full sync of the chosen company, which pulls everything again (section 6). |
| | **Sync log...** | Shows the chosen company's last 10 syncs, newest first, with their notes and errors (section 6). |
| Excel (Power Query template workbook) | template list | **All templates**, or one of the 25 templates (section 7). |
| | **Generate workbook** | Asks where to save, then has Excel build the workbook: with **All templates**, the templates the company has data for. A line under the list shows progress and where the file was saved. |
| | **Open workbook** | Opens the workbook you built last since Yoraito Sync started, or asks you to choose one. |
| Excel for the web (OneDrive) | status | Who is signed in to Microsoft and how the chosen company's last push went; **Microsoft is not connected.**; or what the administrator has to set up. |
| | **Connect Microsoft** | Opens the Microsoft sign-in in your browser; a work or school account (section 7). |
| | **Push to Excel for the web** | Writes the trial balance and the template chosen in the Excel box to the company's workbook in OneDrive, and follows the push until it ends (section 7). |
| Google Sheets | status | Where pushes write: **Pushes write to "<title>".**, or **No spreadsheet chosen: each push creates a new one.** |
| | **Choose spreadsheet...** | Opens Google's file picker in your browser, to choose an existing spreadsheet for the company (section 8). |
| | **Push to Google Sheets** | Writes the chosen company's latest trial balance to a spreadsheet (section 8). |
| Footer | version | For example `yoraito-sync 0.1.0.dev0`. |
| | **Install key...** | Shows the install key, with **Copy** and **Replace key...** ([Sharing a workbook, and the install key](#sharing-a-workbook-and-the-install-key)). |
| | **Set up AI assistant...** | Shows the entry for your AI client's settings, with **Copy** (section 10). |
| | **Settings** | Opens the Settings dialog, where an administrator enters app keys and settings ([Settings](#settings)). |

The window reads the company list, the sync status, and the chosen company's Excel for the web and Google Sheets lines again every 30 seconds. When an action fails, a message box says what failed and why, for example "Could not start the sync: a sync for that company is already running." Section 12 lists the reasons and what to do.

### Closing the window

Closing the window with its **X** keeps Yoraito Sync running in the tray, where it goes on syncing and answering Excel. The first time, Windows shows the notification "Still running and syncing in the background. Quit from the tray icon." To end Yoraito Sync, choose **Quit** in the tray menu. If the tray icon could not start, closing the window quits.

### The tray icon

The icon is a round "Y". Its colour shows the state, which it checks every 30 seconds. Hover over it to read the state.

| Colour | Hover text | Meaning |
|---|---|---|
| Blue | Yoraito Sync: Running | Running. No sync is running and none failed last time. |
| Yellow, with a white dot | Yoraito Sync: Syncing | A sync is running. |
| Red, with a white dot | Yoraito Sync: Last sync failed | The last sync of at least one company failed. |
| Red, with a white dot | Yoraito Sync: Error | The background service answered with an error. |
| Grey | Yoraito Sync: Not running | The background service does not answer. |

Click the icon to open the window. Right-click it for the menu:

| Menu item | What it does |
|---|---|
| **Open Yoraito Sync** | Shows the window. |
| **Status: ...** | The state from the table above. It is greyed out. |
| **Sync all companies** | Starts a sync of every connected company. A notification says "Syncing 3 companies.", "Every connected company is syncing now." or "No company is connected yet." |
| **Open workbook** | Opens the workbook built last since Yoraito Sync started, or asks you to choose one. |
| **Open dashboard** | Opens a page in your browser listing the companies with data and the consolidation groups on this computer. It also signs that browser in to Yoraito Sync's pages, which the "open" links in Google Sheets need (section 8). |
| **Open Google Sheets** | Opens sheets.google.com in your browser. |
| **Settings** | The same as the **Settings** button. |
| **Quit** | Ends Yoraito Sync: the window, the tray icon, the schedule and Excel refresh. |

### Settings

Click **Settings**. The Settings dialog is for whoever sets up Yoraito Sync. It has a tab for each thing that needs a one-time setup: **QuickBooks**, **Xero**, **Zoho Books**, **NetSuite**, **Sage**, **Google**, **Microsoft**, and **Sync and TallyPrime**.

![The Settings dialog, QuickBooks tab](manual/dialog-settings.png)

| Tab | What to enter |
|---|---|
| QuickBooks | **Login method** (whichever is set up, the hosted login, or your firm's own Intuit app) and **Company type** (Production, or Sandbox for an Intuit developer test company); the hosted login's **Exchange URL** and **Client ID** from Yoraito; or your own Intuit app's **Client ID**, **Client secret** and **Redirect URI** |
| Xero | The Xero app's **Client ID** |
| Zoho Books | The Zoho app's **Client ID** and **Client secret** |
| NetSuite | The integration record's **Client ID**, and its **Client secret** or **Public client**; the **Relay page address** |
| Sage | The Sage app's **Client ID** and **Client secret** |
| Google | The OAuth client's **Client ID** and **Client secret**; the **API key** and **App ID** for choosing an existing spreadsheet |
| Microsoft | The app registration's **Client ID** and **Tenant** |
| Sync and TallyPrime | **Check every (minutes)**, which is `sync_interval_minutes`; **TallyPrime allowed hosts**, separated by commas |

Each tab also shows the redirect or callback address to register in that system's developer console, with this installation's port. Click **Save**: Yoraito Sync checks the entries, saves them and uses them at once, without a restart. If an entry is wrong, a message names it, for example "Could not save the settings: Relay page address must start with https://.", and nothing is saved.

Client secrets for QuickBooks (your own app), Zoho, NetSuite and Sage go to Windows Credential Manager, under the same entries the `set-app` commands use, and are never shown again: the dialog says **saved** next to a secret that is there, and **not saved** otherwise. Leave a secret empty to keep the saved one; a new client ID needs its secret entered again. The Google client secret is kept in settings.json, but the dialog does not show it either.

**Open settings folder** opens the folder with `settings.json`, `%USERPROFILE%\.yoraito\sync\settings.json`, for the settings the dialog does not show, such as `port` and the per-system intervals. If the file does not exist yet, Yoraito Sync creates it with the default values the first time you save. Edit it in Notepad and save it, then quit Yoraito Sync from the tray and start it again, because it reads a file edited by hand only when it starts.

Any setting can also come from an environment variable named `YORAITO_SYNC_` followed by the setting in capitals, for example `YORAITO_SYNC_PORT`.

| Setting | Default | What it does |
|---|---|---|
| `port` | 8765 | The local port that Excel, the browser pages and the command line use |
| `sync_interval_minutes` | 60 | How often Yoraito Sync checks which companies are due, and the interval for QuickBooks Online. 0 turns the schedule off. |
| `xero_sync_interval_minutes` | 240 | Interval for Xero companies |
| `zoho_sync_interval_minutes` | 360 | Interval for Zoho Books companies |
| `tally_sync_interval_minutes` | 120 | Interval for TallyPrime companies |
| `netsuite_sync_interval_minutes` | 120 | Interval for NetSuite companies |
| `sage_sync_interval_minutes` | 60 | Interval for Sage Accounting companies |
| `sync_on_connect` | `true` | Start a full sync as soon as a company is connected |
| `qbo_mode` | empty | How connecting QuickBooks Online logs in (**Login method** on the QuickBooks tab): `hosted`, `byo` (your firm's own Intuit app), or empty for whichever is set up, hosted first |
| `qbo_environment` | `production` | `sandbox` connects an Intuit developer sandbox company |
| `qbo_hosted_exchange_url`, `qbo_hosted_client_id` | empty | The hosted QuickBooks login. Yoraito supplies both values. |
| `qbo_byo_redirect_uri` | empty | The redirect URI registered in your firm's own Intuit app |
| `xero_client_id` | empty | Your firm's Xero app |
| `netsuite_redirect_uri` | `https://yoraitoai.github.io/netsuite-relay/` | The https address of the NetSuite relay page: Yoraito's hosted copy, or your firm's own |
| `tally_allowed_hosts` | empty list | TallyPrime addresses outside this computer and the office network that Yoraito Sync may reach |
| `google_client_id`, `google_client_secret` | empty | Needed for Google Sheets |
| `google_api_key`, `google_app_id` | empty | Needed to choose an existing Google Sheet |
| `ms_client_id` | empty | Needed for Excel for the web |
| `ms_tenant` | `common` | Who may sign in to Microsoft: `common`, `organizations`, or your organisation's tenant id or domain |

The Zoho, NetSuite and Sage app keys and your own Intuit app's keys are not in this file. The administrator enters them in the Settings dialog, which saves them in Credential Manager; from a source install, the `set-app` commands in section 5 do the same.

## 4. Try it with the demo company

The demo company is a small set of sample books. With it you can try the window, Excel and Google Sheets without connecting an accounting system.

1. Click **Load demo company**.
2. Within a few seconds `demo` appears in the Company list. The Sync box says **Not connected, so it does not sync.**

   ![The window with the demo company loaded](manual/window-demo-loaded.png)

3. In the Excel box, leave **All templates**, or open the list and choose one template.

   ![The template list open in the Excel box](manual/window-template-list.png)

4. Click **Generate workbook**, choose a folder and a new file name, and click **Save**. The Excel box says "Excel is building the workbook. This can take a minute." When Excel has finished, Yoraito Sync asks whether to open the workbook.

The demo company, "Demo Company" in US dollars, has:

- a trial balance as of 31 October 2026;
- a general ledger from January 2025 to October 2026;
- a P&L by month for January to October 2026, a balance sheet for September and October 2026, a statement of cash flows for October 2026, and AR and AP aging, summary and detail, as of 31 October 2026;
- a budget.

Every template has data for the demo company. The pictures in [Excel templates](templates.md) show the demo company built and refreshed in Excel.

**Sync now** does not work for the demo company, because there is no accounting system behind it:

![Message after Sync now on the demo company](manual/dialog-sync-now-demo.png)

Clicking **Load demo company** again changes nothing; the demo data is the same each time. On the command line, `yoraito-sync demo load --variant 2` stores a second demo trial balance with 250.00 moved from Checking to Rent or Lease, as if a bill had been paid after the first sync. That gives you two snapshots to compare, for example with an AI assistant (section 10).

To remove the demo company, quit Yoraito Sync and delete the folder `%USERPROFILE%\.yoraito\storage\tenants\demo`.

## 5. Connect your accounting system

Connecting has two parts:

- **Your firm's administrator** registers the firm's app with the accounting system's developer site (Intuit, Xero, Zoho, NetSuite or Sage) and enters the app's keys in Yoraito Sync's **Settings** (section 3). TallyPrime needs no app.
- **You, the accountant,** click **Connect...**, choose the system, sign in with your own accounting login and choose the companies.

![The Connect box](manual/dialog-connect.png)

| System | One-time setup by the administrator | Then you |
|---|---|---|
| QuickBooks Online | On the QuickBooks tab of Settings: the hosted login's Exchange URL and Client ID from Yoraito, or the firm's own Intuit app's Client ID, Client secret and Redirect URI | **Connect...** > QuickBooks Online |
| Xero | A Xero app; its Client ID on the Xero tab of Settings | **Connect...** > Xero |
| Zoho Books | A Zoho app; its Client ID and Client secret on the Zoho Books tab | **Connect...** > Zoho Books |
| TallyPrime | TallyPrime's HTTP server turned on; no app | **Connect...** > TallyPrime, then choose the company |
| NetSuite | A relay page and an integration record; its Client ID (and Client secret, or Public client) and the relay address on the NetSuite tab | **Connect...** > NetSuite, with the account ID |
| Sage Accounting | A Sage app; its Client ID and Client secret on the Sage tab | **Connect...** > Sage Accounting |

If something is not set up yet, the message names the Settings tab the administrator has to fill in. The command line has the same steps for a source install: the `set-app` commands, and `yoraito-sync <system> connect`.

Yoraito Sync must be running while you connect. Every login except TallyPrime opens in your browser and comes back to Yoraito Sync on the same computer, so finish it there. A login link works once and for 10 minutes, and restarting Yoraito Sync cancels any login in progress.

After a login, the browser shows a page such as **QuickBooks connected** or **Xero connected**, lists the companies, and says "The first sync has started; you can close this tab." The company appears in the window's Company list within 30 seconds, and its first sync, a full sync, runs straight away.

The redirect and callback addresses below use port 8765. If your `port` setting is different, register the addresses with your port.

### QuickBooks Online

**The administrator, once.** Choose one of two ways to log in:

- **Hosted login.** Yoraito runs the Intuit app. Enter the two values Yoraito gives you in **Settings**, on the QuickBooks tab, as **Exchange URL** and **Client ID** under "Hosted login", and click **Save**. They are `qbo_hosted_exchange_url` and `qbo_hosted_client_id` in settings.json. Until they are there, connecting QuickBooks Online shows this message:

  ![Message when the hosted QuickBooks login is not set up](manual/dialog-quickbooks-not-set-up.png)

- **Your firm's own Intuit app.** Create an app at developer.intuit.com with the Accounting scope and register a redirect URI: `http://localhost:8765/oauth/qbo/callback` for a sandbox company, or, for production, an https relay page, because Intuit requires https there. Then enter the app's client ID, client secret and redirect URI in **Settings**, on the QuickBooks tab, under "Your firm's own Intuit app", and click **Save**. The ID and secret go to Credential Manager (from a source install: `yoraito-sync qbo set-app`). If both ways are set up, choose **Your firm's own Intuit app** as the **Login method** to use this one.

**You:**

1. Click **Connect...**, leave **QuickBooks Online** chosen and click **Connect**. Your browser opens the Intuit sign-in, and Yoraito Sync says "Finish the login in your browser, then come back here."
2. Sign in and choose the company.
3. The browser says **QuickBooks connected**. You can close the tab.

The company's id is `qbo-` followed by its QuickBooks company ID. Connect again for each further company. For an Intuit sandbox company, the administrator chooses **Sandbox** as the **Company type** on the QuickBooks tab. On the command line the same login is `yoraito-sync qbo connect`, with `--environment sandbox` for a sandbox company.

QuickBooks reports what changed in the last 30 days. If a company's last sync is older than that, its next sync is a full sync.

### Xero

**The administrator, once:**

1. At developer.xero.com, create an app of type **Auth code with PKCE**. It has no client secret.
2. Add the redirect URI `http://localhost:8765/oauth/xero/callback`.
3. Enter the app's client ID in **Settings**, on the Xero tab, and click **Save**. It is `xero_client_id` in settings.json.

**You:**

1. Click **Connect...**, choose **Xero** and click **Connect**. Your browser opens the Xero login.
2. Sign in and tick the organisations to connect.
3. The browser says **Xero connected** and lists them.

Each organisation becomes a company with the id `xero-` followed by Xero's id for it.

Limits to know:

- Xero's free app tier allows 1,000 calls a day per organisation, so Xero companies sync every 4 hours.
- The general ledger comes from Xero's Journals endpoint, which Xero allows only for apps on its Advanced tier and above. Below that tier the ledger is skipped and the sync log says so (section 12). The trial balance, P&L, balance sheet, aging and budgets still sync.
- Xero has no AR or AP aging detail report; yoraito-sync computes those two for Xero from its open invoices and bills.

### Zoho Books

**The administrator, once:**

1. In Zoho's API console (api-console.zoho.com), create a **Server-based application**.
2. Add the redirect URI `http://localhost:8765/oauth/zoho/callback`.
3. Turn on **Multi DC** in the application's settings, so people whose Zoho account is in another data centre (EU, India, Australia and others) can sign in.
4. Enter the client ID and the client secret in **Settings**, on the Zoho Books tab, and click **Save**. They go to Credential Manager (from a source install: `yoraito-sync zoho set-app`).

**You:**

1. Click **Connect...**, choose **Zoho Books**, click **Connect** and sign in.
2. Every Zoho Books organisation of that login is connected, each with the id `zoho-` followed by its organization id. The browser says **Zoho Books connected**.

Limits to know:

- Yoraito Sync asks Zoho for read-only access.
- Zoho limits calls per organisation per day: 1,000 on the Free plan, 2,000 on Standard, 5,000 on Professional and 10,000 on Premium and above. A sync costs about one call per account plus 15, so Zoho companies sync every 6 hours. Section 12 covers what happens when the limit is reached.
- Zoho's API has no reports, so the trial balance, P&L and balance sheet are computed from the ledger.
- Zoho's API has no budgets, and only the accrual basis is available.

### TallyPrime

TallyPrime has no login. Yoraito Sync reads from TallyPrime on the PC where it runs, so nothing is registered anywhere and there are no secrets.

**Whoever looks after TallyPrime, once:**

1. In TallyPrime, open **F1 Help > Settings > Connectivity** (older releases: Advanced Configuration, or Exchange > Data Synchronization). Set **TallyPrime acts as** to **Server** or **Both**, and note the port; it is 9000 unless someone changed it.
2. Open the company with **Company > Select**. It must be open in TallyPrime whenever Yoraito Sync syncs it.

**You:**

1. Click **Connect...** and choose **TallyPrime**. For a TallyPrime on another PC, replace `localhost` under **Computer** with that PC's name or address, for example `ACCOUNTS-PC`, and change **Port** if it is not 9000.
2. Click **List companies**. The list shows the companies open in TallyPrime. Choose one, or type its name under **Company** exactly as TallyPrime shows it.
3. Click **Connect**. Yoraito Sync says, for example, "Connected Kumar Traders as tally-.... The first sync has started."

![Connecting a TallyPrime company](manual/dialog-connect-tally.png)

On the command line: `yoraito-sync tally companies`, then `yoraito-sync tally connect --company "Kumar Traders"`, with `--host` and `--port` for another PC.

The company's id is `tally-` followed by TallyPrime's company GUID, so renaming the company in TallyPrime does not change it.

**Which addresses are allowed.** Yoraito Sync only sends requests to a TallyPrime on this computer or on the office network: addresses starting 10., 172.16. to 172.31., or 192.168., IPv6 addresses starting `fc` or `fd`, and PC names that resolve only to such addresses. Any other address, for example a TallyPrime reached over a VPN on a public address, must be added by the administrator: in **Settings**, on the Sync and TallyPrime tab, under **TallyPrime allowed hosts** (several separated by commas), or in settings.json as `"tally_allowed_hosts": ["203.0.113.7"]`. No command, AI assistant or request to Yoraito Sync's background service can change that list.

Limits to know:

- TallyPrime answers one request at a time while people work in it, and it cannot list what changed. Each sync reads every master again and the Day Book of the last three months, so TallyPrime companies sync every 2 hours.
- The trial balance, P&L and balance sheet are computed from the opening balances and the Day Book. Where TallyPrime reports a different closing balance, the sync log lists it.
- Aging comes from the Sundry Debtors and Sundry Creditors balances, oldest postings first. TallyPrime's bill-wise details are not read.
- Budgets and TallyPrime's closing stock valuation are not pulled. Cost centres are read from a voucher line's allocation when it has exactly one; split allocations are left unassigned. Only the accrual basis is available.

### NetSuite

NetSuite only sends a login back to an https address, so the login returns through a relay page: a static web page that forwards the browser to Yoraito Sync on this computer.

**The administrator, once** (details in [Connecting accounting systems](connect.md#netsuite)):

1. Yoraito hosts the relay page at `https://yoraitoai.github.io/netsuite-relay/`, and Yoraito Sync uses it by default. A firm that prefers its own copy can put `relay/netsuite.html` from the yoraito-sync source on any static https host and enter that address in step 5. The page holds no secrets.
2. In NetSuite, **Setup > Company > Enable Features > SuiteCloud**: tick **REST Web Services** and **OAuth 2.0**.
3. **Setup > Integration > Manage Integrations > New**: tick **Authorization Code Grant** and the **REST Web Services** scope, enter the relay page's address (`https://yoraitoai.github.io/netsuite-relay/` unless your firm hosts its own) as the **Redirect URI**, tick **Public Client**, save, and copy the client ID.
4. Give the role people sign in with the "Log in using OAuth 2.0 Access Tokens" and "REST Web Services" permissions, and view access to transactions, accounts, subsidiaries and accounting periods.
5. In **Settings**, on the NetSuite tab, enter the client ID, tick **Public client** (or enter the client secret of a confidential record), leave **Relay page address** as it is to keep Yoraito's hosted relay or enter your firm's own, and click **Save** (from a source install: `yoraito-sync netsuite set-app`).

**You:**

1. Find the account ID under **Setup > Company > Company Information**. It looks like `1234567`, or `1234567_SB1` for a sandbox.
2. Click **Connect...**, choose **NetSuite**, enter the account ID and click **Connect**. Sign in.
3. The browser says **NetSuite connected**. With OneWorld, each active subsidiary becomes its own company, `netsuite-<account>-<subsidiary id>`, in that subsidiary's base currency; elimination subsidiaries are skipped. Without OneWorld the account is one company, `netsuite-<account>`.

Limits to know:

- Every NetSuite request holds one slot of the account's concurrency pool (5 on the Standard tier), which the firm's other integrations share. Yoraito Sync keeps at most two requests in flight and syncs NetSuite companies every 2 hours.
- With NetSuite's default token settings, expect to connect again (**Connect...** > NetSuite) about once a week.
- The trial balance, P&L and balance sheet are computed from the ledger by transaction date. NetSuite's own reports use the posting period; lines dated outside their period are listed in the sync log. Only the primary accounting book is read.
- Budgets are not pulled. Only the accrual basis is available.

### Sage Accounting

**The administrator, once:**

1. Sign in to Sage Developer Self Service (developerselfservice.sageone.com) and create an app.
2. Add the callback URL `http://localhost:8765/oauth/sage/callback`, exactly, including the port.
3. Enter the client ID and the client secret in **Settings**, on the Sage tab, and click **Save**. They go to Credential Manager (from a source install: `yoraito-sync sage set-app`).

**You:**

1. Click **Connect...**, choose **Sage Accounting** and click **Connect**. Sign in and choose your country.
2. Every active business that login reaches becomes a company, `sage-` followed by the business id. The browser says **Sage Accounting connected**.

Limits to know:

- Yoraito Sync asks Sage for read-only access.
- A Sage login lasts 31 days and is renewed at every sync. A business that has not synced for 31 days must be connected again.
- Sage's API covers Canada, Spain, France, the UK, Ireland and the US.
- The ledger is on the business's own basis, accrual or cash, from its financial settings.
- The trial balance, P&L and balance sheet are computed from the ledger. Where Sage has its own trial balance (UK, Ireland, Canada), it is stored too and differences are listed in the sync log.
- Aging comes from open sales and purchase invoices. Unallocated credit notes, payments on account and opening-balance invoices are not in it, so totals can differ from Sage's aged debtors and creditors.
- Sage's API has no budgets.
- The Sage login has not yet been tried with a live Sage app.

### Connecting again, and removing a company

Connecting a company again, for example after its login expired, keeps its id and its history and starts a full sync.

To remove a company, choose it in the Company list and click **Remove...**:

1. Yoraito Sync asks whether to remove it. Removing stops its syncs and forgets its login: the login is revoked with the accounting system and deleted from Windows Credential Manager. A login that another connected company still uses stays, for example a Xero login that connected two organisations.
2. It then asks whether to delete the company's stored books from this computer. **No** keeps them: workbooks and AI assistants can still read them, but they no longer change. **Yes** deletes them, together with the company's Google Sheets and Excel for the web targets.

A company that isn't connected, such as the demo company, only has stored books, so **Remove...** asks once and deletes them. A sync of the company must not be running. A company in a consolidation group keeps its stored books until it is taken out of the group, because the group's figures come from them. If revoking fails, for example offline, the login is still deleted from this computer, and the message says so.

## 6. Syncing

### The schedule

While Yoraito Sync runs, each connected company syncs on its system's interval:

| System | Every | Why |
|---|---|---|
| QuickBooks Online | 60 minutes | The default, `sync_interval_minutes` |
| Xero | 4 hours | Xero's free app tier allows 1,000 calls a day per organisation |
| Zoho Books | 6 hours | Zoho's Free plan allows 1,000 calls a day per organisation, and a sync costs about one call per account plus 15 |
| TallyPrime | 2 hours | TallyPrime answers one request at a time while people work in it, and every sync reads three months again |
| NetSuite | 2 hours | Every request holds a slot of the account's concurrency pool, which other integrations share |
| Sage Accounting | 60 minutes | Sage allows 1,296,000 calls a day and a sync costs tens of calls |

The settings in [Settings](#settings) change these intervals. How the schedule runs:

- Every `sync_interval_minutes` (60 by default), Yoraito Sync checks which companies are due. A company is due when its system's interval has passed since its last sync started. The first check comes one interval after Yoraito Sync starts, so use **Sync now** when you need fresh numbers right after starting it.
- Because companies are only checked that often, a system's own interval can make it sync less often than `sync_interval_minutes`, never more often.
- `sync_interval_minutes` set to 0 turns the schedule off for every company; **Sync now** still works. The per-system settings have no "off" value: 0 there means "at every check".
- Nothing syncs while Yoraito Sync is not running. After it starts again, the first check syncs every company that is due.

### Sync now

Choose the company and click **Sync now**. The Sync box says **Syncing...**, and when the sync has ended it shows the result within about 30 seconds. If that company is already syncing, you get "a sync for that company is already running."

**Sync all companies** in the tray menu starts a sync of every connected company.

**Sync now** and **Sync all companies** run a normal sync, which turns into a full sync when one is due. **Full sync** starts a full sync of the chosen company straight away.

### Full and incremental syncs

A **full sync** pulls everything again, from the start of the previous fiscal year to the end of the current month. It runs:

- on the first sync after a company is connected;
- once every 7 days, as a backstop;
- when an incremental sync is not possible, for example a QuickBooks company whose last sync is more than 30 days old;
- when you ask for one: **Full sync** (or `yoraito-sync sync now --tenant ID --full`).

An **incremental sync** pulls again only the ledger months that changed, plus the current and the previous month. How each system finds what changed:

- QuickBooks Online: QuickBooks' change data capture;
- Xero: journals numbered after the last one stored;
- Zoho Books and TallyPrime: they cannot list changes, so the last three months are pulled again;
- NetSuite: transactions changed since the last sync, plus any month whose totals differ from the stored copy;
- Sage Accounting: transactions and ledger entries created or changed since the last sync.

A sync writes a new snapshot only for data that changed.

### Where to see how syncs went

- **The window:** the Sync box shows the chosen company's last sync and whether it worked, with the error if it failed. **Sync log...** lists its last 10 syncs, newest first: when each ended, whether it was full or incremental and why, the new snapshots it wrote, and its notes or error. Notes report data that was skipped or that differs, such as a Xero ledger that was not pulled.
- **The tray icon:** yellow while a sync runs, red when the last sync of any company failed.
- **The command line** (source install):
  - `yoraito-sync sync status` lists every connected company, whether it is syncing, and its last result;
  - `yoraito-sync sync log --tenant ID` lists that company's past syncs, newest first, with their notes and errors. Notes report data that was skipped or that differs, such as a Xero ledger that was not pulled or TallyPrime closing balances that differ from the computed ones.
- **The log file:** `%USERPROFILE%\.yoraito\sync\sync_log.jsonl`, one line per sync.

## 7. Excel

Excel for Windows reads the copied books through Power Query. Yoraito Sync builds the workbook, and from then on Excel refreshes it from Yoraito Sync on your computer.

### Build a workbook

You need Excel for Windows, and Yoraito Sync running.

1. Choose the company in the Company list.
2. In the Excel box, leave **All templates** or choose one template.
3. Click **Generate workbook**. In the **Save the workbook as** window, choose a folder and a file name; the suggested name is `Yoraito-<company id>.xlsx`. Choose a name that does not exist yet: Yoraito Sync never writes over a file and says "That file already exists. Choose a new name; the builder never writes over a file."
4. Excel builds the workbook without showing itself. The Excel box says "Excel is building the workbook. This can take a minute." When it has finished, Yoraito Sync asks "Saved <file name>. Open it in Excel now?"

On the command line you can choose any set of templates:

```
yoraito-sync excel templates
yoraito-sync excel template --tenant qbo-9341453045571234 --out Reports.xlsx
yoraito-sync excel template --tenant zoho-123456 --template pnl-monthly --template ar-aging --out Monthly.xlsx
```

The first command lists the template ids. Without `--template` the workbook gets every template the company has data for, and the command prints the ones it skipped and why. A `--template` the company has no data for is refused before Excel starts.

### When a template has no data for a company

**All templates** builds the templates the company has data for. When Excel has finished, the question "Saved <file name>. ... Open it in Excel now?" lists the others under "Left out, because the company has no data for them:", each with the reason, for example "Statement of cash flows: Xero does not provide a statement of cash flows". The Excel box also says how many were skipped.

Choosing one template the company has no data for stops before the **Save the workbook as** window opens, with a message such as "Could not build the workbook: Statement of cash flows has no data for xero-...: Xero does not provide a statement of cash flows." Choose another template, or **All templates**.

What each template needs:

| Templates | Need | Systems that have it |
|---|---|---|
| Statement of cash flows, Cash flow by quarter | the cash flow report | QuickBooks Online only |
| Budget versus actual, Budget vs. actual by month | a budget for the current fiscal year | QuickBooks Online, Xero and NetSuite |
| AR aging detail, AP aging detail | the aging detail reports | every system (for Xero, computed from its open invoices and bills) |
| Current and quick ratio, Working capital | a trial balance whose account types Yoraito Sync can sort into current and non-current | QuickBooks Online, Xero, Zoho Books, NetSuite and Sage Accounting |
| DSO and DPO | that trial balance, and the general ledger | QuickBooks Online, Xero (Advanced tier), Zoho Books, NetSuite and Sage Accounting |
| Transaction list | the transaction headers | every system |
| Cash movement | the general ledger and a cash or bank account | every system (Xero only on its Advanced tier) |
| P&L by segment | the general ledger's class, department, location or cost centre | QuickBooks Online, Xero (tracking categories), NetSuite, TallyPrime (single cost-centre allocations) |
| P&L by quarter, Revenue by customer, Expenses by vendor, Gross margin by month, Expenses by account, General ledger detail, Net income by month, Operating margin by month | the general ledger | every system; Xero only on its Advanced tier |
| Trial balance, P&L by month, Balance sheet, AR aging, AP aging | the trial balance and reports | every system |

### The 25 templates

| Name in the window | Template id | Sheet | Excel table | What it shows |
|---|---|---|---|---|
| Trial balance | `trial-balance` | Trial Balance | `TrialBalance` | Every account's debit, credit and net at the last sync's as-of date |
| Profit and loss by month | `pnl-monthly` | P&L by Month | `ProfitAndLossByMonth` | Income and expenses by month with a total column, in the accounting system's layout |
| Balance sheet | `balance-sheet` | Balance Sheet | `BalanceSheetByMonth` | Assets, liabilities and equity at each month end |
| Accounts receivable aging | `ar-aging` | AR Aging | `ARAging` | What each customer owes: current, 1-30, 31-60, 61-90 and over 90 days |
| Accounts payable aging | `ap-aging` | AP Aging | `APAging` | What is owed to each vendor, by age |
| Profit and loss by quarter, against last year | `pnl-quarterly` | P&L by Quarter | `ProfitAndLossByQuarter` | This fiscal year's quarters so far, the same quarters last year, and the change year to date |
| Statement of cash flows | `cash-flow` | Cash Flow | `CashFlowByMonth` | Operating, investing and financing cash flows by month |
| Budget versus actual | `budget-vs-actual` | Budget vs Actual | `BudgetVsActual` | This fiscal year's budget against the books: year to date, over or under, % of budget, full-year budget |
| Revenue by customer | `revenue-by-customer` | Revenue by Customer | `RevenueByCustomer` | Revenue per customer for the last twelve months, largest first |
| Expenses by vendor | `expense-by-vendor` | Expense by Vendor | `ExpenseByVendor` | Expenses per vendor for the last twelve months, largest first |
| Gross margin by month | `gross-margin` | Gross Margin | `GrossMarginByMonth` | Revenue, cost of goods sold, gross profit and gross margin % for each month of the fiscal year to date |
| Expenses by account | `expense-by-account` | Expense by Account | `ExpenseByAccount` | Expenses per account for the last twelve months, largest first, with each one's share of the total |
| Current and quick ratio | `current-quick-ratio` | Current Quick Ratio | `CurrentQuickRatio` | Current assets, cash, receivables, current liabilities, the current ratio and the quick ratio |
| General ledger detail | `general-ledger` | General Ledger | `GeneralLedger` | Every ledger line for the fiscal year to date, by account and date |
| AR aging detail | `ar-aging-detail` | AR Aging Detail | `ARAgingDetail` | Each open invoice by age, with its customer, due date and open balance |
| AP aging detail | `ap-aging-detail` | AP Aging Detail | `APAgingDetail` | Each unpaid bill by age, with its vendor, due date and open balance |
| Cash flow by quarter | `cash-flow-quarterly` | Cash Flow Quarterly | `CashFlowByQuarter` | Operating, investing and financing cash flows by fiscal quarter |
| Net income by month | `net-income-by-month` | Net Income by Month | `NetIncomeByMonth` | Revenue, expenses and net income for every month of the fiscal year to date |
| Operating margin by month | `operating-margin` | Operating Margin | `OperatingMarginByMonth` | Revenue, operating expenses, operating income and operating margin % by month |
| Working capital | `working-capital` | Working Capital | `WorkingCapital` | Current assets less current liabilities, account by account |
| DSO and DPO | `dso-dpo` | DSO and DPO | `DSODPO` | Days sales outstanding and days payable outstanding for the fiscal year to date |
| Budget vs. actual by month | `budget-vs-actual-monthly` | Budget vs Actual Monthly | `BudgetVsActualMonthly` | Budget, actual and variance for revenue, expenses and net income, by month and year to date, with the full-year budget |
| Transaction list | `transaction-list` | Transactions | `Transactions` | Every invoice, bill, payment, credit note, order and journal for the fiscal year to date: date, type, number, contact, status, due date, total, paid, outstanding and currency |
| Cash movement | `cash-movement` | Cash Movement | `CashMovement` | Cash and bank receipts, payments and month-end balances, then each account's latest balance. A movement summary, not a classified cash flow statement |
| P&L by segment | `segment-pnl` | Segment P&L | `SegmentPnL` | Revenue, expenses and net income by class, department and location where the ledger carries those dimensions |

[Excel templates](templates.md) explains how each one is calculated and shows pictures of the trial balance, P&L by month and by quarter, balance sheet, cash flow, budget versus actual, AR and AP aging, revenue by customer and expense by vendor. For example, the P&L by month:

![P&L by month, built from the demo company](templates/P-L-by-Month.png)

### What is in a workbook

- One sheet per template. Cell A1 holds the title, A2 a one-line description ending "Data > Refresh All updates it from yoraito-sync.", and the table starts at row 4. Money is formatted with negatives in brackets; totals and headings are bold.
- Reports keep the accounting system's layout: section headings, indented lines, totals at their section's level, and one column per month or aging bucket.
- Hidden helper columns: `Source` on the trial balance, `Section` and `Kind` on every other sheet.
- A last sheet, **About**, gives the company id, the address the data comes from (`http://127.0.0.1:8765`) and when the workbook was built, and says to look values up by the Key column (the source system's id) and, if a refresh says the credentials are invalid, to paste the install key into the `YoraitoKey` query.
- The queries: `YoraitoKey` holds the install key, `YoraitoTenant` the company id, and there is one query per sheet.
- The tables computed from the ledger run through the last complete month. On 11 November they run through 31 October, so a few days of November are never compared with a whole month.

### Refresh All

To get the latest numbers, click **Refresh All** on Excel's **Data** tab. The workbook also refreshes when you open it. Either way, Yoraito Sync must be running on your computer.

A refresh reads the latest sync Yoraito Sync holds; it does not sync. For figures as of now, click **Sync now** in Yoraito Sync, wait until the Sync box says **done**, then click **Refresh All**.

The first time a workbook refreshes, Excel may ask how to connect to `http://127.0.0.1:8765`; choose **Anonymous** (section 12).

### Look values up by the Key column

When the books gain or lose an account, customer or vendor, rows move. Formulas that point at cell positions then pick up the wrong row. Every data row has a **Key** column, the id of the account, customer or vendor in the accounting system, which does not change between refreshes. Look values up by it, using the table names from the template list:

```
=XLOOKUP("35", TrialBalance[Key], TrialBalance[Debit])
=SUMIFS(BudgetVsActual[Actual YTD], BudgetVsActual[Key], "1")
```

Total and heading rows have no key. Find them by their text in the `Line` column:

```
=XLOOKUP("Net Income", ProfitAndLossByMonth[Line], ProfitAndLossByMonth[Total])
```

On the demo company these return 48,150.25 (Checking), the year-to-date actual for Services, and 36,230.15.

### Point a workbook at another company

1. On the **Data** tab, choose **Get Data > Launch Power Query Editor**.
2. Select the `YoraitoTenant` query and replace the company id with the other company's id.
3. Click **Close & Load**, then **Refresh All**.

The other company needs data for every template in the workbook (see the table above).

### Sharing a workbook, and the install key

Each workbook holds this computer's install key in its `YoraitoKey` query, where anyone who opens the Power Query Editor can read it. The key is what lets programs on your computer read your companies from Yoraito Sync. It is no use on another computer, because a workbook only ever reads from `127.0.0.1`, the computer it is opened on.

When you send a workbook to someone:

- they see the figures as of its last refresh, and they can read your key;
- to refresh it on their own computer, they need Yoraito Sync there with the same company, and either replace the `YoraitoKey` value with their own key (**Install key...**, then **Copy**, on their computer) or build their own workbook.

To make your old key useless, click **Install key...**, then **Replace key...**, and confirm. It replaces the key at once. Every workbook built with the old key then fails to refresh with "yoraito-sync answered 401: install_key_required". Build those workbooks again, or paste the new key from **Install key...** into their `YoraitoKey` query. Browser pages need **Open dashboard** again, and an AI client set up on this computer needs restarting. On the command line: `yoraito-sync key rotate`.

### Excel for the web

Excel for the web cannot refresh from your computer, so Yoraito Sync writes the numbers into a workbook in your OneDrive through Microsoft Graph instead. It needs a work or school Microsoft account, and only runs when you ask for it; there is no schedule.

**The administrator, once:** registers an app in Microsoft Entra and enters its client ID (and, for one organisation, its tenant ID) in **Settings**, on the Microsoft tab (`ms_client_id` and `ms_tenant`). The steps are in the [setup guide](SETUP-GUIDE.md#microsoft-an-app-registration-for-excel-for-the-web).

**You:**

1. Click **Connect Microsoft** and sign in with your **work or school** Microsoft account. Accept the permissions: your own files and your profile. Personal accounts (Outlook.com, Hotmail) are refused, because Microsoft's Excel API only works on OneDrive for Business and SharePoint.
2. Choose the company, and in the Excel box **All templates** or one template, then click **Push to Excel for the web**. The trial balance always goes first, then each template's table on its own sheet. With **All templates**, the templates the company has no data for are left out.
3. The Excel for the web box says **Pushing to Excel for the web...** until the push ends. Then Yoraito Sync lists each sheet with its row count, and any templates it left out, and asks "Open it in Excel for the web?". The workbook is `Yoraito\<company name> (<company id>).xlsx` in your OneDrive.

The Excel for the web box shows who is signed in to Microsoft and how the chosen company's last push went. On the command line: `yoraito-sync excel-online push --tenant <company id>`, with `--tables` and template ids (or `--tables all`) to add template tables, and `yoraito-sync excel-online status --tenant <company id>`.

Each sheet has a title, a line with the date and time of the push (UTC), a bold header row and a **Key** column. The values are plain numbers and text, never formulas, in plain ranges rather than Excel tables, so look values up by column:

```
=XLOOKUP("35", 'Trial Balance'!G:G, 'Trial Balance'!D:D)
```

A push clears and rewrites only its own sheets; formulas and notes on your other sheets stay. Moving or renaming the workbook in OneDrive is fine, because the next push finds it again. A Microsoft login lasts 90 days and is renewed with each push; a password change or a revoked session ends it earlier, and then you click **Connect Microsoft** again.

## 8. Google Sheets

### One-time setup by the administrator

- In Google Cloud, create an OAuth client of type **Desktop app**, turn on the Google Sheets API, and enter the client's ID and secret in **Settings**, on the Google tab (`google_client_id` and `google_client_secret`).
- To let people choose an existing spreadsheet, also turn on the Google Picker API and enter the **API key** and **App ID** on the same tab (`google_api_key` and `google_app_id`). The steps are in the [setup guide](SETUP-GUIDE.md#google-the-picker-to-choose-an-existing-sheet).

### Connect Google

1. Click **Connect Google**. Your browser opens the Google sign-in.
2. Sign in and allow access. Yoraito Sync asks Google only for access to files it creates or that you choose for it with Google's file picker, and nothing else in your Drive.
3. The browser says **Google connected**: "yoraito-sync can now create and update its own sheets. You can close this tab."

You do this once on each computer; the login is kept in Credential Manager.

### Push the trial balance

1. Choose the company and click **Push to Google Sheets**.
2. A box asks where to write:

   ![The Push to Google Sheets box](manual/dialog-push-to-google-sheets.png)

   - Leave it empty to write into the spreadsheet chosen for this company with Google's file picker (below). If none was chosen, Yoraito Sync creates a new spreadsheet called `Yoraito - <company name or id> - Trial Balance`.
   - Or paste the link of a spreadsheet Yoraito Sync created earlier, to update that one.
3. Click **OK**. Yoraito Sync says "Wrote <n> rows. Open the spreadsheet?"

Yoraito Sync does not remember spreadsheets it creates. Without a chosen spreadsheet, every push with an empty box creates a new one. To keep one up to date, paste its link each time, or choose it once with the file picker.

A link to a spreadsheet that Yoraito Sync neither created nor was given with the file picker fails, because Google does not let Yoraito Sync open it.

On the command line: `yoraito-sync sheets push --tenant ID`, with `--spreadsheet-id` and a spreadsheet's id to write into that one.

### What the sheet looks like

Yoraito Sync writes a tab called **Trial Balance**:

- row 1: "Trial balance as of <date> (<currency>)";
- row 2: "Source: <system> - snapshot <snapshot id>", where the system is QuickBooks Online, Xero, Zoho Books, TallyPrime, NetSuite, Sage Accounting, or Consolidation group for a group;
- row 4: the headings Account code, Account, Type, Debit, Credit, Net and Source;
- one row per account, with an **open** link in the Source column;
- a Total row that adds up Debit, Credit and Net with SUM formulas.

The first four rows are frozen. Each push clears and rewrites the Trial Balance tab only; other tabs are left alone. Account names are written as plain text, so a name that starts with `=` never becomes a formula.

### Choose an existing spreadsheet

To have the trial balance go into a spreadsheet you already have, such as a board pack, choose it once with Google's file picker.

1. Choose the company and click **Choose spreadsheet...**. The Google Sheets box says "Choose the spreadsheet in your browser. It shows here once chosen."
2. Your browser opens a Yoraito Sync page, **Choose a Google Sheet**, and then Google's file picker, which lists only Google Sheets files. Choose the spreadsheet.
3. The page says: "Done. Pushes for this company now write into “<title>”. You can close this tab." The Google Sheets box in the window then says **Pushes write to “<title>”.**

From then on, **Push to Google Sheets** with an empty box writes into that spreadsheet. It adds a tab called **Trial Balance**, or rewrites it if it is there, and leaves the other tabs alone. Choosing the spreadsheet is what gives Yoraito Sync access to it, and only to it. To switch to another spreadsheet, click **Choose spreadsheet...** again. On the command line: `yoraito-sync sheets pick --tenant <company id>`.

If the chosen spreadsheet can no longer be opened, for example because it was deleted, a push fails with Google's reason and "This is the spreadsheet chosen for the company; choose another with Choose spreadsheet... in the Yoraito Sync window (from a source install: `yoraito-sync sheets pick`)."

If the page says **Google Picker is not ready**, it names what is missing: the Google client ID and secret, or the API key and app ID, which an administrator enters in Settings, on the Google tab; or connecting Google first with **Connect Google**.

### The "open" links

Each account's **open** link shows a page from Yoraito Sync on your computer with the account, its type, debit, credit and as-of date, the snapshot it came from (marked "(not the latest)" if a newer sync exists), when that snapshot was pulled, and the source reference in the accounting system.

The links point at `http://127.0.0.1:8765` on your computer, so:

- they only work on the computer where Yoraito Sync runs, while it runs;
- the browser must be signed in to Yoraito Sync's pages. Choose **Open dashboard** in the tray menu once, in the same browser; that sign-in usually lasts until you close the browser. Without it, the link shows `{"error":"install_key_required"}`;
- the snapshot must still be on that computer. Otherwise the page says "That snapshot is not on this computer."

## 9. Consolidation (several companies)

A consolidation group turns several connected companies into one set of figures: a trial balance, a P&L by month and a balance sheet in one reporting currency, with a column for each company, one for eliminations and a total. The companies can be in different accounting systems. Each company's accounts are mapped to a standard chart of 36 accounts first; Yoraito Sync suggests the mapping and a person confirms it.

The window lists consolidation groups in its Company list and builds their workbooks, but has no screen for setting a group up yet. The command line covers creating a group, suggesting the mapping, checking it and consolidating. Confirming suggestions, mapping an account by hand, entering exchange rates and entering eliminations need an AI assistant with the `sync_coa_map` tool (section 10), or the local API described in [Consolidation](consolidation.md).

1. **Sync each company.** For a consolidation as of 31 October, each member needs a trial balance as of 31 October, and a general ledger or monthly P&L for each month. A normal sync pulls both.
2. **Create the group:**

   ```
   yoraito-sync groups create --name "Acme Group" --members qbo-123145,xero-6a1f --currency USD
   ```

   Members are company ids. Add `--fiscal-start-month 4` for a fiscal year that starts in April; the default is January. The group's id is `group-` followed by its name in lower case with dashes, here `group-acme-group`.
3. **Suggest a mapping:**

   ```
   yoraito-sync groups suggest --group group-acme-group
   ```

   Each member account gets a suggested standard account, with a confidence and the reason, for example "QuickBooks type 'Bank' -> Current Assets; name matches -> 1000 Cash and Cash Equivalents". Running it again only adds suggestions for new accounts; it never changes a rule that exists.
4. **Review and confirm.** Suggestions are not used until a person confirms them. Ask your AI assistant to show the mapping, change the rules you disagree with, and confirm the rest, either by name or every suggestion above a confidence you choose.
5. **Check what is left:**

   ```
   yoraito-sync groups validate --group group-acme-group --as-of 2026-10-31
   ```

   It ends with "Ready to consolidate." or "Not ready:" and the reasons: accounts with a balance and no rule, rules that are still suggestions, rules that cross classifications or point at codes the chart lacks, and members without a trial balance for that date.
6. **Exchange rates.** Members in another currency need rates into the reporting currency, entered by you through your AI assistant: the closing rate at the consolidation date for balance sheet accounts, the average rate for the fiscal year to date for P&L accounts in the trial balance, and the average rate for each month of the P&L by month. A rate means one unit of the member's currency equals that many units of the reporting currency. Rates are looked up by exact date. The difference that translation leaves goes to the currency translation adjustment (CTA) account in equity.
7. **Eliminations.** Enter intercompany eliminations by hand, as balanced entries in the reporting currency, through your AI assistant. Yoraito Sync does not find intercompany balances by itself.
8. **Consolidate:**

   ```
   yoraito-sync groups consolidate --group group-acme-group --start 2026-01-01 --end 2026-10-31
   ```

   Use whole months: `--start` on the 1st, `--end` on a month end. It refuses to run while an account with a balance is unmapped or only suggested, a rate is missing or a member lacks data, and says which. `--include-suggested` runs it with unconfirmed suggestions as a preview.
9. **Read the results in Excel.** Choose the group in the window's Company list, where it shows as `Consolidation group: Acme Group (group-acme-group)`, and click **Generate workbook**. On the command line:

   ```
   yoraito-sync excel template --tenant group-acme-group --out Acme-Group.xlsx
   ```

   A group's workbook has three sheets: the trial balance, the P&L by month and the balance sheet. Each row's Key is the standard account code. After you consolidate again, click **Refresh All**.

Yoraito Sync records each change to a group as made by the Windows user running it.

Not covered yet: automatic intercompany matching, historical rates for equity, minority interests, and members whose fiscal year starts in a different month from the group's.

## 10. Using an AI assistant (MCP)

Yoraito Sync includes an MCP server, so an AI assistant such as Claude Desktop, Claude Code or Cursor can read your synced books, start a sync, trace a figure and export a workbook. The assistant chooses the tools and explains the results; every number comes from Yoraito Sync.

### What it can do

| Tool | What it does | Changes anything |
|---|---|---|
| `sync_status` | Connected companies with their last sync and its outcome, companies that are stored but not connected (such as the sample company `demo`), consolidation groups, and the schedule | no |
| `sync_connect` | Gives you a login link to open (QuickBooks, Xero, Zoho Books, NetSuite, Sage Accounting), or connects a TallyPrime company at once | starts a login |
| `sync_pull` | Syncs a company now | calls the accounting system |
| `sync_reports` | Lists the reports and analyses available for a company | no |
| `sync_report` | One report or analysis as a table | no |
| `sync_query` | One read-only SQL query over a company's tables | no |
| `sync_diff` | Trial balance changes between two syncs | no |
| `sync_lineage` | Where a trial balance figure came from: its snapshot, source reference and ledger lines | no |
| `sync_schedule` | Reads or changes how often companies sync | can change `sync_interval_minutes` in settings.json |
| `sync_export` | An Excel workbook of the templates the company has data for (it names the ones it skipped and why), or one report as a CSV file, in `%USERPROFILE%\.yoraito\sync\exports`. In the CSV, text that Excel would read as a formula (starting with =, +, - or @) gets a leading apostrophe. | writes a new file |
| `sync_coa_map` | Consolidation: creates groups, suggests and confirms the mapping, enters rates and eliminations, consolidates | changes a group's setup |

### What it cannot do

- Write to your accounting systems.
- Change or delete stored snapshots or the sync history.
- Run anything but one read-only query at a time; queries cannot read or write files, and a query stops after 30 seconds.
- Overwrite a file: exports always get a new file name.
- Change the TallyPrime address rule in `tally_allowed_hosts`.

Yoraito Sync also tells the assistant to quote only numbers that a tool returned, with the snapshot id, and to describe any change and wait for your yes before using a tool that changes something. Your AI client may also ask you to approve each tool call, depending on its settings.

### Set it up

**Claude Desktop, one click:** double-click `yoraito-sync-<version>.mcpb` from the Sync release and click **Install**. Keep Yoraito Sync running. The extension is a separate binary; it talks only to the local Sync app. Sync writes a user-only key file (`%USERPROFILE%\.yoraito\sync\install-key`) so the extension does not have to ask Keychain for the install key. Deleting that file makes the extension fall back to Keychain.

**Any MCP client:** click **Set up AI assistant...** in the window. It shows the `"mcpServers"` entry for your AI client's MCP settings, with a **Copy** button. The entry starts `yoraito-sync.exe` with the argument `mcp`, which runs the assistant tools instead of opening a window. Add it (Claude Desktop: Settings > Developer > Edit Config, `claude_desktop_config.json`; Cursor: `.cursor/mcp.json`) and restart the client. The client starts the tools itself when it needs them, and they read through the running Yoraito Sync, so keep it running; otherwise a tool says "Start the Yoraito Sync app (Start menu or desktop shortcut)." From a source install, `yoraito-sync mcp config` prints the entry for that Python, and Claude Code adds it with `claude mcp add`.

### What the assistant sends away

Tool results, such as figures, account names and ledger lines, go to your AI client and to the AI service behind it as part of the conversation. Use an AI service your firm has approved for client data.

### The audit log

Every tool call is written to `%USERPROFILE%\.yoraito\sync\mcp_tool_calls.jsonl`: the tool, its arguments with secrets removed, the outcome and a short summary. Each line carries a fingerprint (hash) of the line before it, so an edited or deleted line breaks the chain.

`yoraito-sync mcp log` first says "audit log intact", or "audit log BROKEN at line N: edited or deleted entries", then lists the last 20 calls with their time, `ok` or `error`, the tool and the summary.

## 11. Your data and security

- **Your books stay on your computer.** The copy is in `%USERPROFILE%\.yoraito`, in files that only your Windows account and administrators can open. Yoraito Sync does not encrypt them itself; use your firm's disk encryption on laptops.
- **Logins are in Windows Credential Manager.** Refresh tokens, the app secrets your administrator saved, and the install key are kept there. Short-lived access tokens are only kept in memory. `settings.json` and the logs hold no passwords or tokens. `settings.json` does hold two Google values: `google_client_secret`, which belongs to a desktop app and which Google does not treat as confidential, and `google_api_key`, a browser key restricted to the Google Picker API.
- **The install key.** Each installation gets its own random key. Excel, the window, the command line and an AI assistant send it with every request, and Yoraito Sync refuses requests without it. Browser pages use a sign-in made from it. Other people who use the same computer under their own Windows accounts can reach Yoraito Sync but cannot read your key from your Credential Manager. **Replace key...** under **Install key...** (or `yoraito-sync key rotate`) replaces the key.
- **Only your computer can reach Yoraito Sync.** It listens on `127.0.0.1`, so other machines on the network cannot connect, and it refuses requests from websites you visit.
- **Read-only.** Yoraito Sync never writes to your accounting systems.
- **What leaves your computer:**
  - sync requests, straight from your computer to the accounting system's API;
  - with the hosted QuickBooks login, the login and its token refreshes pass through Yoraito's token exchange, because Intuit requires a client secret that a desktop app cannot hide. The exchange never calls the QuickBooks data API and stores nothing;
  - a NetSuite login passes through the relay page (Yoraito's hosted copy or your firm's own), which holds no secrets; the code it forwards is useless without a second value that never leaves your computer;
  - the trial balance, when you push it to Google Sheets; the file picker page also loads Google's own script;
  - the tables you push to OneDrive for Excel for the web;
  - tool results you ask an AI assistant about (section 10).
- **No usage data.** Yoraito Sync sends no telemetry.

## 12. Troubleshooting

### Messages in the window

An error message starts with what failed, such as "Could not start the sync:" or "Could not push to Google Sheets:", then gives the reason. The command line shows the code from the first column instead, for example `409: {"detail":"xero_client_not_configured"}`.

| Code | Reason shown | What to do |
|---|---|---|
| `install_key_required` | the daemon refused this app's install key. If the key was rotated, restart Yoraito Sync. | Quit Yoraito Sync from the tray and start it again. If it keeps happening, another copy of yoraito-sync with a different key holds the port; quit it. |
| `not_connected` | that company is not connected to an accounting system, so there is nothing to sync. | Expected for the demo company. For your own company, connect it (section 5). |
| `sync_already_running` | a sync for that company is already running. | Wait for it; the Sync box shows the result. |
| `no_trial_balance` | that company has no trial balance yet. Sync it first. | Click **Sync now** and wait for **done**. |
| `hosted_exchange_not_configured` | the hosted QuickBooks login is not set up. An administrator has to enter the hosted exchange URL and client ID from Yoraito, or the firm's own Intuit app, in Settings, on the QuickBooks tab. | Ask your administrator to enter the two values from Yoraito, or the firm's own Intuit app, on the QuickBooks tab. |
| `byo_app_not_configured` | no Intuit app is set up. An administrator has to enter the app's client ID, client secret and redirect URI in Settings, on the QuickBooks tab. | Administrator: enter them on the QuickBooks tab of Settings. |
| `bad_mode` | the QuickBooks login method (qbo_mode in settings.json) must be "hosted" or "byo". An administrator can choose it in Settings, on the QuickBooks tab. | Choose the **Login method** on the QuickBooks tab. |
| `bad_environment` | the QuickBooks company type (qbo_environment in settings.json) must be "production" or "sandbox". An administrator can choose it in Settings, on the QuickBooks tab. | Choose the **Company type** on the QuickBooks tab. |
| `xero_client_not_configured` | Xero is not set up. An administrator has to enter the Xero app's client ID in Settings, on the Xero tab. | Administrator: enter it on the Xero tab of Settings. |
| `zoho_app_not_configured` | no Zoho app is set up. An administrator has to enter the Zoho app's client ID and client secret in Settings, on the Zoho Books tab. | Administrator: enter them on the Zoho Books tab. |
| `netsuite_app_not_configured` | no NetSuite integration record is set up. An administrator has to enter its client ID in Settings, on the NetSuite tab. | Administrator: enter it on the NetSuite tab. |
| `netsuite_redirect_not_configured` | NetSuite needs the https address of the relay page. An administrator has to enter it in Settings, on the NetSuite tab. | Administrator: enter the relay page's address on the NetSuite tab. |
| `bad_netsuite_redirect_uri` | the NetSuite relay page address must start with https://, because NetSuite refuses http:// addresses. An administrator can correct it in Settings, on the NetSuite tab. | Administrator: host the relay page on https and enter that address on the NetSuite tab. |
| `bad_netsuite_account` | that is not a NetSuite account id. It looks like 1234567, or 1234567_SB1 for a sandbox. | Copy the id from Setup > Company > Company Information. |
| `sage_app_not_configured` | no Sage app is set up. An administrator has to enter the Sage app's client ID and client secret in Settings, on the Sage tab. | Administrator: enter them on the Sage tab. |
| `tally_host_not_allowed` | Yoraito Sync only connects to a TallyPrime on this computer or the office network. To allow another address, an administrator adds it to TallyPrime allowed hosts in Settings, on the Sync and TallyPrime tab (tally_allowed_hosts in settings.json). | See [TallyPrime address refused](#tallyprime-address-refused). |
| `google_client_not_configured` | Google is not set up. An administrator has to enter the Google client ID and client secret in Settings, on the Google tab. | Administrator: enter both on the Google tab. |
| `google_picker_not_configured` | choosing an existing spreadsheet needs the Google API key and app ID. An administrator has to enter them in Settings, on the Google tab. | Administrator: enter both on the Google tab. |
| `google_not_connected` | Google is not connected yet. Click Connect Google first. | Click **Connect Google**. |
| `bad_spreadsheet_id` | that is not a Google Sheets link or ID. | Paste the spreadsheet's whole link from the browser's address bar. |
| `microsoft_client_not_configured` | Microsoft is not set up. An administrator has to enter the Microsoft app's client ID in Settings, on the Microsoft tab. | Administrator: enter it on the Microsoft tab. |
| `bad_ms_tenant` | the Microsoft tenant must be common, organizations, consumers, a tenant ID or a domain. An administrator can correct it in Settings, on the Microsoft tab. | Correct **Tenant** on the Microsoft tab. |
| `microsoft_not_connected` | Microsoft is not connected yet. Click Connect Microsoft first. | Click **Connect Microsoft**. |
| `push_already_running` | a push for that company is already running. | Wait; the Excel for the web box shows when it has ended. |
| `groups_are_not_synced` | a consolidation group is not synced; its figures come from consolidating its companies. | Sync its member companies, then consolidate the group again (section 9). |

Other messages in the window:

| Message | What to do |
|---|---|
| yoraito-sync is not running on port 8765. | The background service stopped. Quit Yoraito Sync from the tray and start it again. |
| no answer from yoraito-sync (...). | The service did not answer in time. Try again in a minute. |
| could not read the install key from the keychain (...) | Windows Credential Manager did not answer. Sign out of Windows and in again; if it persists, ask your administrator. |
| There is no company yet. Click Connect..., or load the demo company. | Choose or add a company first. |
| That file already exists. Choose a new name; the builder never writes over a file. | Choose a new file name. |
| Could not build the workbook: <template> has no data for <company id>: <reason>. | The template does not apply to the company's system, or its data is not synced yet. See [When a template has no data for a company](#when-a-template-has-no-data-for-a-company). Choose another template, or **All templates**. |
| Could not build the workbook: No template has data for <company id> yet: <reason>. | Sync the company first, or wait for its first sync to finish. |
| Yoraito Sync cannot start: settings.json is not valid JSON at line N (<what is wrong>); fix or delete it. It is <path> | settings.json was edited by hand and has a typing error at that line, often a missing comma or quote. Fix it in Notepad, or delete the file to go back to the default settings, then start Yoraito Sync again. The command line stops with the same message. |
| Yoraito Sync is already running. Click its icon in the notification area by the clock. | A second start could not bring the running window forward. Click the round "Y" icon by the clock. |
| Could not save the settings: <field> must ... | An entry in the Settings dialog is wrong; nothing was saved. Correct the entry the message names and click **Save** again. |
| Saved. The running Yoraito Sync could not read them again (...), so quit it from the tray and start it again. | The settings are saved in settings.json, but the background service did not answer. Quit Yoraito Sync from the tray and start it again. |
| Could not build the workbook: Excel could not build the workbook: ... (other text) | Check that Excel for Windows is installed and activated, close any Excel window that is asking a question, and try again. |
| QuickBooks company ... is not connected | Connect the company again with **Connect...** > QuickBooks Online. |

### Messages in the browser after a login

| Page | Meaning and what to do |
|---|---|
| **Login link expired**: "Start the connection again from yoraito-sync." | The link was used already, is older than 10 minutes, or Yoraito Sync was restarted. Start the connection again. |
| **QuickBooks login cancelled** (or Xero, Zoho, NetSuite, Sage, Google, Microsoft): "Nothing was connected." | You cancelled or declined. Start again if you meant to connect. |
| **... login failed** with a reason | The accounting system refused the login. For QuickBooks with your own app it says "Intuit refused the login. Check the app's keys and redirect URI." Pass the reason to your administrator. If it says no app keys are saved, the administrator enters them in Settings, on the tab it names. |
| **No organisation chosen** (Xero) | Connect again and tick at least one organisation. |
| **No organisation found** (Zoho Books) | That login has no Zoho Books organisation. Sign in with another login. |
| **No business found** (Sage) | That login reaches no active business. Sign in with another login. |
| **Link expired**: "This link works once and for two minutes. To get a new one, choose Open dashboard in the menu of the Yoraito Sync tray icon, or click Choose spreadsheet... in the window again (from a source install: yoraito-sync open)." | Choose **Open dashboard** in the tray menu again, or for the file picker click **Choose spreadsheet...** again. |

### "Could not start on port 8765" or "Not reachable"

**Could not start on port 8765** comes with the message "yoraito-sync could not start on port 8765. Another program may be using it; set another port in settings.json and start again." **Not reachable** means the window lost contact with the background service.

1. Quit Yoraito Sync from the tray and start it again. That fixes **Not reachable** when the service had stopped.
2. If the port is still taken, click **Settings**, then **Open settings folder**, and set `port` in settings.json to a free number, for example 8766. Quit and start again.

After a port change:

- build your Excel workbooks again; each one points at the port it was built with;
- the administrator updates the redirect and callback addresses that contain the port: the Xero and Zoho apps, the Sage app, and a QuickBooks sandbox app. Microsoft ignores the port, and the Google and NetSuite logins do not need a change;
- if the Google Picker key has a website restriction for `http://127.0.0.1:8765/*`, the administrator changes it to the new port.

### Excel asks for credentials

Power Query's **Access Web content** window can ask how to connect to `http://127.0.0.1:8765`. Choose **Anonymous** and click **Connect**. Yoraito Sync's queries send the install key in a header, and Excel only allows that on anonymous connections.

If another type was chosen earlier, the refresh keeps failing. Open **Data > Get Data > Data Source Settings**, select the `http://127.0.0.1:8765` entry and click **Clear Permissions**. Then click **Refresh All** and choose **Anonymous** when Excel asks.

### Excel shows an error when it refreshes

| Error | What to do |
|---|---|
| yoraito-sync answered 401: install_key_required | The workbook holds a key that is not this computer's current key: it was built on another computer, or the key was rotated. Build it again, or paste the key from **Install key...** (**Copy**) into the `YoraitoKey` query. |
| yoraito-sync answered 404: no_trial_balance, no_report or no_data | The company has no data for that sheet. Sync it first; if it still fails, the template does not apply to that system (section 7). |
| Excel cannot connect to `127.0.0.1` | Yoraito Sync is not running, or runs on another port than the workbook was built for. Start it; after a port change, build the workbook again. |

### A sync failed

The Sync box says **Last sync <time>: failed.** with the error, and the tray icon turns red. **Sync log...** shows the whole error and the notes. The schedule tries again after the company's usual interval, and **Sync now** tries straight away. Common causes:

- **The login ended.** NetSuite logins last about a week, Sage logins 31 days without a sync, and any login ends if someone revokes it. Connect the company again (section 5); its history stays.
- **TallyPrime:**
  - "Nothing answered at ..." means TallyPrime is not running, or is not set to act as a server;
  - "TallyPrime could not select the company ..." means the company is not open; open it with **Company > Select**;
  - "did not answer within ... seconds" means TallyPrime was busy; try again later.
- **Zoho's daily limit:** see below.

### Xero: the general ledger was skipped

The sync log note says "Xero did not allow the Journals endpoint (Advanced tier and above); the general ledger was not pulled". Xero only lets apps on its Advanced tier and above read journals. The trial balance, reports, aging and budgets still sync, but the templates built from the ledger have no data for that company (section 7). To get the ledger, the firm's Xero app has to move to Xero's Advanced tier; then click **Full sync**.

### Zoho Books: the daily limit

When an organisation's daily allowance of API calls is used up, Zoho refuses further calls. Yoraito Sync stops the sync at the first refusal instead of retrying, and the error starts "ZohoDailyLimit: Zoho API 429". The allowance is per organisation: 1,000 calls a day on Zoho's Free plan, 2,000 on Standard, 5,000 on Professional and 10,000 on Premium and above.

- Wait until Zoho renews the allowance the next day; the schedule tries again by itself.
- Avoid clicking **Sync now** repeatedly for Zoho companies.
- If other apps also call Zoho for the same organisation, raise `zoho_sync_interval_minutes`.

### TallyPrime address refused

The window says "Yoraito Sync only connects to a TallyPrime on this computer or the office network. To allow another address, an administrator adds it to TallyPrime allowed hosts in Settings, on the Sync and TallyPrime tab (tally_allowed_hosts in settings.json)." The command line reads "'<address>' is not on this computer or the local network, so yoraito-sync will not send Tally requests to it. If TallyPrime really runs there, add the host to tally_allowed_hosts in yoraito-sync's settings.json."

- Use the TallyPrime PC's name or address on the office network.
- If TallyPrime does run on that address, for example over a VPN, an administrator adds it under **TallyPrime allowed hosts** in Settings, on the Sync and TallyPrime tab, and clicks **Save**; then connect again. No restart is needed.
- "could not find '<name>' on the network" means the PC's name did not resolve. Check the name, or use its IP address.

### Microsoft and Excel for the web

- **"This Microsoft account has a personal OneDrive"**: Microsoft's Excel API only works on OneDrive for Business and SharePoint. Click **Connect Microsoft** again and sign in with a work or school account.
- **The sign-in says the reply URL does not match (AADSTS50011)**, or **the token endpoint wants a client secret (AADSTS7000218)**: the app registration's redirect URI is wrong. The administrator fixes it as described in the [setup guide's troubleshooting](SETUP-GUIDE.md#troubleshooting).

### Google

- **The file picker says the API developer key is invalid:** the administrator checks the Picker API and the key's restrictions ([setup guide](SETUP-GUIDE.md#troubleshooting)).
- **"yoraito-sync cannot open that spreadsheet" after choosing one:** `google_app_id` must be the project number of the Google Cloud project that holds `google_client_id`. The administrator corrects **App ID** in Settings, on the Google tab; then click **Choose spreadsheet...** again.
- **A push to a pasted link fails with a Sheets API error:** Yoraito Sync did not create that spreadsheet and it was not chosen with the file picker. Choose it with **Choose spreadsheet...**.
- **An "open" link shows `{"error":"install_key_required"}`:** choose **Open dashboard** in the tray menu, then click the link again in the same browser.

### Yoraito Sync on a Mac

The app and its installer are for Windows, and building template workbooks needs Excel for Windows. On a Mac, a source installation of yoraito-sync can print the Power Query code for the trial balance, to paste into Excel: `yoraito-sync excel m --tenant ID`.

## 13. Glossary

| Term | Meaning |
|---|---|
| Accounting system | Where the books are kept: QuickBooks Online, Xero, Zoho Books, TallyPrime, NetSuite or Sage Accounting. |
| Background service | The part of Yoraito Sync that holds the logins, runs the schedule and answers Excel. It runs inside the app on `127.0.0.1`. The code and the messages call it the daemon. |
| Company | One set of books in an accounting system: a QuickBooks company, a Xero or Zoho organisation, a TallyPrime company, a NetSuite subsidiary or account, or a Sage business. The code calls it a tenant. |
| Company id | How Yoraito Sync names a company: the system's prefix and the company's id there, such as `qbo-9341453045571234`, `xero-...`, `zoho-...`, `tally-...`, `netsuite-...` or `sage-...`. The command line's `--tenant` takes it. |
| Consolidation group | Several companies combined into one set of figures, with the id `group-<name>`. |
| Credential Manager | The part of Windows that stores passwords and tokens for your Windows account. Yoraito Sync keeps its logins and install key there. |
| CTA | Currency translation adjustment: the equity account that takes the difference left by translating a member company into the group's currency. |
| Elimination | An entry that removes intercompany balances or transactions from a consolidation. |
| Full sync | A sync that pulls everything again, from the start of the previous fiscal year. |
| General ledger | Every posting, line by line. Yoraito Sync stores it by month. |
| Hosted login | The QuickBooks login through Yoraito's own Intuit app, as opposed to your firm's own app ("byo"). |
| Incremental sync | A sync that pulls only what changed, plus the current and the previous month. |
| Install key | The random key that every request to Yoraito Sync must carry. Each workbook holds a copy. |
| Key column | The column in every template sheet holding the account, customer or vendor id, for lookups that survive rows moving. |
| MCP | Model Context Protocol: the way AI assistants such as Claude Desktop or Cursor use Yoraito Sync's tools. |
| Power Query | The part of Excel that fetches data; the template workbooks use it to read from Yoraito Sync. |
| Refresh All | The Excel command on the Data tab that reruns every query in a workbook. |
| Relay page | A static https web page that passes a login back to Yoraito Sync on your computer, for systems that only return logins to https addresses (NetSuite, and production QuickBooks with your own app). |
| Snapshot | One stored copy of one piece of a company's data as of one sync, such as a month of ledger or a trial balance. Earlier snapshots are kept. |
| Source reference | Where a row came from in the accounting system, such as a QuickBooks transaction or a Xero journal line. |
| Standard chart | The chart of accounts a consolidation group maps every member's accounts to. |
| Sync | Copying the latest data from the accounting system into Yoraito Sync. |
| Template | A ready-made report sheet that refreshes from Yoraito Sync. |
| Tray | The notification area by the clock, where the Yoraito Sync icon sits. |
| Trial balance | Every account's debit and credit balance at a date. |
