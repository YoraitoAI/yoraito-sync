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

import re
from collections import OrderedDict, defaultdict
from datetime import date, timedelta
from decimal import Decimal

from yoraito_core.storage import SnapshotStore

from .report_tables import _with_section_headings, latest_report, report_table

ANALYSES = ("pnl-quarterly", "budget-vs-actual", "revenue-by-customer", "expense-by-vendor",
            "gross-margin-by-month", "expense-by-account", "current-quick-ratio", "general-ledger",
            "cash-flow-quarterly", "net-income-by-month", "operating-margin-by-month", "working-capital",
            "dso-dpo", "budget-vs-actual-by-month")
HELPERS = ("Key", "Section", "Kind")
ZERO = Decimal(0)

# Account types by what they are, per accounting system (the ``source_system`` and
# ``account_type`` on trial balance and ledger rows): QuickBooks' AccountType names, Xero's Type
# codes, Zoho's lowercase account types. A system missing here gets no balance sheet tables, since
# its current and non-current accounts cannot be told apart.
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
}
# Where receivables and payables come from for a system without an account type for them.
AGING_REPORTS = {"receivable": "AgedReceivables", "payable": "AgedPayables"}


def _is(source_system: str | None, account_type: str | None, group: str) -> bool:
    return account_type in ACCOUNT_TYPES.get(source_system or "", {}).get(group, ())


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
               any_value(account_type) AS type,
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
        if r["cls"] == "Revenue":
            month["revenue"] += amount
            if _is(r["source"], r["type"], "other_income"):
                month["other_income"] += amount
        else:
            month["expenses"] += amount
            for group in ("cogs", "other_expense"):
                if _is(r["source"], r["type"], group):
                    month[group] += amount
    return out


def _month_columns(months: list[date], pnl: defaultdict) -> dict[str, defaultdict]:
    """``{"Jan 2026": amounts, ..., "Total": amounts}``: every month, empty ones included, then the
    sum of them all."""
    columns: dict[str, defaultdict] = {}
    total: defaultdict = defaultdict(lambda: ZERO)
    for m in months:
        amounts = pnl[f"{m:%Y-%m}"]
        columns[f"{m:%b %Y}"] = amounts
        for k, v in amounts.items():
            total[k] += v
    columns["Total"] = total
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


