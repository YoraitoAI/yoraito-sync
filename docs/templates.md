# Excel templates

Ready-made report sheets that refresh from yoraito-sync on your computer. Each sheet is one Power Query table; Data, then Refresh All, updates every sheet, and the workbook also refreshes when it is opened.

## The templates

| Template id | Sheet | What it shows | Built from |
|---|---|---|---|
| `trial-balance` | Trial Balance | Every account's debit, credit and net at the last sync's as-of date | trial balance |
| `pnl-monthly` | P&L by Month | Income and expenses by month with a total column, in the accounting system's layout | P&L report |
| `balance-sheet` | Balance Sheet | Assets, liabilities and equity at each month end | balance sheet report |
| `ar-aging` | AR Aging | What each customer owes: current, 1-30, 31-60, 61-90, over 90 days | AR aging report |
| `ap-aging` | AP Aging | What is owed to each vendor, by age | AP aging report |
| `pnl-quarterly` | P&L by Quarter | This fiscal year's quarters so far, the same months last year, year to date and the change | general ledger |
| `cash-flow` | Cash Flow | Operating, investing and financing cash flows by month | cash flow report |
| `budget-vs-actual` | Budget vs Actual | This fiscal year's budget against the books: year to date, over or under, % of budget, full-year budget | budget + general ledger |
| `revenue-by-customer` | Revenue by Customer | Revenue per customer for the last twelve months, largest first | general ledger |
| `expense-by-vendor` | Expense by Vendor | Expenses per vendor for the last twelve months, largest first | general ledger |
| `gross-margin` | Gross Margin | Revenue, cost of goods sold, gross profit and gross margin % for each month of the fiscal year to date | general ledger |
| `expense-by-account` | Expense by Account | Expenses per account for the last twelve months, largest first, with each one's share of the total | general ledger |
| `current-quick-ratio` | Current Quick Ratio | Current assets, cash, receivables, current liabilities, the current ratio and the quick ratio | trial balance |
| `general-ledger` | General Ledger | Every ledger line for the fiscal year to date, by account and date | general ledger |
| `ar-aging-detail` | AR Aging Detail | Each open invoice by age, with its customer, due date and open balance (QuickBooks Online, Zoho Books, TallyPrime, NetSuite and Sage Accounting; Xero is computed from its open invoices) | AR aging detail report |
| `ap-aging-detail` | AP Aging Detail | Each unpaid bill by age, with its vendor, due date and open balance (QuickBooks Online, Zoho Books, TallyPrime, NetSuite and Sage Accounting; Xero is computed from its open bills) | AP aging detail report |
| `cash-flow-quarterly` | Cash Flow Quarterly | Operating, investing and financing cash flows by fiscal quarter | cash flow report |
| `net-income-by-month` | Net Income by Month | Revenue, expenses and net income for every month of the fiscal year to date | general ledger |
| `operating-margin` | Operating Margin | Revenue, operating expenses, operating income and operating margin % by month | general ledger |
| `working-capital` | Working Capital | Current assets less current liabilities, account by account | trial balance |
| `dso-dpo` | DSO and DPO | Days sales outstanding and days payable outstanding for the fiscal year to date | trial balance + general ledger |
| `budget-vs-actual-monthly` | Budget vs Actual Monthly | Budget, actual and variance for revenue, expenses and net income, by month, year to date and full-year budget | budget + general ledger |
| `transaction-list` | Transactions | Every invoice, bill, payment, credit note, order and journal for the fiscal year to date | transaction headers |
| `cash-movement` | Cash Movement | Cash and bank receipts, payments and month-end balances, then each account's latest balance | general ledger + trial balance |
| `segment-pnl` | Segment P&L | Revenue, expenses and net income by class, department and location | general ledger |

The ones built from the general ledger use the normalized ledger every connector writes, so they look the same whether the books are in QuickBooks, Xero or another system. They run through the **last complete month** (on 9 November: through 31 October), so a few days of this month are never compared with a whole month last year or a whole month of budget. Revenue is credits minus debits and expenses debits minus credits, so both read as positive numbers.

Gross margin finds cost of goods sold by account type (QuickBooks `Cost of Goods Sold`, Xero `DIRECTCOSTS`, Zoho `cost_of_goods_sold`, NetSuite `COGS`, Sage `DIRECT_EXPENSES`), never by account name, and leaves other income out of revenue, as the P&L's Gross Profit line does.

