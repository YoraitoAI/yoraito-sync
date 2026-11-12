# Demo video shot list

A 4 to 5 minute screen recording that shows connect, sync, Excel with drill-down, and an AI question. Record on Windows at 1920×1080 with Excel installed.

## Before recording

- **Fresh data folder:** set `YORAITO_HOME` to a new folder, so no test companies show up.
- **Data:**
  - **Sandbox company:** use a QuickBooks sandbox company with a few months of data, already set up with `qbo set-app` in sandbox mode.
  - **Or the demo company:** use `yoraito-sync demo load` and skip shot 2.
- **Close notifications.** Hide the taskbar clock if the date matters.
- **Workbook:** build it once beforehand to check Excel is set up; the shot rebuilds it.

## Shots

| # | Length | On screen | Say |
|---|---|---|---|
| 1 | 0:20 | The Windows app opening; the tray icon | "yoraito-sync keeps a copy of your books on your own computer and feeds Excel and Google Sheets. Nothing goes through our servers." |
| 2 | 0:40 | Connect... → QuickBooks Online → Intuit login → pick the company → back in the app, the company in the list, first sync running | "Connect once. The first sync starts straight away and then runs every hour." |
| 3 | 0:30 | `sync status` or the app's status: last sync, what changed | "Each sync is kept as a snapshot, so you can see what changed since yesterday." |
| 4 | 0:50 | Generate workbook → All templates → open it: trial balance, P&L by month, balance sheet, aging | "Twenty-two templates. They're ordinary Excel tables with a Key column, so XLOOKUP and SUMIFS keep working when the books change." |
| 5 | 0:30 | Change something in QuickBooks (a small bill) → Sync now → Excel Data → Refresh All → the number changes | "Refresh pulls the latest sync from this computer. No export, no copy-paste." |
| 6 | 0:40 | Google Sheets push → the sheet → click an "open" link on a trial balance line → the page with its snapshot and source | "Every figure says where it came from and when it was pulled." |
| 7 | 0:40 | Claude Desktop with the MCP server: "Why did rent go up in October?" → answer with figures, then "show me the ledger lines" (lineage) | "AI clients can read and explain the books and trace a figure to its ledger lines. The numbers come from yoraito-sync, not the model, and every call is logged." |
| 8 | 0:15 | The app again | "Your books, on your computer, in the tools you already use." |

## After recording

- Cut the waiting time during syncs and logins.
- Blur the company name if it is a real client.
- Record with Recordly. Add narration from the "Say" column, recorded or generated with VoiceStudio.
