"""The accounting systems yoraito-sync connects, by the ``provider`` name its registry and
yoraito-core's connectors use (also the ``source_system`` on stored rows).

What each system provides, as yoraito-core's connectors store it, so a missing template or
report can be explained by the system rather than by "sync it first".
"""

from __future__ import annotations

NAMES = {
    "quickbooks": "QuickBooks Online",
    "xero": "Xero",
    "zoho": "Zoho Books",
    "tally": "TallyPrime",
    "netsuite": "NetSuite",
    "sage": "Sage Accounting",
    "consolidation": "Consolidation group",  # a group's consolidated figures (``group-<name>``)
}

_AGING = {"AgedReceivables", "AgedPayables"}
_AGING_DETAIL = {"AgedReceivableDetail", "AgedPayableDetail"}
_STATEMENTS = {"ProfitAndLoss", "BalanceSheet"}

# The stored reports (``report_cells``) each connector writes.
REPORTS: dict[str, frozenset[str]] = {
    "quickbooks": frozenset(_STATEMENTS | _AGING | _AGING_DETAIL | {"CashFlow"}),
    "xero": frozenset(_STATEMENTS | _AGING | _AGING_DETAIL),
    "zoho": frozenset(_STATEMENTS | _AGING | _AGING_DETAIL),
    "tally": frozenset(_STATEMENTS | _AGING | _AGING_DETAIL),
    "netsuite": frozenset(_STATEMENTS | _AGING | _AGING_DETAIL),
    "sage": frozenset(_STATEMENTS | _AGING | _AGING_DETAIL),
    "consolidation": frozenset(_STATEMENTS),
}

# Systems whose connector pulls budgets.
BUDGETS = frozenset({"quickbooks", "xero", "netsuite"})


def name(provider: str | None) -> str:
    """``QuickBooks Online`` for ``quickbooks``; an unknown provider as it is; empty for none."""
    return NAMES.get(provider or "", provider or "")
