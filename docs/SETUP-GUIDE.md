# Yoraito Sync: setup guide for accountants

## What it does

Yoraito Sync copies your QuickBooks Online books to your computer and keeps them up to date. Excel reads them through Power Query template workbooks that refresh from that copy, so there are no exports to download and paste. It can also write the latest trial balance to a Google Sheets spreadsheet, and the trial balance and template tables to a workbook in OneDrive for Excel for the web.

## Install (Windows)

1. Run `yoraito-sync-setup.exe`. It installs for your Windows user only, so it does not ask for admin rights.
2. Choose whether you want a desktop shortcut, and whether Yoraito Sync should start when you sign in to Windows.
3. Leave "Launch Yoraito Sync" ticked and click Finish. The Yoraito Sync window opens; the top right says "Running".

From then on, open it from the Start menu or the desktop shortcut.

## First steps

### Try it with the demo company

Click **Load demo company**. A company called `demo` appears in the Company list, with a small set of sample books. Everything below works with it, except syncing.

### Connect QuickBooks

1. Click **Connect QuickBooks**. Your browser opens the Intuit login.
2. Sign in and choose the company to connect.
3. The browser says the company is connected. The first sync starts by itself, and the company appears in the Company list within a minute.

The login uses the method in `settings.json` (see Settings below). With the hosted login, which Yoraito sets up, you only need your QuickBooks sign-in. Without it you need your own Intuit developer app, which is set up from the command line (`yoraito-sync qbo set-app`); ask whoever installed Yoraito Sync for you.

### Connect Xero, Zoho Books, TallyPrime, NetSuite or Sage Accounting

The window has no buttons for these yet; connect them from a command prompt while Yoraito Sync is running:

- Xero: set `xero_client_id` in `settings.json`, then run `yoraito-sync xero connect` and tick the organisations to connect.
- Zoho Books: run `yoraito-sync zoho set-app` once to save the Zoho app's client id and secret in the keychain, then `yoraito-sync zoho connect`. Every Zoho Books organisation of that login is connected.
- TallyPrime: with TallyPrime running and the company open, run `yoraito-sync tally connect --company "Company Name"` (add `--host` for a TallyPrime on another PC in the office).
- NetSuite: host the relay page and run `yoraito-sync netsuite set-app` once, then `yoraito-sync netsuite connect --account ID`. Each subsidiary is connected as its own company.
- Sage Accounting: run `yoraito-sync sage set-app` once, then `yoraito-sync sage connect`. Every business of that login is connected.

[Connecting accounting systems](connect.md) has the one-time setup for each.

Connected organisations appear in the Company list like QuickBooks companies.

### Build an Excel workbook

1. Pick the company, and either **All templates** or one template (trial balance, P&L by month, balance sheet, AR and AP aging, and others).
2. Click **Generate workbook** and choose where to save it. Excel builds the workbook in the background; this can take a minute.
3. Open it when asked, or later with **Open workbook**.

This needs Excel for Windows. To get the latest numbers into a workbook later, click **Refresh All** on Excel's Data tab while Yoraito Sync is running.

