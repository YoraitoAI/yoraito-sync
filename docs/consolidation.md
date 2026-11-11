# Consolidation

A consolidation group turns several connected companies into one set of figures: a trial balance, a P&L by month and a balance sheet in one reporting currency, with a column for each company and one for eliminations. Each company's accounts are mapped to a standard chart first. The calculations come from yoraito-core (`yoraito_core.consolidation`); yoraito-sync adds the daemon routes below, the `groups` command, the `sync_coa_map` MCP tool and the Excel templates.

## How a group is kept

A group has its own id, `group-<name>` (for example `group-acme-group`), and its data sits beside the companies' on this computer. Its setup is a set of snapshot datasets, so every earlier version stays readable:

| Dataset | Holds |
|---|---|
| `consolidation_group` | Name, reporting currency, fiscal year start, the chart in use, the member companies |
| `standard_chart` | The standard accounts: code, name, section, role |
| `coa_mapping` | One rule per member account: the standard code, `suggested` or `confirmed`, confidence, reason, who confirmed it and when |
| `fx_rates` | Exchange rates entered by a person |
| `eliminations` | Elimination entries |
| `trial_balance`, `consolidation_detail`, `report_cells` | The last consolidation: its trial balance, every amount behind each line, the P&L and balance sheet |

A group is never synced: it has no accounting system behind it. `/api/v1/tenants` lists groups under `groups`, apart from the companies; the sync routes, the scheduler and the connections list leave them out.

Changes are recorded as made by the operating-system user who runs yoraito-sync (`created_by`, `confirmed_by`, `entered_by`). yoraito-sync is a single-user program on your own computer, so it does not take a name from the request.

## Step by step

### 1. Sync the companies

Connect and sync each company first ([Connecting accounting systems](connect.md)). For a consolidation as of 31 October, each member needs a trial balance as of 31 October, and for the P&L by month either its general ledger for each month or its monthly P&L report. A normal sync pulls both.

### 2. Create the group

```bash
yoraito-sync groups create --name "Acme Group" --members qbo-123145,xero-6a1f --currency USD
```

Members are tenant ids from `yoraito-sync sync status`. Each member's column in the reports is titled with its company name. The group starts with yoraito-core's 36-account standard chart: cash, receivables, inventory, intercompany receivable and payable, fixed assets, payables, debt, share capital, retained earnings, a currency translation adjustment (CTA) account, revenue, cost of goods sold, expense lines, other income and expenses. A custom chart replaces it with `PUT /api/v1/groups/{group}/chart`; it is validated first.

### 3. Suggest a mapping

```bash
yoraito-sync groups suggest --group group-acme-group
```

Each member account gets a suggested standard account. The account type picks the section (QuickBooks, Xero and Zoho each name their types differently), then name keywords, name similarity and the account code pick the account. Every suggestion has a confidence and the reason, for example `QuickBooks type 'Bank' -> Current Assets; name matches -> 1000 Cash and Cash Equivalents`. Running it again only adds suggestions for new accounts; it never changes a rule that exists.

### 4. Review and confirm

Suggestions are not used until a person confirms them.

- `GET /api/v1/groups/{group}/mapping` lists every rule and every member account.
- `PUT /api/v1/groups/{group}/mapping/{tenant}/{account_id}` with `{"standard_code": "6900"}` maps one account by hand. Mapping across classifications (an asset to a revenue code) needs `"override_cross_class": true`.
- `POST /api/v1/groups/{group}/mapping/confirm` with `{"rules": [{"member_tenant_id": "qbo-123145", "account_id": "35"}]}` confirms named suggestions, or `{"min_confidence": 0.9}` confirms every suggestion at or above 0.9.

Then check what is left:

```bash
yoraito-sync groups validate --group group-acme-group --as-of 2026-10-31
```

It lists accounts with a balance and no rule, accounts whose rule is still only a suggestion, rules that cross classifications without the override or point at codes the chart lacks, and members without a trial balance for that date.

### 5. Exchange rates

Members that report in another currency need rates into the reporting currency. A rate says 1 unit of the member's currency = `rate` units of the reporting currency.

| Rate | Used for |
|---|---|
| Closing rate at the consolidation date | Balance sheet accounts |
| Average rate for the fiscal year to date | P&L accounts in the trial balance (they are year-to-date) |
| Average rate for each month | Each month of the P&L by month |

```http
PUT /api/v1/groups/group-acme-group/fx-rates
{"rates": [
  {"from_currency": "GBP", "rate_type": "closing", "end_date": "2026-10-31", "rate": "1.2734"},
  {"from_currency": "GBP", "rate_type": "average", "start_date": "2026-01-01", "end_date": "2026-10-31", "rate": "1.2650"},
  {"from_currency": "GBP", "rate_type": "average", "start_date": "2026-10-01", "end_date": "2026-10-31", "rate": "1.2701"}
]}
```

Send rates as text so no digit is lost. Lookups are exact: a rate for a nearby date is never used, and the inverse pair is never inverted. A missing rate stops the consolidation with a 409 whose `missing` list names every rate it needs. The difference that translation leaves in each member goes to the CTA account in equity.

### 6. Eliminations

