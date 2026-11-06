"""Demo tenant built from a QuickBooks-shaped trial balance, for trying the
spreadsheet side without a QuickBooks login. It goes through the same parser
and storage as a real pull."""

from __future__ import annotations

import json
from datetime import date
from importlib import resources

from yoraito_core.connectors.quickbooks.reports import trial_balance_rows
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
    return store.write(DEMO_TENANT, "trial_balance", to_table("trial_balance", rows),
                       {"as_of": "2026-10-31", "source": "demo"})