Not every company has data for every template: only QuickBooks Online has a statement of cash flows, only QuickBooks Online and Xero have budgets, and Xero has no aging detail ([Excel templates](templates.md#when-a-company-has-no-data-for-a-template) has the full list). With **All templates**, the workbook gets every template the company has data for, and Yoraito Sync names the ones it left out and why. Choosing one template the company has no data for gives a message with the reason, before Excel starts.

### Push to Google Sheets

1. Click **Connect Google** once and sign in. Yoraito Sync can only open spreadsheets it created or that you chose for it (below), not the rest of your Drive.
2. Pick the company and click **Push to Google Sheets**.
3. Leave the box empty to update the spreadsheet chosen for that company (or create a new one if none was chosen), or paste the link of one Yoraito Sync created before to update it.

Google needs a client ID in `settings.json` first (`google_client_id` and `google_client_secret`).

#### Write into a spreadsheet you already have

To put the trial balance into an existing spreadsheet, such as a board pack, choose it once with Google's own file picker:

1. With Yoraito Sync running, run `yoraito-sync sheets pick --tenant <company id>` from a command prompt (the company id is the one in the Company list, for example `qbo-9341453045571234`).
2. Your browser opens a Yoraito Sync page, then Google's "choose a file" window. Pick the spreadsheet.
3. The page says which spreadsheet it saved. From then on, **Push to Google Sheets** with an empty box writes into it: a tab called **Trial Balance** is added or rewritten; other tabs are left alone.

Choosing a spreadsheet this way is what gives Yoraito Sync access to it, and only to it. This needs `google_api_key` and `google_app_id` in `settings.json`; see [Setting up Google and Microsoft](#setting-up-google-and-microsoft-for-whoever-installs-yoraito-sync).

### Push to Excel for the web

Excel for the web cannot refresh from Yoraito Sync on your computer, so Yoraito Sync writes the numbers into a workbook in your OneDrive instead. The window has no buttons for this yet; use a command prompt while Yoraito Sync is running:

1. `yoraito-sync microsoft connect` opens the Microsoft sign-in. Sign in with your **work or school** account and accept the permissions (your own files and your profile). Microsoft's Excel API does not work on personal OneDrive accounts (Outlook.com, Hotmail), so those are refused with a message saying so.
2. `yoraito-sync excel-online push --tenant <company id>` writes the latest trial balance. Add template ids to write their tables too, each on its own sheet: `--tables pnl-monthly ar-aging ap-aging`, or `--tables all` for every template (see `yoraito-sync excel templates`).
3. It prints the workbook's link. The workbook is `Yoraito\<company name> (<company id>).xlsx` in your OneDrive.

Each sheet has a title, a **Last pushed** line with the date and time (UTC), a bold header row and a **Key** column (the account, customer or vendor id), as in the desktop templates. A push clears and rewrites only its own sheets, so formulas and notes on other sheets stay; the values are plain numbers and text, never formulas. Moving or renaming the workbook in OneDrive is fine; the next push finds it again.

`yoraito-sync excel-online status --tenant <company id>` shows whether a push is running and how the last one went. Pushes run only when you ask for them; there is no schedule yet.

### Syncing

Each connected company syncs every 60 minutes by default while Yoraito Sync is running. **Sync now** syncs the chosen company straight away. The Sync box shows when the last sync finished and whether it worked.

Closing the window keeps Yoraito Sync running in the tray (the round "Y" icon by the clock). Right-click the tray icon to sync every company, open the window, open the dashboard in your browser, or quit. Excel can only refresh while Yoraito Sync is running.

## Settings

Click **Settings** to open the folder with `settings.json`, then restart Yoraito Sync after editing it.

| Setting | Default | What it does |
|---|---|---|
| `port` | 8765 | The local port Excel and the browser use |
| `sync_interval_minutes` | 60 | How often Yoraito Sync checks which companies are due, and the interval for QuickBooks companies; 0 turns the schedule off for every company. Other systems have their own intervals (`xero_sync_interval_minutes` and so on), which can make them sync less often than this, never more often |
| `qbo_mode` | empty | `hosted`, `byo` (your own Intuit app), or empty for whichever is set up |
| `qbo_environment` | `production` | `sandbox` connects an Intuit developer sandbox company |
| `google_client_id`, `google_client_secret` | empty | Needed for Google Sheets |
| `google_api_key`, `google_app_id` | empty | Needed to choose an existing Google Sheet (Google Picker) |
| `ms_client_id` | empty | Needed for Excel for the web: the Microsoft app's client id |
| `ms_tenant` | `common` | Who may sign in to Microsoft: `common`, `organizations`, or your organisation's tenant id |

`settings.json` holds no tokens or passwords. It does hold `google_client_secret` and `google_api_key`. Google treats a desktop app's client secret as not confidential (every copy of a desktop app carries it), and the API key is a browser key restricted to the Google Picker API. The other app secrets and every login are in Windows Credential Manager.

## Setting up Google and Microsoft (for whoever installs Yoraito Sync)

These are one-time steps in Google's and Microsoft's developer consoles. Each gives values to put in `settings.json`; restart Yoraito Sync after editing it.

### Microsoft: an app registration for Excel for the web

1. Sign in to the Microsoft Entra admin center (https://entra.microsoft.com) and open **Entra ID > App registrations > New registration**.
2. Name it, for example "Yoraito Sync". Under **Supported account types** choose **Accounts in any organizational directory** (or **this organizational directory only** for one firm). Personal Microsoft accounts are no use here: Microsoft's Excel API only works on OneDrive for Business and SharePoint.
3. Leave the redirect URI empty on this page and click **Register**.
4. Open **Authentication > Add a platform > Mobile and desktop applications** and add the custom redirect URI `http://localhost/oauth/microsoft/callback`. Microsoft ignores the port of a `localhost` redirect URI, so this one entry works whatever `port` Yoraito Sync uses. Do not add it under **Web**: a Web redirect needs a client secret, and Yoraito Sync has none.
5. Open **API permissions > Add a permission > Microsoft Graph > Delegated permissions** and add `Files.ReadWrite` and `offline_access` (`User.Read` is there already). None of them needs admin consent, but some organisations block users from consenting to apps; there an administrator clicks **Grant admin consent**.
6. Do not create a client secret or certificate. Yoraito Sync signs in as a public client with PKCE.
7. Copy the **Application (client) ID** from **Overview** into `ms_client_id`. With **this organizational directory only**, also copy the **Directory (tenant) ID** into `ms_tenant`; a single-tenant app cannot use `common`. For a multitenant app, `ms_tenant` can stay `common`, or be `organizations` so the sign-in page does not offer personal accounts.

Microsoft's refresh tokens last 90 days and renew each time Yoraito Sync uses them. A password change or a revoked session ends them early; then run `yoraito-sync microsoft connect` again.

### Google: the Picker, to choose an existing sheet

Use the same Google Cloud project as the OAuth client in `google_client_id`. Files chosen in the Picker are shared with that project's app, which is how Yoraito Sync can then open them.

1. In the Google Cloud console, open **APIs & Services > Library** and enable the **Google Picker API** (the **Google Sheets API** is needed for pushing, if it is not enabled already).
2. Open **APIs & Services > Credentials > Create credentials > API key**. Edit the key: under **API restrictions** choose **Restrict key** and tick only **Google Picker API**. If you also add **Website restrictions**, list both `http://127.0.0.1:8765/*` (with your `port`) and `https://docs.google.com/*`; Google's Picker runs in a frame on docs.google.com and refuses the key without it.
3. Put the key in `google_api_key`. This kind of key is meant to be used in the browser; the restrictions above are what limit it.
4. Find the **Project number** (the project's **Dashboard**, or **IAM & Admin > Settings**) and put it in `google_app_id`. It is the number, not the project id.

## Where your data lives

- `%USERPROFILE%\.yoraito\storage`: the copied books, with every earlier version
- `%USERPROFILE%\.yoraito\sync`: `settings.json`, the connected companies, the sync log, the spreadsheet chosen for each company (`sheet_targets.json`) and each company's OneDrive workbook and last push (`excel_online.json`)
- Windows Credential Manager, entries named `yoraito` or ending in `@yoraito`: the logins to your accounting systems, Google and Microsoft, the app secrets your administrator saved, and this install's key

Your books are not sent to Yoraito. With the hosted QuickBooks login, the login and its token refreshes pass through Yoraito's exchange (it lives in the yoraito-core repository); the accounting data does not. Data leaves your computer only when you push it to Google Sheets or to your OneDrive. Uninstalling keeps the folders above and the Credential Manager entries. To remove the data, delete `%USERPROFILE%\.yoraito`. To remove the saved logins, open Credential Manager (search for it in the Start menu), choose **Windows Credentials**, and remove each entry named `yoraito` or ending in `@yoraito`. Other Yoraito tools use the same folder and entries, which is why the uninstaller leaves them.

## Troubleshooting

**The window says "Not reachable" or "Could not start on port 8765"**
Another program is using the port. Set a different `port` in `settings.json` and start Yoraito Sync again. Workbooks built before the change still point at the old port, so build them again.

**Yoraito Sync says "settings.json is not valid JSON at line N"**
The file was edited by hand and has a typing error at that line, often a missing comma or quote. Fix it in Notepad, or delete the file to go back to the default settings, then start Yoraito Sync again.

**"That company is not connected"** when you click Sync now
The demo company is sample data with nothing behind it to sync from.

**Excel shows an error when it refreshes**
Check that Yoraito Sync is running (the tray icon). If the install key was rotated (`yoraito-sync key rotate`), build the workbook again: each workbook holds the key it was built with.

**The Microsoft sign-in says the reply URL does not match (AADSTS50011)**
The app registration needs `http://localhost/oauth/microsoft/callback` under **Mobile and desktop applications** (see the Microsoft steps above), spelled exactly so.

**The Microsoft sign-in works but Yoraito Sync says the token endpoint wants a client secret (AADSTS7000218)**
The redirect URI was added under **Web**. Remove it there and add it under **Mobile and desktop applications**.

**"This Microsoft account has a personal OneDrive"**
Microsoft's Excel API only works on OneDrive for Business and SharePoint. Run `yoraito-sync microsoft connect` again and sign in with a work or school account.

**Google's file picker says the API developer key is invalid**
Check that the Google Picker API is enabled, that the key's API restriction includes it, and, if the key has website restrictions, that both `http://127.0.0.1:<port>/*` and `https://docs.google.com/*` are listed.

**"yoraito-sync cannot open that spreadsheet" after choosing one**
`google_app_id` must be the project number of the project that holds `google_client_id`. Fix it, restart Yoraito Sync and choose the sheet again.

**Does it work on a Mac?**
The installer is for Windows, and building template workbooks needs Excel for Windows. On a Mac, a source install of yoraito-sync can print the Power Query code to paste into Excel (`yoraito-sync excel m`).

## Support

GitHub issues: https://github.com/YoraitoAI/yoraito-sync/issues