The current and quick ratio comes from the latest trial balance, not from adding up the ledger, which starts partway through a company's history. Current assets are bank, receivable and other current asset accounts; current liabilities are payable, credit card and other current liability accounts, each system by its own account types (TallyPrime by the predefined group each ledger sits under). Liabilities count as credits minus debits, so they are positive. The quick ratio is (cash + receivables) / current liabilities. Xero and Sage Accounting have no receivables or payables account type, so their receivables and payables are the totals of the aged reports.

Operating margin leaves other income out of revenue and other expense out of expenses (by account type), so it differs from the net margin whenever a company has either.

Working capital and DSO/DPO take their balances from the same trial balance as the ratios. DSO is receivables / (revenue for the fiscal year to date / days in that period); DPO is payables / (cost of goods sold for the period / days). A company with no cost of goods sold in the period gets all its expenses as the cost base, and the row says so. Xero's payables, like its receivables, are the total of its aging report.

Budget versus actual by month sorts each budget line into revenue or expenses by its account's classification, the same way the year-to-date budget sheet does, and keeps the full-year budget in a column of its own, so it is never set against year-to-date actuals.

Cash flow by quarter adds each quarter's months together, except cash at the beginning of the period (the quarter's first month) and cash at the end (its last month), which are balances.

![P&L by month](templates/P-L-by-Month.png)

![P&L by quarter against last year](templates/P-L-by-Quarter.png)

![Budget versus actual](templates/Budget-vs-Actual.png)

More sheets: [trial balance](templates/Trial-Balance.png), [balance sheet](templates/Balance-Sheet.png), [cash flow](templates/Cash-Flow.png), [AR aging](templates/AR-Aging.png), [AP aging](templates/AP-Aging.png), [revenue by customer](templates/Revenue-by-Customer.png), [expense by vendor](templates/Expense-by-Vendor.png). These pictures are the demo company (**Load demo company** in the window, or `yoraito-sync demo load`), built and refreshed in Excel.

## Build a workbook

