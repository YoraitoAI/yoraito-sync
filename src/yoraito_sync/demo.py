"""A demo company for trying the spreadsheet side without an accounting login.

Its trial balance, reports (P&L by month, balance sheet, cash flow, AR/AP
aging summary and detail) and budget are QuickBooks-shaped and go through the same parser and
checks as a real pull. Its general ledger (Jan 2025 to Oct 2026) is written
in the normalized form directly; the 2026 totals match the P&L report.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from decimal import Decimal
from importlib import resources

from yoraito_core.connectors.quickbooks.masterdata import budget_rows
from yoraito_core.connectors.quickbooks.pull import report_key
from yoraito_core.connectors.quickbooks.reports import check_balance_sheet, report_cell_rows, trial_balance_rows
from yoraito_core.ledger import to_table
from yoraito_core.storage import SnapshotInfo, SnapshotStore

DEMO_TENANT = "demo"


def _load(name: str) -> dict:
    return json.loads(resources.files("yoraito_sync.demo_data").joinpath(name).read_text(encoding="utf-8"))


def load_demo(store: SnapshotStore, variant: int = 1) -> tuple[SnapshotInfo, bool]:
    """Variant 2 moves 250.00 from Checking to Rent, as if a bill was paid after the first sync."""
    report = _load("qbo_trial_balance.json")
    if variant == 2:
        rows = report["Rows"]["Row"]
        rows[0]["ColData"][1]["value"] = "47900.25"  # Checking
        rows[5]["ColData"][1]["value"] = "24250.00"  # Rent or Lease
    accounts = {a["Id"]: a for a in _load("qbo_accounts.json")["QueryResponse"]["Account"]}
    rows = trial_balance_rows(report, DEMO_TENANT, accounts, date(2026, 10, 31))
    load_demo_reports(store)
    load_demo_ledger(store, accounts)
    store.write(DEMO_TENANT, "budget",
                to_table("budget", budget_rows(_load("qbo_budgets.json")["QueryResponse"]["Budget"], DEMO_TENANT)),
                {"source": "demo"})
    return store.write(DEMO_TENANT, "trial_balance", to_table("trial_balance", rows),
                       {"as_of": "2026-10-31", "source": "demo"})


# (file, report name, the parameters a real pull would use)
DEMO_REPORTS = [
    ("qbo_pnl_monthly.json", "ProfitAndLoss", {"start_date": "2026-01-01", "end_date": "2026-10-31",
                                               "summarize_column_by": "Month", "accounting_method": "Accrual"}),
    ("qbo_balance_sheet.json", "BalanceSheet", {"start_date": "2026-09-01", "end_date": "2026-10-31",
                                                "summarize_column_by": "Month", "accounting_method": "Accrual"}),
    ("qbo_cash_flow.json", "CashFlow", {"start_date": "2026-10-01", "end_date": "2026-10-31",
                                        "summarize_column_by": "Month"}),
    ("qbo_aged_receivables.json", "AgedReceivables", {"report_date": "2026-10-31"}),
    ("qbo_aged_receivable_detail.json", "AgedReceivableDetail", {"report_date": "2026-10-31"}),
    ("qbo_aged_payables.json", "AgedPayables", {"report_date": "2026-10-31"}),
    ("qbo_aged_payable_detail.json", "AgedPayableDetail", {"report_date": "2026-10-31"}),
]


def load_demo_reports(store: SnapshotStore) -> None:
    """The demo company's reports, through the same parser and checks as a real pull."""
    for file, name, params in DEMO_REPORTS:
        report = _load(file)
        if name == "BalanceSheet":
            check_balance_sheet(report)
        key = report_key(name, **params)
        rows = report_cell_rows(report, DEMO_TENANT, key, params.get("accounting_method"))
        store.write(DEMO_TENANT, "report_cells", to_table("report_cells", rows),
                    {"report": name, "source": "demo", **params}, partition=key)


def load_demo_ledger(store: SnapshotStore, accounts: dict[str, dict]) -> None:
    """Every demo transaction's lines, one partition per month like a real pull."""
    by_month: dict[str, list[dict]] = defaultdict(list)
    for t in _load("demo_ledger.json")["transactions"]:
        seen: dict[str, int] = defaultdict(int)
        contact_type, contact_id, contact_name = t["contact"]
        for account_id, debit, credit, memo in t["lines"]:
            account = accounts[account_id]
            debit, credit = Decimal(debit), Decimal(credit)
            n = seen[account_id]
            seen[account_id] += 1
            by_month[t["date"][:7]].append({
                "tenant_id": DEMO_TENANT, "source_system": "quickbooks", "transaction_id": t["id"],
                "transaction_type": t["type"], "line_item_id": f"{account_id}:{n}",
                "transaction_date": date.fromisoformat(t["date"]), "doc_number": t["doc"] or None,
                "account_id": account_id, "account_code": account.get("AcctNum"),
                "account_name": account.get("FullyQualifiedName") or account["Name"],
                "account_type": account["AccountType"], "account_classification": account["Classification"],
                "debit": debit, "credit": credit, "amount": debit - credit, "currency": "USD",
                "transaction_currency": "USD", "entity_name": "Demo Company", "contact_type": contact_type,
                "contact_id": contact_id, "contact_name": contact_name, "memo": memo, "is_adjustment": False,
                "is_deleted": False, "source_ref": f"demo:{t['id']}",
            })
    for month, rows in sorted(by_month.items()):
        store.write(DEMO_TENANT, "general_ledger", to_table("general_ledger", rows), {"source": "demo"},
                    partition=f"Accrual.{month}")
