"""Tables computed from the normalized general ledger, trial balance and budgets.

Unlike :mod:`report_tables`, which reshapes a report the accounting system
produced, these are built with SQL over ``general_ledger``, ``trial_balance``
and ``budget``, so they come out the same for every connector (QuickBooks,
Xero, Zoho, Tally ...). The one exception is the cash flow by quarter, which
rolls up the stored monthly cash flow report.

Signs follow how people read a P&L: revenue is credits minus debits, expenses
are debits minus credits, both positive in the normal case. Balance sheet
figures (current assets and liabilities, cash, receivables, payables) come
from the latest trial balance, never from summing the ledger, which starts
partway through a company's history: assets are debits minus credits,
liabilities credits minus debits.

Every table has the same shape as a report table (``Line``, value columns,
``Key``, ``Section``, ``Kind``), so the same Power Query and the same sheet
formatting serve both. The general ledger table has one row per ledger line
and its own columns in place of ``Line``.
"""

from __future__ import annotations

import json
import re
from collections import OrderedDict, defaultdict
from datetime import date, timedelta
from decimal import Decimal

from yoraito_core.storage import SnapshotStore

from .report_tables import _with_section_headings, latest_report, report_table

ANALYSES = ("pnl-quarterly", "budget-vs-actual", "revenue-by-customer", "expense-by-vendor",
            "gross-margin-by-month", "expense-by-account", "current-quick-ratio", "general-ledger",
            "cash-flow-quarterly", "net-income-by-month", "operating-margin-by-month", "working-capital",
            "dso-dpo", "budget-vs-actual-by-month", "transaction-list", "cash-movement", "segment-pnl")
HELPERS = ("Key", "Section", "Kind")
ZERO = Decimal(0)

# Account types by what they are, per accounting system (the ``source_system`` and
# ``account_type`` on trial balance and ledger rows): QuickBooks' AccountType names, Xero's Type
# codes, Zoho's lowercase account types, and for TallyPrime the group the ledger sits under (see
# :data:`BY_GROUP`). A system missing here gets no balance sheet tables, since its current and
# non-current accounts cannot be told apart.
#
# Xero has no receivable or payable type (its AR and AP accounts are CURRENT and CURRLIAB), so its
# receivables and payables are the TOTAL of the stored aged receivables and payables reports.
ACCOUNT_TYPES: dict[str, dict[str, frozenset[str]]] = {
    "quickbooks": {
        "current_asset": frozenset({"Bank", "Accounts Receivable", "Other Current Asset"}),
        "cash": frozenset({"Bank"}),
        "receivable": frozenset({"Accounts Receivable"}),
        "current_liability": frozenset({"Accounts Payable", "Credit Card", "Other Current Liability"}),
        "payable": frozenset({"Accounts Payable"}),
        "cogs": frozenset({"Cost of Goods Sold"}),
        "other_income": frozenset({"Other Income"}),
        "other_expense": frozenset({"Other Expense"}),
    },
    "xero": {
        "current_asset": frozenset({"BANK", "CURRENT", "INVENTORY", "PREPAYMENT"}),
        "cash": frozenset({"BANK"}),
        "current_liability": frozenset({"CURRLIAB", "PAYGLIABILITY", "SUPERANNUATIONLIABILITY",
                                        "WAGESPAYABLELIABILITY"}),
        "cogs": frozenset({"DIRECTCOSTS"}),
        "other_income": frozenset({"OTHERINCOME"}),
    },
    "zoho": {
        "current_asset": frozenset({"cash", "bank", "accounts_receivable", "other_current_asset", "stock",
                                    "payment_clearing", "prepaid_card"}),
        "cash": frozenset({"cash", "bank"}),
        "receivable": frozenset({"accounts_receivable"}),
        "current_liability": frozenset({"accounts_payable", "credit_card", "other_current_liability"}),
        "payable": frozenset({"accounts_payable"}),
        "cogs": frozenset({"cost_of_goods_sold"}),
        "other_income": frozenset({"other_income"}),
        "other_expense": frozenset({"other_expense"}),
    },
    # TallyPrime's predefined groups by their original names, which survive renaming: Bank OD A/c sits
    # under Loans (Liability) but is repayable on demand, so it counts as current. Change in Stock and
    # Closing Stock are yoraito-core's Stock Valuation entries (stock at TallyPrime's own values).
    "tally": {
        "current_asset": frozenset({"Current Assets", "Bank Accounts", "Cash-in-Hand", "Deposits (Asset)",
                                    "Loans & Advances (Asset)", "Stock-in-Hand", "Sundry Debtors"}),
        "cash": frozenset({"Bank Accounts", "Cash-in-Hand"}),
        "receivable": frozenset({"Sundry Debtors"}),
        "current_liability": frozenset({"Current Liabilities", "Bank OD A/c", "Duties & Taxes", "Provisions",
                                        "Sundry Creditors"}),
        "payable": frozenset({"Sundry Creditors"}),
        "cogs": frozenset({"Purchase Accounts", "Direct Expenses", "Change in Stock"}),
        "other_income": frozenset({"Indirect Incomes"}),
    },
    # NetSuite's accttype ids (see yoraito-core's netsuite.reports.ACCOUNT_TYPES), as stored.
    "netsuite": {
        "current_asset": frozenset({"Bank", "AcctRec", "UnbilledRec", "OthCurrAsset", "DeferExpense"}),
        "cash": frozenset({"Bank"}),
        "receivable": frozenset({"AcctRec"}),
        "current_liability": frozenset({"AcctPay", "CredCard", "OthCurrLiab", "DeferRevenue"}),
        "payable": frozenset({"AcctPay"}),
        "cogs": frozenset({"COGS"}),
        "other_income": frozenset({"OthIncome"}),
        "other_expense": frozenset({"OthExpense"}),
    },
    # Sage's ledger_account_type ids. It has no receivable or payable type, so those come from the
    # aging reports, as for Xero. Its overheads are operating expenses, not "other expense".
    "sage": {
        "current_asset": frozenset({"BANK", "CURRENT_ASSETS"}),
        "cash": frozenset({"BANK"}),
        "current_liability": frozenset({"CURRENT_LIABILITY", "LINE_OF_CREDIT"}),
        "cogs": frozenset({"DIRECT_EXPENSES"}),
        "other_income": frozenset({"OTHER_INCOME"}),
    },
}
# Systems whose kinds above are the group an account sits under rather than its ``account_type``.
# TallyPrime's ``account_type`` is the top-level group as the company shows it ("Current Assets" for a
# bank, a receivable and stock alike); the nearest predefined group (Bank Accounts, Sundry Debtors, ...)
# is ``account_sub_type`` on ledger rows and ``predefined_group`` in the accounts' master data.
BY_GROUP = frozenset({"tally"})
# Where receivables and payables come from for a system without an account type for them.
AGING_REPORTS = {"receivable": "AgedReceivables", "payable": "AgedPayables"}


