# Yoraito Sync: setup guide for accountants

## What it does

Yoraito Sync copies your QuickBooks Online books to your computer and keeps them up to date. Excel reads them through Power Query template workbooks that refresh from that copy, so there are no exports to download and paste. It can also write the latest trial balance to a Google Sheets spreadsheet.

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

### Connect Xero or Zoho Books

The window has no buttons for these yet; connect them from a command prompt while Yoraito Sync is running:

- Xero: set `xero_client_id` in `settings.json`, then run `yoraito-sync xero connect` and tick the organisations to connect.
- Zoho Books: run `yoraito-sync zoho set-app` once to save the Zoho app's client id and secret in the keychain, then `yoraito-sync zoho connect`. Every Zoho Books organisation of that login is connected.

Connected organisations appear in the Company list like QuickBooks companies.

### Build an Excel workbook

1. Pick the company, and either **All templates** or one template (trial balance, P&L by month, balance sheet, AR and AP aging, and others).
2. Click **Generate workbook** and choose where to save it. Excel builds the workbook in the background; this can take a minute.
3. Open it when asked, or later with **Open workbook**.

This needs Excel for Windows. To get the latest numbers into a workbook later, click **Refresh All** on Excel's Data tab while Yoraito Sync is running.

### Push to Google Sheets

1. Click **Connect Google** once and sign in. Yoraito Sync can only open spreadsheets it created, not the rest of your Drive.
2. Pick the company and click **Push to Google Sheets**.
3. Leave the box empty to create a new spreadsheet, or paste the link of one Yoraito Sync created before to update it.

Google needs a client ID in `settings.json` first (`google_client_id` and `google_client_secret`).

### Syncing

Each connected company syncs every 60 minutes by default while Yoraito Sync is running. **Sync now** syncs the chosen company straight away. The Sync box shows when the last sync finished and whether it worked.

Closing the window keeps Yoraito Sync running in the tray (the round "Y" icon by the clock). Right-click the tray icon to sync every company, open the window, open the dashboard in your browser, or quit. Excel can only refresh while Yoraito Sync is running.

## Settings

Click **Settings** to open the folder with `settings.json`, then restart Yoraito Sync after editing it.

| Setting | Default | What it does |
|---|---|---|
| `port` | 8765 | The local port Excel and the browser use |
| `sync_interval_minutes` | 60 | How often each company syncs; 0 turns the schedule off |
| `qbo_mode` | empty | `hosted`, `byo` (your own Intuit app), or empty for whichever is set up |
| `qbo_environment` | `production` | `sandbox` connects an Intuit developer sandbox company |
| `google_client_id`, `google_client_secret` | empty | Needed for Google Sheets |

## Where your data lives

- `%USERPROFILE%\.yoraito\storage`: the copied books, with every earlier version
- `%USERPROFILE%\.yoraito\sync`: `settings.json`, the connected companies and the sync log
- Windows Credential Manager, under "yoraito": the QuickBooks and Google logins, and this install's key

Your books are not sent to Yoraito. With the hosted QuickBooks login, the login and its token refreshes pass through Yoraito's exchange (it lives in the yoraito-core repository); the accounting data does not. Data leaves your computer only when you push it to Google Sheets. Uninstalling keeps the folders above; delete `%USERPROFILE%\.yoraito` to remove the data.

## Troubleshooting

**The window says "Not reachable" or "Could not start on port 8765"**
Another program is using the port. Set a different `port` in `settings.json` and start Yoraito Sync again. Workbooks built before the change still point at the old port, so build them again.

**"That company is not connected"** when you click Sync now
The demo company is sample data with nothing behind it to sync from.

**Excel shows an error when it refreshes**
Check that Yoraito Sync is running (the tray icon). If the install key was rotated (`yoraito-sync key rotate`), build the workbook again: each workbook holds the key it was built with.

**Does it work on a Mac?**
The installer is for Windows, and building template workbooks needs Excel for Windows. On a Mac, a source install of yoraito-sync can print the Power Query code to paste into Excel (`yoraito-sync excel m`).

## Support

GitHub issues: https://github.com/YoraitoAI/yoraito-sync/issues
