---
name: yoraito-sync
description: Read, sync, trace and export a company's accounting data (QuickBooks Online, Xero, Zoho Books, TallyPrime, NetSuite, Sage Accounting) kept locally by yoraito-sync, and consolidate several companies. Use for month-end reviews, "why did this number change", "where does this figure come from", consolidated statements, and handing someone a workbook.
---

# yoraito-sync

yoraito-sync keeps a versioned copy of each connected company's books on this computer. The tools read that copy; only `sync_pull` and `sync_connect` reach the accounting system, and nothing writes to it. `sync_coa_map` writes only to a consolidation group's setup on this computer.

## Ground rules

- Every figure you give comes from a tool result. Do not add, subtract, average or round numbers yourself. If you need a total, a difference or a ratio, ask for it with `sync_query`.
- Name the source with each figure: company, period or as-of date, and the snapshot id or pulled-at time the tool returned.
- Amounts in `sync_query` and `sync_lineage` results are exact decimal text. Quote them as returned.
- Ask before `sync_pull` (it uses the company's daily API allowance), `sync_schedule` with a new interval, `sync_export`, and every `sync_coa_map` action except `list_groups`, `show_group`, `show_mapping` and `validate`.

## Find the company

`sync_status` lists connected companies with their `tenant_id` (`qbo-<id>` for QuickBooks, `xero-<id>` for Xero, `zoho-<id>` for Zoho Books, `tally-<id>` for TallyPrime, `netsuite-<account>-<subsidiary>` for each NetSuite subsidiary (`netsuite-<account>` without OneWorld), `sage-<id>` for Sage Accounting), whether a sync is running, and the last sync's time and outcome. It also lists `stored_companies`, which have data on this computer but no connection, such as the sample company `demo`, and consolidation `groups`; every tool takes their tenant ids, but they don't sync, so don't offer `sync_pull` for them. If a connected company's last sync is more than a day old or failed, say so and offer `sync_pull`. `sync_pull(tenant_id, wait_seconds=300)` waits for the result.

No company yet: `sync_connect(provider)` (`quickbooks`, `xero`, `zoho`, `netsuite` or `sage`) returns a link. Give it to the user; they sign in and pick the company, and the first sync starts by itself. NetSuite also needs `account_id` (ask the user; it is under Setup > Company > Company Information, e.g. `1234567` or `1234567_SB1`).

TallyPrime has no login: `sync_connect("tally", company="...")` connects at once, as long as TallyPrime is running with that company open. Without `company` the tool lists the companies open in TallyPrime. If TallyPrime runs on another PC, pass its `host` (and `port` if not 9000); only this computer and the private network are allowed unless the user adds the host to `tally_allowed_hosts` in settings.json. Do not suggest that setting unless the user says TallyPrime really is at that address.

If `sync_connect` says a system is not set up, tell the user the command or setting it names; you cannot do that step for them.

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

## Consolidate several companies

A consolidation group (`group-<name>`) maps each member company's accounts to one standard chart and adds them up in one currency. Everything goes through `sync_coa_map(action=...)`. Before each changing step, tell the user what will change and wait for their yes; afterwards report the result's `did`.

1. **Create the group.** `sync_status` for the members' tenant ids, then `create_group` with `name`, `members` and `reporting_currency`.
2. **Suggest.** `suggest` proposes a standard account for every member account. Nothing is used until it is confirmed.
3. **Review and confirm.** `show_mapping` lists the suggestions, least confident first, each with its reason, and the standard chart. Show the user the weak ones. Fix any with `set_rule` (a code from the chart; `override_cross_class` only if the user agrees to map, say, an asset to an expense), then `confirm` the rest by key (`"<member_tenant_id>/<account_id>"`) or with a `min_confidence` the user chose. `validate` with `as_of` shows what is still missing.
4. **Rates.** For members in another currency: a closing rate at the consolidation date, an average rate for the fiscal year to date, and an average rate for each month of the P&L. Ask the user for every rate; never supply one yourself. `set_fx_rate` takes them all in one call. If `consolidate` reports missing rates, its message names each one.
5. **Eliminations.** Only entries the user gives you: `add_elimination` with balanced lines by standard code, in the reporting currency.
6. **Consolidate.** `consolidate` with `start` (a 1st) and `end` (a month end).
7. **Read the reports.** `sync_report(group_id, "ProfitAndLoss")`, `"BalanceSheet"` and `"TrialBalance"`: a column per member, Eliminations and Total. `sync_lineage(group_id, standard_code)` shows every member account, elimination and translation adjustment behind a line; `sync_lineage` on a member's account then goes down to its ledger lines.

## Hand over a file

`sync_export(tenant_id)` builds an Excel workbook of every template the company has data for (Windows with Excel), which refreshes from yoraito-sync when opened; for a group it holds the consolidated trial balance, P&L and balance sheet. Tell the user which templates the result's `skipped` lists and why (for example a Xero company has no statement of cash flows). Naming a template without data is refused with the reason. CSV cells that would start a formula in Excel get a leading apostrophe. `sync_export(tenant_id, format="csv", report="AgedReceivables")` writes one table as CSV. Files go to yoraito-sync's exports folder and are never overwritten; give the user the returned path.