def _is(source_system: str | None, account_type: str | None, group: str) -> bool:
    return account_type in ACCOUNT_TYPES.get(source_system or "", {}).get(group, ())


def _kind(source_system: str | None, account_type: str | None, group: str | None) -> str | None:
    """What :func:`_is` looks up: the account's group for a :data:`BY_GROUP` system when known, else its
    ``account_type``."""
    return (group or account_type) if source_system in BY_GROUP else account_type


def _account_groups(store: SnapshotStore, tenant_id: str) -> dict[str, str]:
    """Account id to the group :data:`BY_GROUP` systems classify by, from the accounts' master data."""
    if not store.current(tenant_id, "master_data"):
        return {}
    found = store.sql(tenant_id, "SELECT entity_id, record_json FROM master_data WHERE entity_type = 'Account'")
    out = {}
    for row in found.to_pylist():
        try:
            group = json.loads(row["record_json"] or "{}").get("predefined_group")
        except ValueError:
            continue
        if group:
            out[row["entity_id"]] = group
    return out


def _month_start(day: date) -> date:
    return day.replace(day=1)


def _add_months(day: date, n: int) -> date:
    m = day.month - 1 + n
    return date(day.year + m // 12, m % 12 + 1, 1)


def fiscal_year_bounds(today: date, start_month: int) -> tuple[date, date]:
    start = date(today.year if today.month >= start_month else today.year - 1, start_month, 1)
    return start, _add_months(start, 12) - timedelta(days=1)


def _shape(name: str, tenant_id: str, value_columns: list[str], rows: list[dict], **meta) -> dict:
    return {
        "tenant_id": tenant_id,
        "table": name,
        **meta,
        "columns": [{"name": "Line", "type": "text"}]
        + [{"name": c, "type": "percent" if c.startswith("%") else "money"} for c in value_columns]
        + [{"name": h, "type": "text"} for h in HELPERS],
        "rows": rows,
    }


def _row(line: str, values: dict, kind: str = "data", key: str = "", section: str = "") -> dict:
    return {"Line": line, **{k: (float(v) if isinstance(v, Decimal) else v) for k, v in values.items()},
            "Key": key, "Section": section, "Kind": kind}


def _has_ledger(store: SnapshotStore, tenant_id: str) -> bool:
    return bool(store.current(tenant_id, "general_ledger"))


def _label(code: str | None, name: str | None) -> str:
    return f"{code} {name}".strip() if code else (name or "")


def _quarter_label(fy_start: date, q: int, fiscal_start_month: int) -> str:
    """``Q2 FY2026``; a fiscal year not starting in January is named by the year it ends."""
    fy = (fy_start + timedelta(days=364)).year if fiscal_start_month != 1 else fy_start.year
    return f"Q{q} FY{fy}"


def _fiscal_months(today: date, fiscal_start_month: int) -> tuple[date, date, list[date]]:
    """The fiscal year's first day, the last day of ``today``'s month, and the first day of every
    month in between."""
    fy_start, _ = fiscal_year_bounds(today, fiscal_start_month)
    elapsed = (today.year - fy_start.year) * 12 + today.month - fy_start.month + 1
    months = [_add_months(fy_start, i) for i in range(elapsed)]
    return fy_start, _add_months(fy_start, elapsed) - timedelta(days=1), months


def _pct(part: Decimal | None, whole: Decimal | None) -> Decimal | None:
    return round(part / whole * 100, 1) if part is not None and whole else None


def _ratio(numerator: Decimal | None, denominator: Decimal | None) -> Decimal | None:
    return round(numerator / denominator, 2) if numerator is not None and denominator else None


def _monthly_by_account(store: SnapshotStore, tenant_id: str, start: date, end: date) -> list[dict]:
    """Signed P&L amounts per account and month, revenue and expense accounts only."""
    return store.sql(tenant_id, """
        SELECT account_id, any_value(account_code) AS code, any_value(account_name) AS name,
               account_classification AS cls, any_value(source_system) AS source,
               any_value(account_type) AS type, any_value(account_sub_type) AS sub_type,
               strftime(transaction_date, '%Y-%m') AS month,
               CASE WHEN account_classification = 'Revenue' THEN sum(credit - debit)
                    ELSE sum(debit - credit) END AS amount
        FROM general_ledger
        WHERE account_classification IN ('Revenue', 'Expense')
          AND transaction_date BETWEEN ? AND ?
        GROUP BY account_id, account_classification, month
    """, [start, end]).to_pylist()


def _pnl_by_month(store: SnapshotStore, tenant_id: str, start: date, end: date) -> defaultdict:
    """Per month (``YYYY-MM``): revenue and expenses, and within them other income, cost of goods
    sold and other expense, told apart by account type (:data:`ACCOUNT_TYPES`). A month or amount
    with no ledger lines reads as zero."""
    out: defaultdict = defaultdict(lambda: defaultdict(lambda: ZERO))
    for r in _monthly_by_account(store, tenant_id, start, end):
        month, amount = out[r["month"]], r["amount"] or ZERO
        kind = _kind(r["source"], r["type"], r["sub_type"])
        if r["cls"] == "Revenue":
            month["revenue"] += amount
            if _is(r["source"], kind, "other_income"):
                month["other_income"] += amount
        else:
            month["expenses"] += amount
            for group in ("cogs", "other_expense"):
                if _is(r["source"], kind, group):
                    month[group] += amount
    return out


def _month_columns(months: list[date], pnl: defaultdict, total: str = "Total") -> dict[str, defaultdict]:
    """``{"Jan 2026": amounts, ..., "Total": amounts}``: every month, empty ones included, then the
    sum of them all under ``total``."""
    columns: dict[str, defaultdict] = {}
    sums: defaultdict = defaultdict(lambda: ZERO)
    for m in months:
        amounts = pnl[f"{m:%Y-%m}"]
        columns[f"{m:%b %Y}"] = amounts
        for k, v in amounts.items():
            sums[k] += v
    columns[total] = sums
    return columns


def _sections(by_account: dict[str, dict], columns: list[str], value_of) -> list[dict]:
    """Revenue and expense sections with totals and a net line, accounts by code then name."""
    rows: list[dict] = []
    totals = {}
    for cls, title in (("Revenue", "Revenue"), ("Expense", "Expenses")):
        accounts = sorted((a for a in by_account.values() if a["cls"] == cls),
                          key=lambda a: ((a["code"] or "~"), a["name"] or ""))
        rows.append(_row(title, {c: None for c in columns}, "header", section=title))
        sums = {c: ZERO for c in columns}
        for a in accounts:
            values = {c: value_of(a, c) for c in columns}
            for c in columns:
                sums[c] += values[c] or ZERO
            label = f"{a['code']} {a['name']}".strip() if a["code"] else a["name"]
            rows.append(_row("  " + label, values, key=a["id"], section=title))
        rows.append(_row(f"Total {title}", sums, "summary", section=title))
        totals[cls] = sums
    net = {c: totals["Revenue"][c] - totals["Expense"][c] for c in columns}
    rows.append(_row("Net Income", net, "summary"))
    return rows


def pnl_quarterly(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """This fiscal year's quarters so far, the same quarters last year, both
    year-to-date totals and the change."""
    if not _has_ledger(store, tenant_id):
        return None
    fy_start, _ = fiscal_year_bounds(today, fiscal_start_month)
    prior_start = _add_months(fy_start, -12)
    elapsed = (today.year - fy_start.year) * 12 + today.month - fy_start.month + 1  # months into the year
    quarters = (elapsed + 2) // 3
    ytd_end = _add_months(fy_start, elapsed) - timedelta(days=1)
    prior_ytd_end = _add_months(prior_start, elapsed) - timedelta(days=1)

    this_q = [_quarter_label(fy_start, q, fiscal_start_month) for q in range(1, quarters + 1)]
    prior_q = [_quarter_label(prior_start, q, fiscal_start_month) for q in range(1, quarters + 1)]
    columns = this_q + ["YTD"] + prior_q + ["Prior YTD", "Change"]

    by_account: dict[str, dict] = {}
    for r in _monthly_by_account(store, tenant_id, prior_start, ytd_end):
        a = by_account.setdefault(r["account_id"], {"id": r["account_id"], "code": r["code"], "name": r["name"],
                                                    "cls": r["cls"], "months": defaultdict(lambda: ZERO)})
        a["months"][r["month"]] += r["amount"] or ZERO

    def months_of(start: date, q: int) -> list[str]:
        return [f"{_add_months(start, 3 * (q - 1) + i):%Y-%m}" for i in range(3)]

    def value_of(a: dict, col: str):
        m = a["months"]
        if col in this_q:
            keys = months_of(fy_start, this_q.index(col) + 1)
            keys = [k for k in keys if k <= f"{ytd_end:%Y-%m}"]
        elif col in prior_q:
            keys = months_of(prior_start, prior_q.index(col) + 1)
            keys = [k for k in keys if k <= f"{prior_ytd_end:%Y-%m}"]  # same months elapsed as this year
        elif col == "YTD":
            keys = [f"{_add_months(fy_start, i):%Y-%m}" for i in range(elapsed)]
        elif col == "Prior YTD":
            keys = [f"{_add_months(prior_start, i):%Y-%m}" for i in range(elapsed)]
        else:  # Change
            return value_of(a, "YTD") - value_of(a, "Prior YTD")
        return sum((m[k] for k in keys), ZERO)

    rows = _sections(by_account, columns, value_of)
    return _shape("pnl-quarterly", tenant_id, columns, rows, start_date=fy_start.isoformat(),
                  end_date=ytd_end.isoformat(), prior_start_date=prior_start.isoformat())


def _chosen_budget(store: SnapshotStore, tenant_id: str, fy_start: date, fy_end: date) -> dict | None:
    """The fiscal year's budget: an active one first, then the one with the most lines."""
    budgets = store.sql(tenant_id, """
        SELECT budget_id, any_value(budget_name) AS name, bool_or(coalesce(active, true)) AS active, count(*) AS n
        FROM budget WHERE period_date BETWEEN ? AND ? GROUP BY budget_id
        ORDER BY active DESC, n DESC, budget_id
    """, [fy_start, fy_end]).to_pylist()
    return budgets[0] if budgets else None


def budget_vs_actual(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """The fiscal year's budget against the ledger, year to date and for the full year."""
    if not store.current(tenant_id, "budget"):
        return None
    fy_start, fy_end = fiscal_year_bounds(today, fiscal_start_month)
    ytd_end = _add_months(_month_start(today), 1) - timedelta(days=1)
    chosen = _chosen_budget(store, tenant_id, fy_start, fy_end)
    if chosen is None:
        return None
    budget_rows = store.sql(tenant_id, """
        SELECT account_id, any_value(account_name) AS name,
               sum(CASE WHEN period_date <= ? THEN amount ELSE 0 END) AS ytd,
               sum(amount) AS full_year
        FROM budget WHERE budget_id = ? AND period_date BETWEEN ? AND ?
        GROUP BY account_id
    """, [ytd_end, chosen["budget_id"], fy_start, fy_end]).to_pylist()

    by_account: dict[str, dict] = {}
    if _has_ledger(store, tenant_id):
        for r in _monthly_by_account(store, tenant_id, fy_start, ytd_end):
            a = by_account.setdefault(r["account_id"], {"id": r["account_id"], "code": r["code"], "name": r["name"],
                                                        "cls": r["cls"], "actual": ZERO, "budget": ZERO, "full": ZERO})
            a["actual"] += r["amount"] or ZERO
    accounts_cls = _account_classes(store, tenant_id)
    for b in budget_rows:
        a = by_account.get(b["account_id"])
        if a is None:
            info = accounts_cls.get(b["account_id"], {})
            a = by_account[b["account_id"]] = {"id": b["account_id"], "code": info.get("code"),
                                               "name": info.get("name") or b["name"], "cls": info.get("cls", "Expense"),
                                               "actual": ZERO, "budget": ZERO, "full": ZERO}
        a["budget"] += b["ytd"] or ZERO
        a["full"] += b["full_year"] or ZERO

    columns = ["Budget YTD", "Actual YTD", "Over (under) budget", "% of budget YTD", "Full-year budget"]

    def value_of(a: dict, col: str):
        if col == "Budget YTD":
            return a["budget"]
        if col == "Actual YTD":
            return a["actual"]
        if col == "Over (under) budget":
            return a["actual"] - a["budget"]
        if col == "Full-year budget":
            return a["full"]
        return None  # filled below, after totals

    rows = _sections(by_account, columns, value_of)
    for row in rows:
        budget, actual = row.get("Budget YTD"), row.get("Actual YTD")
        row["% of budget YTD"] = round(actual / budget * 100, 1) if budget and actual is not None else None
    return _shape("budget-vs-actual", tenant_id, columns, rows, budget_id=chosen["budget_id"],
                  budget_name=chosen["name"], start_date=fy_start.isoformat(), end_date=ytd_end.isoformat())


def _account_classes(store: SnapshotStore, tenant_id: str) -> dict[str, dict]:
    """Account classification from the ledger (any connector), by account id."""
    if not _has_ledger(store, tenant_id):
        return {}
    rows = store.sql(tenant_id, """
        SELECT account_id, any_value(account_code) AS code, any_value(account_name) AS name,
               any_value(account_classification) AS cls
        FROM general_ledger GROUP BY account_id
    """).to_pylist()
    return {r["account_id"]: r for r in rows}


def by_contact(store: SnapshotStore, tenant_id: str, today: date, classification: str, months: int = 12) -> dict | None:
    """Revenue (or expense) by customer (or vendor) for the last ``months`` months, newest last."""
    if not _has_ledger(store, tenant_id):
        return None
    first = _add_months(_month_start(today), -(months - 1))
    last = _add_months(_month_start(today), 1) - timedelta(days=1)
    sign = "credit - debit" if classification == "Revenue" else "debit - credit"
    data = store.sql(tenant_id, f"""
        SELECT coalesce(contact_id, '') AS id, coalesce(any_value(contact_name), '') AS name,
               strftime(transaction_date, '%Y-%m') AS month, sum({sign}) AS amount
        FROM general_ledger
        WHERE account_classification = ? AND transaction_date BETWEEN ? AND ?
        GROUP BY coalesce(contact_id, ''), month
    """, [classification, first, last]).to_pylist()
    month_keys = [_add_months(first, i) for i in range(months)]
    columns = [f"{m:%b %Y}" for m in month_keys] + ["Total"]
    contacts: OrderedDict[str, dict] = OrderedDict()
    for r in data:
        c = contacts.setdefault(r["id"], {"name": r["name"], "months": defaultdict(lambda: ZERO)})
        c["months"][r["month"]] += r["amount"] or ZERO
    empty = "(no customer)" if classification == "Revenue" else "(no vendor)"
    rows, totals = [], {c: ZERO for c in columns}
    for cid, c in sorted(contacts.items(), key=lambda kv: -sum(kv[1]["months"].values())):
        values = {f"{m:%b %Y}": c["months"].get(f"{m:%Y-%m}", ZERO) for m in month_keys}
        values["Total"] = sum(values.values(), ZERO)
        for k, v in values.items():
            totals[k] += v
        rows.append(_row(c["name"] or empty, values, key=cid))
    rows.append(_row("TOTAL", totals, "summary"))
    name = "revenue-by-customer" if classification == "Revenue" else "expense-by-vendor"
    return _shape(name, tenant_id, columns, rows, start_date=first.isoformat(), end_date=last.isoformat())


def gross_margin_by_month(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Revenue, cost of goods sold, gross profit and gross margin % for each month of the fiscal year
    to date, and in total. Cost of goods sold is found by account type, not name. Other income is
    left out of revenue, as on the P&L's Gross Profit line."""
    if not _has_ledger(store, tenant_id):
        return None
    fy_start, ytd_end, months = _fiscal_months(today, fiscal_start_month)
    columns = _month_columns(months, _pnl_by_month(store, tenant_id, fy_start, ytd_end))

    def revenue(a):
        return a["revenue"] - a["other_income"]

    def gross(a):
        return revenue(a) - a["cogs"]

    rows = [
        _row("Revenue", {c: revenue(a) for c, a in columns.items()}, key="revenue"),
        _row("Cost of Goods Sold", {c: a["cogs"] for c, a in columns.items()}, key="cogs"),
        _row("Gross Profit", {c: gross(a) for c, a in columns.items()}, "summary", key="gross_profit"),
        _row("Gross Margin %", {c: _pct(gross(a), revenue(a)) for c, a in columns.items()}, "summary",
             key="gross_margin_pct"),
    ]
    return _shape("gross-margin-by-month", tenant_id, list(columns), rows, start_date=fy_start.isoformat(),
                  end_date=ytd_end.isoformat())


def expense_by_account(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Expenses per account for the last twelve months, largest first, with each one's share."""
    if not _has_ledger(store, tenant_id):
        return None
    first = _add_months(_month_start(today), -11)
    last = _add_months(_month_start(today), 1) - timedelta(days=1)
    data = store.sql(tenant_id, """
        SELECT account_id, any_value(account_code) AS code, any_value(account_name) AS name,
               sum(debit - credit) AS amount
        FROM general_ledger
        WHERE account_classification = 'Expense'
          AND transaction_date BETWEEN ? AND ?
        GROUP BY account_id
        ORDER BY amount DESC, account_id
    """, [first, last]).to_pylist()
    total = sum((d["amount"] or ZERO for d in data), ZERO)
    rows = [_row(_label(d["code"], d["name"]),
                 {"Amount": d["amount"] or ZERO, "% of Total": _pct(d["amount"] or ZERO, total)}, key=d["account_id"])
            for d in data]
    rows.append(_row("TOTAL", {"Amount": total, "% of Total": Decimal(100) if total else None}, "summary"))
    return _shape("expense-by-account", tenant_id, ["Amount", "% of Total"], rows,
                  start_date=first.isoformat(), end_date=last.isoformat())


def _trial_balance(store: SnapshotStore, tenant_id: str) -> list[dict] | None:
    """The latest trial balance's rows; None without one, or when it comes from a system whose
    account types are not in :data:`ACCOUNT_TYPES`."""
    try:
        _, table = store.read(tenant_id, "trial_balance")
    except KeyError:
        return None
    rows = table.to_pylist()
    if not rows or any(r["source_system"] not in ACCOUNT_TYPES for r in rows):
        return None
    return rows


def _aging_total(store: SnapshotStore, tenant_id: str, report_name: str) -> Decimal | None:
    """The Total column of a stored aging report's TOTAL row; None without the report."""
    table = report_table(store, tenant_id, report_name)
    if table is None:
        return None
    for row in table["rows"]:
        if row["Kind"] == "summary" and row["Line"].strip().upper() == "TOTAL":
            total = row.get("Total")
            return Decimal(str(total)) if total is not None else ZERO
    return None


def _current_balances(store: SnapshotStore, tenant_id: str) -> dict | None:
    """From the latest trial balance: each current asset and current liability account with its
    balance, their totals, and cash, receivables and payables (``None`` when a system without
    receivable or payable account types has no aging report to take them from)."""
    rows = _trial_balance(store, tenant_id)
    if rows is None:
        return None
    out = {"as_of": rows[0]["as_of"], "current_asset": [], "current_liability": [],
           "cash": ZERO, "receivable": ZERO, "payable": ZERO}
    groups = _account_groups(store, tenant_id) if rows[0]["source_system"] in BY_GROUP else {}
    for r in sorted(rows, key=lambda r: (r["account_code"] or "~", r["account_name"] or "")):
        source = r["source_system"]
        kind = _kind(source, r["account_type"], groups.get(r["account_id"]))
        debit_balance = (r["debit"] or ZERO) - (r["credit"] or ZERO)
        account = {"id": r["account_id"], "label": _label(r["account_code"], r["account_name"])}
        if _is(source, kind, "current_asset"):
            out["current_asset"].append({**account, "balance": debit_balance})
        if _is(source, kind, "current_liability"):
            out["current_liability"].append({**account, "balance": -debit_balance})
        if _is(source, kind, "cash"):
            out["cash"] += debit_balance
        if _is(source, kind, "receivable"):
            out["receivable"] += debit_balance
        if _is(source, kind, "payable"):
            out["payable"] -= debit_balance
    for group, report_name in AGING_REPORTS.items():
        if group not in ACCOUNT_TYPES.get(rows[0]["source_system"], {}):
            out[group] = _aging_total(store, tenant_id, report_name)
    out["current_assets"] = sum((a["balance"] for a in out["current_asset"]), ZERO)
    out["current_liabilities"] = sum((a["balance"] for a in out["current_liability"]), ZERO)
    return out


def current_quick_ratio(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Current ratio (current assets / current liabilities) and quick ratio ((cash + receivables) /
    current liabilities) from the latest trial balance."""
    b = _current_balances(store, tenant_id)
    if b is None:
        return None
    quick = b["cash"] + b["receivable"] if b["receivable"] is not None else None
    rows = [
        _row("Current Assets", {"Value": b["current_assets"]}, key="current_assets"),
        _row("Cash", {"Value": b["cash"]}, key="cash"),
        _row("Receivables", {"Value": b["receivable"]}, key="receivables"),
        _row("Current Liabilities", {"Value": b["current_liabilities"]}, key="current_liabilities"),
        _row("Current Ratio", {"Value": _ratio(b["current_assets"], b["current_liabilities"])}, "summary",
             key="current_ratio"),
        _row("Quick Ratio", {"Value": _ratio(quick, b["current_liabilities"])}, "summary", key="quick_ratio"),
    ]
    return _shape("current-quick-ratio", tenant_id, ["Value"], rows, as_of=b["as_of"].isoformat())


LEDGER_COLUMNS = (("Date", "text"), ("Type", "text"), ("Number", "text"), ("Account", "text"), ("Contact", "text"),
                  ("Memo", "text"), ("Debit", "money"), ("Credit", "money"), ("Amount", "money"))


def general_ledger(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Every ledger line of the fiscal year to date, by account (code, then name) and date. Amount is
    debit minus credit; Key is the account id and Section its classification."""
    if not _has_ledger(store, tenant_id):
        return None
    fy_start, ytd_end, _ = _fiscal_months(today, fiscal_start_month)
    lines = store.sql(tenant_id, """
        SELECT transaction_date, transaction_type, doc_number, account_id, account_code, account_name,
               account_classification, contact_name, memo, debit, credit, amount
        FROM general_ledger
        WHERE transaction_date BETWEEN ? AND ?
        ORDER BY account_code NULLS LAST, account_name, account_id, transaction_date, transaction_id, line_item_id
    """, [fy_start, ytd_end]).to_pylist()
    rows = [{"Date": r["transaction_date"].isoformat(), "Type": r["transaction_type"], "Number": r["doc_number"] or "",
             "Account": _label(r["account_code"], r["account_name"]), "Contact": r["contact_name"] or "",
             "Memo": r["memo"] or "", "Debit": float(r["debit"]), "Credit": float(r["credit"]),
             "Amount": float(r["amount"]), "Key": r["account_id"], "Section": r["account_classification"] or "",
             "Kind": "data"} for r in lines]
    return {
        "tenant_id": tenant_id,
        "table": "general-ledger",
        "start_date": fy_start.isoformat(),
        "end_date": ytd_end.isoformat(),
        "columns": [{"name": n, "type": t} for n, t in LEDGER_COLUMNS] + [{"name": h, "type": "text"} for h in HELPERS],
        "rows": rows,
    }


# Cash flow rows that are balances at a point in time, not flows: QuickBooks marks them with these
# row groups. The labels are the fallback for a report stored without groups.
_OPENING_CASH = ("BeginningCash", re.compile(r"^\s*cash at (the )?beginning of", re.IGNORECASE))
_CLOSING_CASH = ("EndingCash", re.compile(r"^\s*cash at (the )?end of", re.IGNORECASE))


def cash_flow_quarterly(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """The stored monthly cash flow statement rolled up into fiscal quarters, through ``today``'s
    month. Flows add up over a quarter's months; cash at the beginning of the period is the
    quarter's first month's and cash at the end its last month's, since those are balances."""
    info = latest_report(store, tenant_id, "CashFlow")
    if info is None:
        return None
    _, table = store.read(tenant_id, "report_cells", info.snapshot_id)
    cells = table.to_pylist()
    months: dict[int, tuple[date, date]] = {}  # column index -> the month it covers
    for c in cells:
        start, end = c["column_start"], c["column_end"]
        if start and end and (start.year, start.month) == (end.year, end.month) and start <= today:
            months[c["column_index"]] = (start, end)
    if not months:
        return None
    quarters: OrderedDict[str, list[int]] = OrderedDict()
    for index, (start, _) in sorted(months.items(), key=lambda kv: kv[1]):
        fy_start, _ = fiscal_year_bounds(start, fiscal_start_month)
        q = ((start.year - fy_start.year) * 12 + start.month - fy_start.month) // 3 + 1
        quarters.setdefault(_quarter_label(fy_start, q, fiscal_start_month), []).append(index)

    by_row: OrderedDict[int, dict] = OrderedDict()
    for c in sorted(cells, key=lambda c: (c["row_index"], c["column_index"])):
        by_row.setdefault(c["row_index"], {"cell": c, "amounts": {}})["amounts"][c["column_index"]] = c["value_amount"]
    rows = []
    for r in by_row.values():
        c, amounts = r["cell"], r["amounts"]
        label, group = c["row_label"] or "", c["row_group"] or ""
        opening = group == _OPENING_CASH[0] or bool(_OPENING_CASH[1].match(label))
        closing = group == _CLOSING_CASH[0] or bool(_CLOSING_CASH[1].match(label))
        values = {}
        for title, indexes in quarters.items():
            if opening:
                values[title] = amounts.get(indexes[0])
            elif closing:
                values[title] = amounts.get(indexes[-1])
            else:
                present = [amounts[i] for i in indexes if amounts.get(i) is not None]
                values[title] = sum(present, ZERO) if present else None
        path = c["row_path"] or ""
        depth = len(path.split(" > ")) if path else 0
        if c["row_kind"] == "summary":
            depth = max(depth - 1, 0)
        rows.append(_row("  " * depth + label, values, c["row_kind"], key=c["row_ref"] or "", section=path))
    columns = list(quarters)
    return _shape("cash-flow-quarterly", tenant_id, columns, _with_section_headings(rows, columns),
                  start_date=min(s for s, _ in months.values()).isoformat(),
                  end_date=max(e for _, e in months.values()).isoformat(), report_snapshot_id=info.snapshot_id)


def net_income_by_month(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Revenue, expenses and net income for every month of the fiscal year to date (zero for a month
    without activity), and in total."""
    if not _has_ledger(store, tenant_id):
        return None
    fy_start, ytd_end, months = _fiscal_months(today, fiscal_start_month)
    columns = _month_columns(months, _pnl_by_month(store, tenant_id, fy_start, ytd_end))
    rows = [
        _row("Revenue", {c: a["revenue"] for c, a in columns.items()}, key="revenue"),
        _row("Expenses", {c: a["expenses"] for c, a in columns.items()}, key="expenses"),
        _row("Net Income", {c: a["revenue"] - a["expenses"] for c, a in columns.items()}, "summary",
             key="net_income"),
    ]
    return _shape("net-income-by-month", tenant_id, list(columns), rows, start_date=fy_start.isoformat(),
                  end_date=ytd_end.isoformat())


def operating_margin_by_month(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Operating income over revenue for every month of the fiscal year to date, and in total.
    Other income is left out of revenue and other expense out of expenses (by account type), so this
    is not the net margin."""
    if not _has_ledger(store, tenant_id):
        return None
    fy_start, ytd_end, months = _fiscal_months(today, fiscal_start_month)
    columns = _month_columns(months, _pnl_by_month(store, tenant_id, fy_start, ytd_end))

    def revenue(a):
        return a["revenue"] - a["other_income"]

    def expenses(a):
        return a["expenses"] - a["other_expense"]

    rows = [
        _row("Revenue", {c: revenue(a) for c, a in columns.items()}, key="revenue"),
        _row("Operating Expenses", {c: expenses(a) for c, a in columns.items()}, key="operating_expenses"),
        _row("Operating Income", {c: revenue(a) - expenses(a) for c, a in columns.items()}, "summary",
             key="operating_income"),
        _row("Operating Margin %", {c: _pct(revenue(a) - expenses(a), revenue(a)) for c, a in columns.items()},
             "summary", key="operating_margin"),
    ]
    return _shape("operating-margin-by-month", tenant_id, list(columns), rows, start_date=fy_start.isoformat(),
                  end_date=ytd_end.isoformat())


def working_capital(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Current assets less current liabilities from the latest trial balance, account by account."""
    b = _current_balances(store, tenant_id)
    if b is None:
        return None
    rows = []
    for group, total, title in (("current_asset", "current_assets", "Current Assets"),
                                ("current_liability", "current_liabilities", "Current Liabilities")):
        rows.append(_row(title, {"Value": None}, "header", section=title))
        rows += [_row("  " + a["label"], {"Value": a["balance"]}, key=a["id"], section=title) for a in b[group]]
        rows.append(_row(f"Total {title}", {"Value": b[total]}, "summary", key=total, section=title))
    rows.append(_row("Working Capital", {"Value": b["current_assets"] - b["current_liabilities"]}, "summary",
                     key="working_capital"))
    return _shape("working-capital", tenant_id, ["Value"], rows, as_of=b["as_of"].isoformat())


def dso_dpo(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Days sales outstanding (receivables / average daily revenue) and days payable outstanding
    (payables / average daily cost of goods sold) over the fiscal year to date. Balances come from
    the latest trial balance. Revenue leaves out other income. A company without cost of goods sold
    uses all its expenses as the cost base, and the row says so."""
    b = _current_balances(store, tenant_id)
    if b is None or not _has_ledger(store, tenant_id):
        return None
    fy_start, ytd_end, months = _fiscal_months(today, fiscal_start_month)
    year = _month_columns(months, _pnl_by_month(store, tenant_id, fy_start, ytd_end))["Total"]
    days = (ytd_end - fy_start).days + 1
    revenue = year["revenue"] - year["other_income"]
    if year["cogs"]:
        cost, cost_label = year["cogs"], f"Cost of Goods Sold, fiscal year to date ({days} days)"
    else:
        cost, cost_label = year["expenses"], f"Cost base: all expenses, fiscal year to date ({days} days)"

    def days_outstanding(balance, flow):
        return round(balance / (flow / days), 1) if balance is not None and flow else None

    rows = [
        _row("Accounts Receivable", {"Value": b["receivable"]}, key="ar_balance"),
        _row(f"Revenue, fiscal year to date ({days} days)", {"Value": revenue}, key="revenue"),
        _row("Days Sales Outstanding (DSO)", {"Value": days_outstanding(b["receivable"], revenue)}, "summary",
             key="dso"),
        _row("Accounts Payable", {"Value": b["payable"]}, key="ap_balance"),
        _row(cost_label, {"Value": cost}, key="cost_base"),
        _row("Days Payable Outstanding (DPO)", {"Value": days_outstanding(b["payable"], cost)}, "summary", key="dpo"),
    ]
    return _shape("dso-dpo", tenant_id, ["Value"], rows, as_of=b["as_of"].isoformat(),
                  start_date=fy_start.isoformat(), end_date=ytd_end.isoformat(), days=days)


def budget_vs_actual_by_month(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Budget, actual and variance (actual - budget) for revenue, expenses and net income: every
    month of the fiscal year to date, year to date, and the full-year budget in a column of its own.
    Each budget line counts as revenue or expense by its account's classification, as in
    :func:`budget_vs_actual`."""
    if not store.current(tenant_id, "budget"):
        return None
    fy_start, fy_end = fiscal_year_bounds(today, fiscal_start_month)
    _, ytd_end, months = _fiscal_months(today, fiscal_start_month)
    chosen = _chosen_budget(store, tenant_id, fy_start, fy_end)
    if chosen is None:
        return None
    lines = store.sql(tenant_id, """
        SELECT account_id, strftime(period_date, '%Y-%m') AS month, sum(amount) AS amount
        FROM budget WHERE budget_id = ? AND period_date BETWEEN ? AND ?
        GROUP BY account_id, month
    """, [chosen["budget_id"], fy_start, fy_end]).to_pylist()
    classes = _account_classes(store, tenant_id)
    budget: defaultdict = defaultdict(lambda: defaultdict(lambda: ZERO))
    full_year: defaultdict = defaultdict(lambda: ZERO)
    for line in lines:
        cls = classes.get(line["account_id"], {}).get("cls", "Expense")
        if cls not in ("Revenue", "Expense"):
            continue
        section = "revenue" if cls == "Revenue" else "expenses"
        budget[line["month"]][section] += line["amount"] or ZERO
        full_year[section] += line["amount"] or ZERO
    actual = _pnl_by_month(store, tenant_id, fy_start, ytd_end) if _has_ledger(store, tenant_id) \
        else defaultdict(lambda: defaultdict(lambda: ZERO))
    budget_cols = _month_columns(months, budget, total="YTD")
    actual_cols = _month_columns(months, actual, total="YTD")
    columns = list(budget_cols) + ["Full-year budget"]

    def amount(a, section):
        return a["revenue"] - a["expenses"] if section == "net" else a[section]

    rows = []
    for section, title in (("revenue", "Revenue"), ("expenses", "Expenses"), ("net", "Net Income")):
        planned = {c: amount(a, section) for c, a in budget_cols.items()}
        done = {c: amount(a, section) for c, a in actual_cols.items()}
        rows.append(_row(title, {c: None for c in columns}, "header", section=title))
        rows.append(_row("  Budget", {**planned, "Full-year budget": amount(full_year, section)},
                         key=f"{section}-budget", section=title))
        rows.append(_row("  Actual", {**done, "Full-year budget": None}, key=f"{section}-actual", section=title))
        rows.append(_row("  Variance (Actual - Budget)", {**{c: done[c] - planned[c] for c in planned},
                                                         "Full-year budget": None},
                         "summary", key=f"{section}-variance", section=title))
    return _shape("budget-vs-actual-by-month", tenant_id, columns, rows, budget_id=chosen["budget_id"],
                  budget_name=chosen["name"], start_date=fy_start.isoformat(), end_date=ytd_end.isoformat())


DOCUMENT_COLUMNS = (("Date", "text"), ("Type", "text"), ("Number", "text"), ("Contact", "text"),
                    ("Status", "text"), ("Due Date", "text"), ("Total", "money"), ("Paid", "money"),
                    ("Outstanding", "money"), ("Currency", "text"))


def transaction_list(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Every document of the fiscal year to date, latest last."""
    if not store.current(tenant_id, "documents"):
        return None
    fy_start, ytd_end, _ = _fiscal_months(today, fiscal_start_month)
    documents = store.sql(tenant_id, """
        SELECT document_date, document_type, document_number, contact_name, status, due_date,
               total, amount_paid, amount_due, currency, document_id
        FROM documents
        WHERE document_date BETWEEN ? AND ?
        ORDER BY document_date, document_type, document_number, document_id
    """, [fy_start, ytd_end]).to_pylist()
    rows = []
    for document in documents:
        rows.append({
            "Date": document["document_date"].isoformat(),
            "Type": document["document_type"],
            "Number": document["document_number"] or "",
            "Contact": document["contact_name"] or "",
            "Status": document["status"] or "",
            "Due Date": document["due_date"].isoformat() if document["due_date"] else "",
            "Total": float(document["total"] or ZERO),
            "Paid": None if document["amount_paid"] is None else float(document["amount_paid"]),
            "Outstanding": None if document["amount_due"] is None else float(document["amount_due"]),
            "Currency": document["currency"] or "",
            "Key": document["document_id"], "Section": document["document_type"], "Kind": "data",
        })
    if not rows:
        return None
    return {
        "tenant_id": tenant_id, "table": "transaction-list",
        "start_date": fy_start.isoformat(), "end_date": ytd_end.isoformat(),
        "columns": [{"name": n, "type": t} for n, t in DOCUMENT_COLUMNS] + [{"name": h, "type": "text"}
                                                                         for h in HELPERS],
        "rows": rows,
    }


def _cash_accounts(store: SnapshotStore, tenant_id: str) -> tuple[list[dict], Decimal, date, str] | None:
    """The trial balance's cash and bank accounts, their total, its date and the source system."""
    rows = _trial_balance(store, tenant_id)
    if rows is None:
        return None
    source = rows[0]["source_system"]
    groups = _account_groups(store, tenant_id) if source in BY_GROUP else {}
    accounts = []
    for row in sorted(rows, key=lambda r: (r["account_code"] or "~", r["account_name"] or "")):
        kind = _kind(source, row["account_type"], groups.get(row["account_id"]))
        if not _is(source, kind, "cash"):
            continue
        balance = (row["debit"] or ZERO) - (row["credit"] or ZERO)
        accounts.append({"id": row["account_id"], "label": _label(row["account_code"], row["account_name"]),
                         "balance": balance})
    if not accounts:
        return None
    return accounts, sum((a["balance"] for a in accounts), ZERO), rows[0]["as_of"], source


def cash_movement(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Cash and bank receipts, payments and balances by month, then each account's latest balance.

    This is a movement summary, not a classified operating/investing/financing statement: the
    accounting systems other than QuickBooks do not give one.
    """
    if not _has_ledger(store, tenant_id):
        return None
    cash = _cash_accounts(store, tenant_id)
    if cash is None:
        return None
    accounts, total_balance, as_of, source = cash
    fy_start, ytd_end, months = _fiscal_months(today, fiscal_start_month)
    placeholders = ",".join("?" for _ in accounts)
    ids = [a["id"] for a in accounts]
    movement = store.sql(tenant_id, f"""
        SELECT strftime(transaction_date, '%Y-%m') AS ym, sum(debit) AS receipts, sum(credit) AS payments
        FROM general_ledger
        WHERE source_system = ? AND account_id IN ({placeholders}) AND transaction_date <= ?
        GROUP BY 1
    """, [source, *ids, as_of]).to_pylist()
    by_month = {r["ym"]: (r["receipts"] or ZERO, r["payments"] or ZERO) for r in movement}
    all_receipts = sum((v[0] for v in by_month.values()), ZERO)
    all_payments = sum((v[1] for v in by_month.values()), ZERO)
    anchor = total_balance - all_receipts + all_payments
    # The anchor is the balance before the first ledger month (which can be earlier than this fiscal
    # year), so bring it forward over the months before the fiscal year starts.
    fy_key = f"{fy_start:%Y-%m}"
    before = sum((receipts - payments for key, (receipts, payments) in by_month.items() if key < fy_key), ZERO)
    columns = ["Opening", "Receipts", "Payments", "Net movement", "Closing"]
    rows = [_row("Cash movement", {c: None for c in columns}, "header", section="Cash movement")]
    running = anchor + before
    totals = {"Receipts": ZERO, "Payments": ZERO, "Net movement": ZERO}
    first_opening = None
    for month in months:
        key = f"{month:%Y-%m}"
        receipts, payments = by_month.get(key, (ZERO, ZERO))
        opening, closing = running, running + receipts - payments
        if first_opening is None:
            first_opening = opening
        total = receipts - payments
        totals["Receipts"] += receipts
        totals["Payments"] += payments
        totals["Net movement"] += total
        rows.append(_row(f"{month:%b %Y}", {"Opening": opening, "Receipts": receipts, "Payments": payments,
                                            "Net movement": total, "Closing": closing}, key=key,
                         section="Cash movement"))
        running = closing
    rows.append(_row("Total", {"Opening": first_opening, **totals, "Closing": running}, "summary",
                     key="total", section="Cash movement"))
    rows.append(_row("Cash and bank accounts", {c: None for c in columns}, "header", section="Cash and bank accounts"))
    for account in accounts:
        rows.append(_row("  " + account["label"], {"Opening": None, "Receipts": None, "Payments": None,
                                                    "Net movement": None, "Closing": account["balance"]},
                         key=account["id"], section="Cash and bank accounts"))
    rows.append(_row("Total cash and bank", {"Opening": None, "Receipts": None, "Payments": None,
                                             "Net movement": None, "Closing": total_balance}, "summary",
                     key="cash_total", section="Cash and bank accounts"))
    return _shape("cash-movement", tenant_id, columns, rows, as_of=as_of.isoformat(),
                  start_date=fy_start.isoformat(), end_date=ytd_end.isoformat())


def segment_pnl(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Revenue, expenses and net income by class, department and location, where the ledger has them."""
    if not _has_ledger(store, tenant_id):
        return None
    fy_start, _, _ = _fiscal_months(today, fiscal_start_month)
    _, ytd_end, _ = _fiscal_months(today, fiscal_start_month)
    lines = store.sql(tenant_id, """
        SELECT class_id, any_value(class_name) AS class_name,
               department_id, any_value(department_name) AS department_name,
               location_id, any_value(location_name) AS location_name,
               account_classification AS cls,
               sum(CASE WHEN account_classification = 'Revenue' THEN credit - debit ELSE debit - credit END) AS amount
        FROM general_ledger
        WHERE transaction_date BETWEEN ? AND ? AND account_classification IN ('Revenue', 'Expense')
        GROUP BY class_id, department_id, location_id, account_classification
    """, [fy_start, ytd_end]).to_pylist()
    dimensions = (
        ("Class", "class_id", "class_name", "class"),
        ("Department", "department_id", "department_name", "department"),
        ("Location", "location_id", "location_name", "location"),
    )
    rows = []
    any_segment = False
    columns = ["Revenue", "Expenses", "Net income"]
    for title, id_field, name_field, key_prefix in dimensions:
        segments: dict[str, dict] = {}
        for line in lines:
            segment_id = line[id_field]
            if segment_id in (None, "") and line["cls"] not in ("Revenue", "Expense"):
                continue
            key = str(segment_id or "")
            segment = segments.setdefault(key, {"name": line[name_field] or "Unassigned", "Revenue": ZERO,
                                                "Expense": ZERO})
            segment["Revenue" if line["cls"] == "Revenue" else "Expense"] += line["amount"] or ZERO
        if not any(key for key in segments):
            continue
        any_segment = True
        rows.append(_row(title, {c: None for c in columns}, "header", section=title))
        total = {"Revenue": ZERO, "Expenses": ZERO, "Net income": ZERO}
        for key, segment in sorted(segments.items(), key=lambda item: item[1]["name"].lower()):
            revenue, expenses = segment["Revenue"], segment["Expense"]
            net = revenue - expenses
            total["Revenue"] += revenue
            total["Expenses"] += expenses
            total["Net income"] += net
            rows.append(_row("  " + segment["name"], {"Revenue": revenue, "Expenses": expenses, "Net income": net},
                             key=f"{key_prefix}:{key}", section=title))
        rows.append(_row(f"Total {title}", total, "summary", key=f"{key_prefix}:total", section=title))
    if not any_segment:
        return None
    all_revenue = sum((line["amount"] or ZERO for line in lines if line["cls"] == "Revenue"), ZERO)
    all_expenses = sum((line["amount"] or ZERO for line in lines if line["cls"] == "Expense"), ZERO)
    rows.append(_row("Total", {"Revenue": all_revenue, "Expenses": all_expenses,
                               "Net income": all_revenue - all_expenses}, "summary", key="total"))
    return _shape("segment-pnl", tenant_id, columns, rows, start_date=fy_start.isoformat(),
                  end_date=ytd_end.isoformat())


def analysis_table(store: SnapshotStore, tenant_id: str, name: str, today: date,
                   fiscal_start_month: int) -> dict | None:
    if name == "pnl-quarterly":
        return pnl_quarterly(store, tenant_id, today, fiscal_start_month)
    if name == "budget-vs-actual":
        return budget_vs_actual(store, tenant_id, today, fiscal_start_month)
    if name == "revenue-by-customer":
        return by_contact(store, tenant_id, today, "Revenue")
    if name == "expense-by-vendor":
        return by_contact(store, tenant_id, today, "Expense")
    if name == "gross-margin-by-month":
        return gross_margin_by_month(store, tenant_id, today, fiscal_start_month)
    if name == "expense-by-account":
        return expense_by_account(store, tenant_id, today, fiscal_start_month)
    if name == "current-quick-ratio":
        return current_quick_ratio(store, tenant_id, today, fiscal_start_month)
    if name == "general-ledger":
        return general_ledger(store, tenant_id, today, fiscal_start_month)
    if name == "cash-flow-quarterly":
        return cash_flow_quarterly(store, tenant_id, today, fiscal_start_month)
    if name == "net-income-by-month":
        return net_income_by_month(store, tenant_id, today, fiscal_start_month)
    if name == "operating-margin-by-month":
        return operating_margin_by_month(store, tenant_id, today, fiscal_start_month)
    if name == "working-capital":
        return working_capital(store, tenant_id, today, fiscal_start_month)
    if name == "dso-dpo":
        return dso_dpo(store, tenant_id, today, fiscal_start_month)
    if name == "budget-vs-actual-by-month":
        return budget_vs_actual_by_month(store, tenant_id, today, fiscal_start_month)
    if name == "transaction-list":
        return transaction_list(store, tenant_id, today, fiscal_start_month)
    if name == "cash-movement":
        return cash_movement(store, tenant_id, today, fiscal_start_month)
    if name == "segment-pnl":
        return segment_pnl(store, tenant_id, today, fiscal_start_month)
    raise KeyError(name)