Intercompany balances and transactions are eliminated by hand, with a balanced entry in the reporting currency:

```http
POST /api/v1/groups/group-acme-group/eliminations
{"entry_date": "2026-10-31", "description": "Acme UK owes Acme US",
 "lines": [{"standard_code": "2400", "debit": "5000.00"}, {"standard_code": "1400", "credit": "5000.00"}]}
```

A balance sheet elimination stays in place until another entry reverses it; P&L lines count in the month of their date. yoraito-sync does not find intercompany balances by itself.

### 7. Consolidate

```bash
yoraito-sync groups consolidate --group group-acme-group --start 2026-01-01 --end 2026-10-31
```

Whole months only: `--start` on a 1st, `--end` on a month end. It stores, in the group:

- the trial balance as of `--end`, every amount behind each line (`consolidation_detail`);
- the P&L by month, with a column per member, Eliminations and Total;
- the balance sheet as of `--end`, with the same columns.

It refuses to run while an account with a balance is unmapped or only suggested, a rate is missing or a member lacks data, and says which. `--include-suggested` runs it with unconfirmed suggestions as a preview; the stored results are marked `include_suggested`.

### 8. Read the results

- **Report tables:** `/api/v1/tenants/group-acme-group/reports/ProfitAndLoss/table` and `/reports/BalanceSheet/table`, the same routes as a company's.
- **Excel:** the trial balance, P&L by month and balance sheet templates read a group the same way ([Excel templates](templates.md#consolidation-groups)). The window lists the group in its Company list as "Consolidation group: ...", so **Generate workbook**, **Push to Google Sheets** and **Push to Excel for the web** work for it; from a source install, `yoraito-sync excel template --tenant group-acme-group --out Group.xlsx`.
- **Drill-down:** `GET /api/v1/groups/group-acme-group/trial-balance` gives each line with every member account behind it (local amount, rate, translated amount, source reference), each elimination and each member's CTA. With `?as_of=2026-10-31` it computes the trial balance now without storing it.
- **SQL:** `POST /api/v1/tenants/group-acme-group/query` over `trial_balance`, `consolidation_detail`, `coa_mapping`, `fx_rates` and `eliminations`.
- **AI clients:** `sync_coa_map` runs every step above; `sync_report` and `sync_lineage` read a group like a company ([MCP](mcp.md)).

## Not covered

From yoraito-core: automatic intercompany matching, historical rates for equity (equity is translated at the closing rate, so the CTA holds this year's average-versus-closing difference), minority interests, and members whose fiscal year differs from the group's. Members are expected to share the group's fiscal year start.

## API

Every route needs the install key, like the rest of the daemon. Amounts and rates come back as exact decimal text.

| Method and path | Body or query | Does |
|---|---|---|
| `GET /api/v1/groups` | | List groups |
| `POST /api/v1/groups` | `name`, `members` (tenant ids or `{tenant_id, name}`), `reporting_currency`, `slug`?, `fiscal_year_start_month`? | Create a group |
| `GET /api/v1/groups/{group}` | | The group, counts of rules, rates and eliminations, its last consolidation |
| `PATCH /api/v1/groups/{group}` | `name`?, `members`?, `reporting_currency`?, `fiscal_year_start_month`? | Change it |
| `GET` / `PUT .../chart` | `name`, `accounts` (`code`, `name`, `section`, `role`?, `keywords`?) | Read or replace the standard chart |
| `GET .../mapping` | `member`? | Rules and member accounts |
| `POST .../mapping/suggest` | | Suggest rules for accounts without one |
| `PUT .../mapping/{tenant}/{account_id}` | `standard_code`, `override_cross_class`?, `reason`? | Map one account (confirmed) |
| `DELETE .../mapping/{tenant}/{account_id}` | | Remove its rule |
| `POST .../mapping/confirm` | `rules` or `min_confidence` | Confirm suggestions |
| `GET .../mapping/validate` | `as_of`?, `basis`?, `include_suggested`? | What stops a consolidation |
| `GET` / `PUT .../fx-rates` | `rates` | Read or add rates (a rate with the same pair, kind and date replaces the old one) |
| `DELETE .../fx-rates` | `from_currency`, `rate_type`, `end_date`, `start_date`?, `to_currency`? | Remove one rate |
| `GET` / `POST .../eliminations` | `entry_date`, `description`, `lines`, `entry_id`? | Read or add entries (`entry_id` of an existing entry replaces it) |
| `DELETE .../eliminations/{entry_id}` | | Remove an entry |
| `POST .../consolidate` | `start`, `end`, `basis`?, `include_suggested`? | Consolidate and store the results |
| `GET .../trial-balance` | `as_of`?, `basis`?, `include_suggested`? | The consolidated trial balance with drill-down |

Errors are `{"error": code, "message": text}`:

| Status | Codes |
|---|---|
| 400 | `unknown_company`, `group_as_member`, `mapping_refused`, `invalid_chart` (with `problems`), `consolidation_refused` |
| 404 | `unknown_group`, `unknown_member`, `no_rule`, `no_rate`, `no_entry`, `not_consolidated` |
| 409 | `group_exists`, `mapping_incomplete` (with the validation `report`), `missing_rates` (with `missing`), `missing_data` |
