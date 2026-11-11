Yoraito Sync
============

What it does
------------
Yoraito Sync copies your QuickBooks Online books to this computer and keeps
them up to date. Excel reads them through Power Query: Yoraito Sync builds
template workbooks (trial balance, P&L, balance sheet, aging and more) whose
queries refresh from the copy on this computer. It can also write the latest
trial balance to a Google Sheets spreadsheet, and the trial balance and template
tables to a workbook in OneDrive for Excel for the web (from a command prompt:
yoraito-sync microsoft connect, then yoraito-sync excel-online push).

Starting it
-----------
Open "Yoraito Sync" from the Start menu or the desktop shortcut. If you chose
"Start Yoraito Sync when I sign in to Windows" during setup, it starts by
itself. The window shows your companies and these actions:

  Connect QuickBooks    opens the Intuit login in your browser
  Load demo company     sample data, to try it without QuickBooks
  Sync now              pulls the latest data for the chosen company
  Generate workbook     builds an Excel workbook for the chosen company
                        (needs Excel for Windows)
  Push to Google Sheets writes the trial balance to a spreadsheet
                        (Connect Google first)

Closing the window keeps Yoraito Sync running in the tray (the round "Y" icon
by the clock), where it syncs every connected company on a schedule. Right-click
the tray icon to sync, open the window again, or quit. Excel can only refresh
while Yoraito Sync is running.

Where your data lives
---------------------
  %USERPROFILE%\.yoraito\storage          the copied ledger, with its history
  %USERPROFILE%\.yoraito\sync             settings.json, connections, sync log
  Windows Credential Manager ("yoraito")  logins and this install's key

Your books are not sent to Yoraito. With the hosted QuickBooks login, the login
and its token refreshes pass through Yoraito's exchange; the accounting data
does not. Data leaves this computer only when you push it to Google Sheets
or to your OneDrive.

Uninstalling keeps these folders and the saved logins. To remove the data,
delete %USERPROFILE%\.yoraito. To remove the logins, open Credential Manager,
choose Windows Credentials, and remove each entry named "yoraito" or ending in
"@yoraito". Other Yoraito tools share the folder and the entries.

Settings
--------
Click Settings in the window to open the folder with settings.json. Restart
Yoraito Sync after editing it. Common settings:

  port                    the local port Excel reads from (8765)
  sync_interval_minutes   how often to check which companies are due (60;
                          0 turns the schedule off for every company)
  qbo_mode                "hosted", "byo", or empty to pick whichever is set up
  qbo_environment         "production", or "sandbox" for an Intuit test company
  google_client_id        needed for Google Sheets
  google_client_secret
  google_api_key          needed to choose an existing Google Sheet
  google_app_id           (Google Picker; see the setup guide)
  ms_client_id            needed for Excel for the web
  ms_tenant               "common", "organizations" or your tenant id
