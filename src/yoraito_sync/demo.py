"""Demo tenant built from a QuickBooks-shaped trial balance, for trying the
spreadsheet side without a QuickBooks login. It goes through the same parser
and storage as a real pull."""

from __future__ import annotations

import json
from datetime import date
from importlib import resources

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
    return store.write(DEMO_TENANT, "trial_balance", to_table("trial_balance", rows),
                       {"as_of": "2026-10-31", "source": "demo"})


# (file, report name, the parameters a real pull would use)
DEMO_REPORTS = [
    ("qbo_pnl_monthly.json", "ProfitAndLoss", {"start_date": "2026-01-01", "end_date": "2026-10-31",
                                               "summarize_column_by": "Month", "accounting_method": "Accrual"}),
    ("qbo_balance_sheet.json", "BalanceSheet", {"start_date": "2026-09-01", "end_date": "2026-10-31",
                                                "summarize_column_by": "Month", "accounting_method": "Accrual"}),
    ("qbo_aged_receivables.json", "AgedReceivables", {"report_date": "2026-10-31"}),
    ("qbo_aged_payables.json", "AgedPayables", {"report_date": "2026-10-31"}),
]


def load_demo_reports(store: SnapshotStore) -> None:
    """The demo company's P&L by month, balance sheet and aging, through the same
    parser and checks as a real pull."""
    for file, name, params in DEMO_REPORTS:
        report = _load(file)
        if name == "BalanceSheet":
            check_balance_sheet(report)
        key = report_key(name, **params)
        rows = report_cell_rows(report, DEMO_TENANT, key, params.get("accounting_method"))
        store.write(DEMO_TENANT, "report_cells", to_table("report_cells", rows),
                    {"report": name, "source": "demo", **params}, partition=key)