def budget_vs_actual(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """The fiscal year's budget against the ledger, year to date and for the full year."""
    if not store.current(tenant_id, "budget"):
        return None
    fy_start, fy_end = fiscal_year_bounds(today, fiscal_start_month)
    ytd_end = _add_months(_month_start(today), 1) - timedelta(days=1)
    budgets = store.sql(tenant_id, """
        SELECT budget_id, any_value(budget_name) AS name, bool_or(coalesce(active, true)) AS active, count(*) AS n
        FROM budget WHERE period_date BETWEEN ? AND ? GROUP BY budget_id
        ORDER BY active DESC, n DESC, budget_id
    """, [fy_start, fy_end]).to_pylist()
    if not budgets:
        return None
    chosen = budgets[0]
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
    for r in sorted(rows, key=lambda r: (r["account_code"] or "~", r["account_name"] or "")):
        source, kind = r["source_system"], r["account_type"]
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
        if group not in ACCOUNT_TYPES[rows[0]["source_system"]]:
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
    """Net income by month: revenue, expenses, and net income for each month."""
    if not _has_ledger(store, tenant_id):
        return None
    fy_start, _ = fiscal_year_bounds(today, fiscal_start_month)
    ytd_end = _add_months(_month_start(today), 1) - timedelta(days=1)
    by_month: dict[str, dict] = {}
    for r in _monthly_by_account(store, tenant_id, fy_start, ytd_end):
        m = by_month.setdefault(r["month"], {"revenue": ZERO, "expenses": ZERO})
        if r["cls"] == "Revenue":
            m["revenue"] += r["amount"] or ZERO
        else:
            m["expenses"] += r["amount"] or ZERO
    months = sorted(by_month.keys())
    columns = [f"{date(int(m[:4]), int(m[5:7]), 1):%b %Y}" for m in months]
    revenue_row = {"Line": "Revenue"}
    expense_row = {"Line": "Expenses"}
    net_row = {"Line": "Net Income"}
    for i, m in enumerate(months):
        col = columns[i]
        rev = by_month[m]["revenue"]
        exp = by_month[m]["expenses"]
        revenue_row[col] = rev
        expense_row[col] = exp
        net_row[col] = rev - exp
    rev_total = sum((revenue_row.get(c, ZERO) or ZERO for c in columns), ZERO)
    exp_total = sum((expense_row.get(c, ZERO) or ZERO for c in columns), ZERO)
    revenue_row["Total"] = rev_total
    expense_row["Total"] = exp_total
    net_row["Total"] = rev_total - exp_total
    columns_total = columns + ["Total"]
    rows = [
        _row("Revenue", {c: revenue_row.get(c) for c in columns_total}, key="revenue"),
        _row("Expenses", {c: expense_row.get(c) for c in columns_total}, key="expenses"),
        _row("Net Income", {c: net_row.get(c) for c in columns_total}, "summary", key="net_income"),
    ]
    return _shape("net-income-by-month", tenant_id, columns_total, rows,
                  start_date=f"{months[0][:4]}-{months[0][5:7]}-01" if months else None,
                  end_date=f"{months[-1][:4]}-{months[-1][5:7]}-01" if months else None)


def operating_margin_by_month(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Operating margin percentage by month."""
    if not _has_ledger(store, tenant_id):
        return None
    fy_start, _ = fiscal_year_bounds(today, fiscal_start_month)
    ytd_end = _add_months(_month_start(today), 1) - timedelta(days=1)
    by_month: dict[str, dict] = {}
    for r in _monthly_by_account(store, tenant_id, fy_start, ytd_end):
        m = by_month.setdefault(r["month"], {"revenue": ZERO, "expenses": ZERO})
        if r["cls"] == "Revenue":
            m["revenue"] += r["amount"] or ZERO
        else:
            m["expenses"] += r["amount"] or ZERO
    months = sorted(by_month.keys())
    columns = [f"{date(int(m[:4]), int(m[5:7]), 1):%b %Y}" for m in months]
    margin_row = {"Line": "Operating Margin %"}
    for i, m in enumerate(months):
        rev = by_month[m]["revenue"]
        exp = by_month[m]["expenses"]
        om = round((rev - exp) / rev * 100, 1) if rev else None
        margin_row[columns[i]] = om
    rev_total = sum((by_month[m]["revenue"] for m in months), ZERO)
    exp_total = sum((by_month[m]["expenses"] for m in months), ZERO)
    om_total = round((rev_total - exp_total) / rev_total * 100, 1) if rev_total else None
    margin_row["Total"] = om_total
    columns_total = columns + ["Total"]
    rows = [_row("Operating Margin %", {c: margin_row.get(c) for c in columns_total}, "summary", key="operating_margin")]
    return _shape("operating-margin-by-month", tenant_id, columns_total, rows,
                  start_date=f"{months[0][:4]}-{months[0][5:7]}-01" if months else None,
                  end_date=f"{months[-1][:4]}-{months[-1][5:7]}-01" if months else None)


def working_capital(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Working capital: current assets, current liabilities, and working capital."""
    if not _has_ledger(store, tenant_id):
        return None
    data = store.sql(tenant_id, """
        SELECT account_classification, sum(debit - credit) AS balance
        FROM general_ledger
        GROUP BY account_classification
    """).to_pylist()
    assets = sum((d["balance"] or 0 for d in data if d["account_classification"] == "Asset"), Decimal(0))
    liabilities = sum((d["balance"] or 0 for d in data if d["account_classification"] == "Liability"), Decimal(0))
    equity = sum((d["balance"] or 0 for d in data if d["account_classification"] == "Equity"), Decimal(0))
    wc = assets - liabilities
    columns = ["Value"]
    rows = [
        _row("Total Assets", {"Value": assets}, key="total_assets"),
        _row("Total Liabilities", {"Value": liabilities}, key="total_liabilities"),
        _row("Total Equity", {"Value": equity}, key="total_equity"),
        _row("Working Capital", {"Value": wc}, "summary", key="working_capital"),
    ]
    return _shape("working-capital", tenant_id, columns, rows)


def dso_dpo(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Days Sales Outstanding and Days Payable Outstanding."""
    if not _has_ledger(store, tenant_id):
        return None
    fy_start, _ = fiscal_year_bounds(today, fiscal_start_month)
    ytd_end = _add_months(_month_start(today), 1) - timedelta(days=1)
    revenue = store.sql(tenant_id, """
        SELECT sum(credit - debit) AS total FROM general_ledger
        WHERE account_classification = 'Revenue' AND transaction_date BETWEEN ? AND ?
    """, [fy_start, ytd_end]).to_pylist()
    rev_total = revenue[0]["total"] if revenue and revenue[0]["total"] else Decimal(0)
    cogs = store.sql(tenant_id, """
        SELECT sum(debit - credit) AS total FROM general_ledger
        WHERE account_classification = 'Expense' AND transaction_date BETWEEN ? AND ?
    """, [fy_start, ytd_end]).to_pylist()
    cogs_total = cogs[0]["total"] if cogs and cogs[0]["total"] else Decimal(0)
    ar = store.sql(tenant_id, """
        SELECT sum(debit - credit) AS total FROM general_ledger
        WHERE account_classification = 'Asset'
    """).to_pylist()
    ar_balance = ar[0]["total"] if ar and ar[0]["total"] else Decimal(0)
    ap = store.sql(tenant_id, """
        SELECT sum(debit - credit) AS total FROM general_ledger
        WHERE account_classification = 'Liability'
    """).to_pylist()
    ap_balance = ap[0]["total"] if ap and ap[0]["total"] else Decimal(0)
    days = (ytd_end - fy_start).days + 1
    dso = round(ar_balance / (rev_total / days) * 365, 1) if rev_total else None
    dpo = round(ap_balance / (cogs_total / days) * 365, 1) if cogs_total else None
    columns = ["Value"]
    rows = [
        _row("Accounts Receivable", {"Value": ar_balance}, key="ar_balance"),
        _row("Accounts Payable", {"Value": ap_balance}, key="ap_balance"),
        _row("Revenue (period)", {"Value": rev_total}, key="revenue"),
        _row("COGS (period)", {"Value": cogs_total}, key="cogs"),
        _row("Days Sales Outstanding (DSO)", {"Value": dso}, "summary", key="dso"),
        _row("Days Payable Outstanding (DPO)", {"Value": dpo}, "summary", key="dpo"),
    ]
    return _shape("dso-dpo", tenant_id, columns, rows)


def budget_vs_actual_by_month(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Budget vs. actual by month: monthly breakdown instead of YTD."""
    if not store.current(tenant_id, "budget"):
        return None
    fy_start, fy_end = fiscal_year_bounds(today, fiscal_start_month)
    ytd_end = _add_months(_month_start(today), 1) - timedelta(days=1)
    budgets = store.sql(tenant_id, """
        SELECT budget_id, any_value(budget_name) AS name, bool_or(coalesce(active, true)) AS active, count(*) AS n
        FROM budget WHERE period_date BETWEEN ? AND ? GROUP BY budget_id
        ORDER BY active DESC, n DESC, budget_id
    """, [fy_start, fy_end]).to_pylist()
    if not budgets:
        return None
    chosen = budgets[0]
    budget_rows = store.sql(tenant_id, """
        SELECT account_id, any_value(account_name) AS name, period_date, amount
        FROM budget WHERE budget_id = ? AND period_date BETWEEN ? AND ?
        GROUP BY account_id, period_date, amount
    """, [chosen["budget_id"], fy_start, fy_end]).to_pylist()

    by_month: dict[str, dict] = {}
    for b in budget_rows:
        m = b["period_date"][:7] if isinstance(b["period_date"], str) else f"{b['period_date']:%Y-%m}"
        by_month.setdefault(m, {"budget": ZERO, "actual": ZERO})
        by_month[m]["budget"] += b["amount"] or ZERO

    if _has_ledger(store, tenant_id):
        for r in _monthly_by_account(store, tenant_id, fy_start, ytd_end):
            m = r["month"]
            by_month.setdefault(m, {"budget": ZERO, "actual": ZERO})
            by_month[m]["actual"] += r["amount"] or ZERO

    months = sorted(by_month.keys())
    columns = [f"{date(int(m[:4]), int(m[5:7]), 1):%b %Y}" for m in months] + ["Total"]
    budget_row = {"Line": "Budget"}
    actual_row = {"Line": "Actual"}
    variance_row = {"Line": "Variance"}
    for i, m in enumerate(months):
        col = columns[i]
        budget_row[col] = by_month[m]["budget"]
        actual_row[col] = by_month[m]["actual"]
        variance_row[col] = by_month[m]["actual"] - by_month[m]["budget"]
    budget_total = sum((budget_row.get(c, ZERO) or ZERO for c in columns[:-1]), ZERO)
    actual_total = sum((actual_row.get(c, ZERO) or ZERO for c in columns[:-1]), ZERO)
    budget_row["Total"] = budget_total
    actual_row["Total"] = actual_total
    variance_row["Total"] = actual_total - budget_total
    rows = [
        _row("Budget", {c: budget_row.get(c) for c in columns}, key="budget"),
        _row("Actual", {c: actual_row.get(c) for c in columns}, key="actual"),
        _row("Variance (Actual - Budget)", {c: variance_row.get(c) for c in columns}, "summary", key="variance"),
    ]
    return _shape("budget-vs-actual-by-month", tenant_id, columns, rows,
                  budget_id=chosen["budget_id"], budget_name=chosen["name"],
                  start_date=fy_start.isoformat(), end_date=ytd_end.isoformat())


def analysis_table(store: SnapshotStore, tenant_id: str, name: str, today: date, fiscal_start_month: int) -> dict | None:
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
    raise KeyError(name)