On Windows with Excel installed: in the Yoraito Sync window, choose the company, then **All templates** or one template in the Excel box, and click **Generate workbook** ([setup guide](SETUP-GUIDE.md#build-an-excel-workbook)).

From a source install, with yoraito-sync running, the command line can build any set of templates:

```bash
yoraito-sync excel templates
yoraito-sync excel template --tenant qbo-<realm id> --out Reports.xlsx
yoraito-sync excel template --tenant qbo-<realm id> --template budget-vs-actual --template ar-aging --out Budget-and-AR.xlsx
```

Without `--template`, the workbook gets every template the company has data for, and the command lists the others with the reason (see below). A `--template` the company has no data for is refused before Excel starts. The builder drives Excel itself, so the saved file is one Excel wrote. The per-install key is passed to it in an environment variable, never on the command line.

### When a company has no data for a template

Not every system provides every report, so not every company has data for every template. A workbook of all templates (the window's **All templates**, `excel template` without `--template`, or the MCP `sync_export`) is built from the templates that have data; the others are listed with the reason, for example "Statement of cash flows (Xero does not provide a statement of cash flows)". Asking for one template without data is refused with the same reason, before Excel starts. `GET /api/v1/excel/templates?tenant=<id>` answers `available` and `reason` for each template.

| Templates | Need | Systems that have it |
|---|---|---|
| Statement of cash flows, Cash flow by quarter | the cash flow report | QuickBooks Online |
| Budget versus actual, Budget vs. actual by month | a budget covering the current fiscal year | QuickBooks Online, Xero, NetSuite |
| AR aging detail, AP aging detail | the aging detail reports | QuickBooks Online, Zoho Books, TallyPrime, NetSuite, Sage Accounting; Xero is computed from its open invoices and bills |
| Current and quick ratio, Working capital | a trial balance with account types yoraito-sync can sort into current and non-current | QuickBooks Online, Xero, Zoho Books, NetSuite, Sage Accounting |
| DSO and DPO | that trial balance, and the general ledger | QuickBooks Online, Xero (Advanced tier), Zoho Books, NetSuite, Sage Accounting |
| Transaction list | the transaction headers | every system |
| Cash movement | the general ledger and a cash or bank account | every system; Xero only for apps on its Advanced tier and above |
| P&L by segment | the ledger's class, department, location or cost centre | QuickBooks Online (class and department), Xero (tracking categories), NetSuite (class, department and location), TallyPrime (single cost-centre allocations) |
| P&L by quarter, Revenue by customer, Expenses by vendor, Gross margin by month, Expenses by account, General ledger detail, Net income by month, Operating margin by month | the general ledger | every system; Xero only for apps on its Advanced tier and above |
| Trial balance, P&L by month, Balance sheet, AR aging, AP aging | the trial balance and the reports | every system |

On a Mac, or without the builder, `yoraito-sync excel m --tenant <id>` prints the queries to paste into Power Query's Advanced Editor.

The transaction list reads the normalized `documents` table: one row per invoice, bill, payment, credit note, order or journal, with its contact, status and outstanding amount. It runs through the fiscal year to date, like the general ledger sheet.

The cash movement sheet adds up the ledger's cash and bank accounts by month: opening balance, receipts, payments, net movement and closing balance, then each account's latest trial balance balance. It is anchored to the latest trial balance, so months before the stored ledger starts still open at the right figure. It is deliberately not called a cash flow statement: only QuickBooks provides an operating/investing/financing statement, and this sheet does not invent one.

The segment P&L sheet groups revenue, expenses and net income by the dimensions the ledger carries: QuickBooks class and department, Xero tracking categories, and NetSuite class, department and location. A company whose ledger has none of those dimensions has no data for it.

## Using the sheets in your own work

Rows move when the books gain or lose an account, customer or vendor, so do not point formulas at cell positions. Every row has a **Key** column (the id in the accounting system); look values up by it:

```
=XLOOKUP("35", TrialBalance[Key], TrialBalance[Debit])
=SUMIFS(BudgetVsActual[Actual YTD], BudgetVsActual[Key], "1")
```

Total and heading rows have no key; find them by their `Line` text (for example `Net Income`).

## Consolidation groups

A consolidation group ([Consolidation](consolidation.md)) uses three of the same templates: `trial-balance`, `pnl-monthly` and `balance-sheet`. A consolidation stores the group's P&L by month and balance sheet as its `ProfitAndLoss` and `BalanceSheet` reports, so the same Power Query reads them once `YoraitoTenant` names the group:

```bash
yoraito-sync excel template --tenant group-acme-group --out Acme-Group.xlsx
```

Without `--template` a group gets those three sheets; the templates built from a company's own ledger are refused for a group, because it has none. The P&L has a column per month, then one per member company, Eliminations and Total. The balance sheet is as of the consolidation date, with a column per member, Eliminations and Total, rather than one column per month end. Each row's `Key` is the standard account code, so lookups such as `=XLOOKUP("1000", BalanceSheetByMonth[Key], BalanceSheetByMonth[Total])` keep working when the mapping changes. Consolidate again, then Refresh All, to update the sheets.

Three new templates would have meant three more catalog entries with the same queries, each failing for a company. Pointing the existing ones at a group needs no new query.

## Excel for the web

Excel for the web cannot refresh these queries: they read from yoraito-sync on your own computer. **Push to Excel for the web** in the window (the template chosen in the Excel box, or all the company has data for), or `yoraito-sync excel-online push --tenant <id> --tables <template ids>` from a source install, writes the same tables into a workbook in your OneDrive instead (setup in the [setup guide](SETUP-GUIDE.md#push-to-excel-for-the-web)). Each table is a sheet with the template's sheet name and columns, Key included, starting at row 4 under a title and a "Last pushed" line. They are plain ranges, not Excel tables, so look values up by column:

```
=XLOOKUP("35", 'Trial Balance'!G:G, 'Trial Balance'!D:D)
```

The helper columns `Section` and `Kind` stay visible there.

## Queries in each workbook

| Query | Holds |
|---|---|
| `YoraitoKey` | The per-install key. If a refresh says the credentials are invalid, paste the key from **Install key...** in the Yoraito Sync window (**Copy**) here, or the output of `yoraito-sync key show`. |
| `YoraitoTenant` | The company (`qbo-<realm id>`) or consolidation group (`group-<name>`). Change it to point the workbook at another one. |
| one per sheet | Reads `http://127.0.0.1:8765/api/v1/tenants/<tenant>/reports/<report>/table`, `/tables/<name>` or `/trial-balance`, with the key in a header. |

The ledger tables take two optional query parameters on that address: `as_of` (a date, to run through a different month) and `fiscal_start_month` (1-12; by default the month the company's sync history starts, which is the first month of its fiscal year).

## How a sheet is shaped

Reports come back in their own layout: section headings, lines indented by level, totals at their section's level, one column per period or aging bucket. Ledger tables follow the same shape (Revenue and Expenses sections, totals, Net Income). Hidden helper columns `Section` and `Kind` (`header`, `data`, `summary`) drive the bold headings and totals.
