# Excel templates

Ready-made report sheets that refresh from yoraito-sync on your computer. Each sheet is one Power Query table in the report's own layout; Data, then Refresh All, updates every sheet, and the workbook also refreshes when it is opened.

## First batch

| Template id | Sheet | What it shows |
|---|---|---|
| `trial-balance` | Trial Balance | Every account's debit, credit and net at the last sync's as-of date |
| `pnl-monthly` | P&L by Month | Income and expenses by month with a total column, in QuickBooks' layout |
| `balance-sheet` | Balance Sheet | Assets, liabilities and equity at each month end |
| `ar-aging` | AR Aging | What each customer owes: current, 1-30, 31-60, 61-90, over 90 days |
| `ap-aging` | AP Aging | What is owed to each vendor, by age |

![P&L by month](templates/P-L-by-Month.png)

More sheets: [trial balance](templates/Trial-Balance.png), [balance sheet](templates/Balance-Sheet.png), [AR aging](templates/AR-Aging.png), [AP aging](templates/AP-Aging.png). These pictures are the demo company (`yoraito-sync demo load`).

## Build a workbook

On Windows with Excel installed, and yoraito-sync running:

```bash
yoraito-sync excel templates
yoraito-sync excel template --tenant qbo-<realm id> --out Reports.xlsx
yoraito-sync excel template --tenant qbo-<realm id> --template pnl-monthly --template ar-aging --out PnL-and-AR.xlsx
```

The builder drives Excel itself, so the saved file is one Excel wrote. The per-install key is passed to it in an environment variable, never on the command line.

On a Mac, or without the builder, `yoraito-sync excel m --tenant <id>` prints the queries to paste into Power Query's Advanced Editor.

## Using the sheets in your own work

Rows move when QuickBooks gains or loses an account, customer or vendor, so do not point formulas at cell positions. Every row has a **Key** column (the QuickBooks id); look values up by it:

```
=XLOOKUP("35", TrialBalance[Key], TrialBalance[Debit])
=SUMIFS(ProfitAndLossByMonth[Oct 2026], ProfitAndLossByMonth[Key], "1")
```

Total and heading rows have no key; find them by their `Line` text (for example `Net Income`).

## Queries in each workbook

| Query | Holds |
|---|---|
| `YoraitoKey` | The per-install key. If a refresh says the credentials are invalid, paste the output of `yoraito-sync key show` here. |
| `YoraitoTenant` | The company (`qbo-<realm id>`). Change it to point the workbook at another connected company. |
| one per sheet | Reads `http://127.0.0.1:8765/api/v1/tenants/<tenant>/reports/<report>/table` (or `/trial-balance`) with the key in a header. |

## How a sheet is shaped

The daemon turns a stored QuickBooks report (`report_cells`) back into its layout: section headings, lines indented by level, totals at their section's level, one column per period or aging bucket. Hidden helper columns `Section` and `Kind` (`header`, `data`, `summary`) drive the bold headings and totals.

## Still to come

The other five of the first ten: P&L by quarter with prior year, cash flow, budget versus actual, revenue by customer, expense by vendor. The data they need (cash flow report, budgets, general ledger with customers and vendors) is already pulled.
