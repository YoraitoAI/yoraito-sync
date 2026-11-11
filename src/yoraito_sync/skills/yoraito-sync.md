---
name: yoraito-sync
description: Read, sync, trace and export a company's accounting data (QuickBooks Online, Xero, Zoho Books) kept locally by yoraito-sync. Use for month-end reviews, "why did this number change", "where does this figure come from", and handing someone a workbook.
---

# yoraito-sync

yoraito-sync keeps a versioned copy of each connected company's books on this computer. The tools read that copy; only `sync_pull` and `sync_connect` reach the accounting system, and nothing writes to it.

## Ground rules

- Every figure you give comes from a tool result. Do not add, subtract, average or round numbers yourself. If you need a total, a difference or a ratio, ask for it with `sync_query`.
- Name the source with each figure: company, period or as-of date, and the snapshot id or pulled-at time the tool returned.
- Amounts in `sync_query` and `sync_lineage` results are exact decimal text. Quote them as returned.
- Ask before `sync_pull` (it uses the company's daily API allowance), `sync_schedule` with a new interval, and `sync_export`.

## Find the company

`sync_status` lists connected companies with their `tenant_id` (`qbo-<id>` for QuickBooks, `xero-<id>` for Xero, `zoho-<id>` for Zoho Books), whether a sync is running, and the last sync's time and outcome. If the last sync is more than a day old or failed, say so and offer `sync_pull`. `sync_pull(tenant_id, wait_seconds=300)` waits for the result.

No company yet: `sync_connect(provider)` (`quickbooks`, `xero` or `zoho`) returns a link. Give it to the user; they sign in and pick the company, and the first sync starts by itself.

## Month-end review

1. `sync_reports(tenant_id)`: which reports are stored and when they were pulled.
2. `sync_report(tenant_id, "ProfitAndLoss")` and `"BalanceSheet"`: statements by month in the accounting system's layout. Rows with `Kind` = `summary` are totals; `header` rows are section titles.
3. `sync_diff(tenant_id)`: accounts whose balance changed between the last two syncs. Large changes after month end usually mean late postings.
4. `sync_lineage(tenant_id, account_id)` for the largest changes: the trial balance figure, its source reference, ledger lines by month and the largest lines. For income and expense accounts, `difference_from_trial_balance` should be zero; if it is not, report it rather than explain it away.

## Questions the reports do not answer

Use `sync_query` with one SELECT. Tables:

| Table | One row per |
|---|---|
| `general_ledger` | posting line: `transaction_date`, `account_id`, `account_name`, `account_classification`, `debit`, `credit`, `amount` (debit minus credit), `contact_name`, `class_name`, `location_name`, `memo`, `source_ref` |
| `trial_balance` | account at the as-of date: `debit`, `credit` |
| `master_data` | name-list record: `entity_type` (Account, Customer, Vendor, Item, ...), `entity_id`, `name`, `active` |
| `budget` | budget line: `account_id`, `period_date`, `amount` |
| `report_cells` | cell of a stored report |

Examples:

```sql
-- revenue by customer for October 2026
SELECT contact_name, sum(credit) - sum(debit) AS revenue
FROM general_ledger
WHERE account_classification IN ('Revenue', 'Income')
  AND transaction_date BETWEEN DATE '2026-10-01' AND DATE '2026-10-31'
GROUP BY 1 ORDER BY 2 DESC
```

```sql
-- the ten largest expense lines this quarter
SELECT transaction_date, contact_name, account_name, memo, amount
FROM general_ledger
WHERE account_classification = 'Expense' AND transaction_date >= DATE '2026-10-01'
ORDER BY amount DESC LIMIT 10
```

## Analyses computed from the ledger

`sync_report` also takes `pnl-quarterly`, `budget-vs-actual`, `revenue-by-customer` and `expense-by-vendor`. They run through the last complete month unless `as_of` says otherwise.

## Hand over a file

`sync_export(tenant_id)` builds an Excel workbook of every template (Windows with Excel), which refreshes from yoraito-sync when opened. `sync_export(tenant_id, format="csv", report="AgedReceivables")` writes one table as CSV. Files go to yoraito-sync's exports folder and are never overwritten; give the user the returned path.
