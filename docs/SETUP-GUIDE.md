# Yoraito Sync — Setup Guide for Accountants

## What is Yoraito Sync?

Yoraito Sync connects your QuickBooks Online or Xero account to Excel and Google Sheets. It pulls your financial data into spreadsheets that refresh automatically — no more manual exports, no more copy-paste.

## Installation (Windows)

1. Download `yoraito-sync-setup.exe` from [yoraito.ai/download](https://yoraito.ai/download)
2. Double-click the installer
3. Click "Next" → "Next" → "Install"
4. Yoraito Sync will open automatically
5. A shortcut will appear on your desktop and in the Start Menu

## First-Time Setup

### Step 1: Connect to QuickBooks

1. Open Yoraito Sync
2. Click **"Connect to QuickBooks"**
3. Your browser will open to the Intuit login page
4. Log in with your QuickBooks credentials
5. Click "Authorize" to allow Yoraito Sync to read your data
6. You'll see "Connected!" in the app

### Step 2: Generate Reports

1. Click **"Generate Excel Workbook"**
2. Choose where to save the file (e.g., Desktop)
3. Select which reports you want (or choose "All")
4. Click "Save"
5. The workbook will open in Excel

### Step 3: Refresh Data

1. Open the workbook in Excel
2. Click **"Refresh All"** in the Data tab
3. Your data updates with the latest from QuickBooks
4. Click any cell to see the drill-down (source transaction)

### Step 4: Schedule Automatic Syncs

1. Open Yoraito Sync
2. Click **"Settings"**
3. Set sync schedule: Every hour / 6 hours / Daily
4. Click "Save"
5. Yoraito Sync will sync in the background

## Troubleshooting

### "Connection failed"
- Make sure you have internet access
- Check that QuickBooks Online is accessible
- Try reconnecting: Settings → Disconnect → Connect

### "No data in Excel"
- Make sure the daemon is running (check the tray icon)
- Click "Refresh All" in Excel
- Check the sync status in Yoraito Sync

### "Wrong key" error in Excel
- The per-install key may have changed
- Run `yoraito-sync key show` in terminal, or
- Regenerate the workbook: Yoraito Sync → Generate Excel Workbook

## FAQ

**Q: Is my data safe?**
A: Yes. All data stays on your computer. Nothing is sent to the cloud. Yoraito Sync reads from QuickBooks and stores locally in Parquet files.

**Q: Do I need an Intuit developer account?**
A: No. Yoraito Sync uses its own Intuit app. You just log in with your QuickBooks credentials.

**Q: Can I use it with Google Sheets?**
A: Yes. Click "Push to Google Sheets" and enter your spreadsheet ID.

**Q: Is it free?**
A: Yes. Yoraito Sync is free and open source (MIT license). No subscription, no per-user fees.

**Q: Does it work on Mac?**
A: The core works on Mac, but the Excel integration is currently optimized for Windows Excel. Mac support is coming soon.

## Support
- GitHub Issues: https://github.com/YoraitoAI/yoraito-sync/issues
- Documentation: https://yoraito.ai/docs/sync
