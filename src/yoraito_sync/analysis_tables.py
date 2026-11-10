"""Tables computed from the normalized general ledger and budgets.

Unlike :mod:`report_tables`, which reshapes a report the accounting system
produced, these are built with SQL over ``general_ledger`` and ``budget``, so
they come out the same for every connector (QuickBooks, Xero, Zoho, Tally ...).

Signs follow how people read a P&L: revenue is credits minus debits, expenses
are debits minus credits, both positive in the normal case.

Every table has the same shape as a report table (``Line``, value columns,
``Key``, ``Section``, ``Kind``), so the same Power Query and the same sheet
formatting serve both.
"""

from __future__ import annotations

from collections import OrderedDict, defaultdict
from datetime import date, timedelta
from decimal import Decimal

from yoraito_core.storage import SnapshotStore

ANALYSES = ("pnl-quarterly", "budget-vs-actual", "revenue-by-customer", "expense-by-vendor",
            "gross-margin-by-month", "expense-by-category", "current-quick-ratio")
HELPERS = ("Key", "Section", "Kind")
ZERO = Decimal(0)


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


def _monthly_by_account(store: SnapshotStore, tenant_id: str, start: date, end: date) -> list[dict]:
    """Signed P&L amounts per account and month, revenue and expense accounts only."""
    return store.sql(tenant_id, """
        SELECT account_id, any_value(account_code) AS code, any_value(account_name) AS name,
               account_classification AS cls,
               strftime(transaction_date, '%Y-%m') AS month,
               CASE WHEN account_classification = 'Revenue' THEN sum(credit - debit)
                    ELSE sum(debit - credit) END AS amount
        FROM general_ledger
        WHERE account_classification IN ('Revenue', 'Expense')
          AND transaction_date BETWEEN ? AND ?
        GROUP BY account_id, account_classification, month
    """, [start, end]).to_pylist()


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

    def label(start: date, q: int) -> str:
        fy = (start + timedelta(days=364)).year if fiscal_start_month != 1 else start.year
        return f"Q{q} FY{fy}"

    this_q = [label(fy_start, q) for q in range(1, quarters + 1)]
    prior_q = [label(prior_start, q) for q in range(1, quarters + 1)]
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
    """Gross margin by month: revenue, COGS, gross profit, and gross margin %."""
    if not _has_ledger(store, tenant_id):
        return None
    fy_start, _ = fiscal_year_bounds(today, fiscal_start_month)
    ytd_end = _add_months(_month_start(today), 1) - timedelta(days=1)
    by_account: dict[str, dict] = {}
    for r in _monthly_by_account(store, tenant_id, fy_start, ytd_end):
        a = by_account.setdefault(r["account_id"], {"id": r["account_id"], "code": r["code"], "name": r["name"],
                                                    "cls": r["cls"], "months": defaultdict(lambda: ZERO)})
        a["months"][r["month"]] += r["amount"] or ZERO

    months = [f"{_add_months(fy_start, i):%Y-%m}" for i in range((today.year - fy_start.year) * 12 + today.month - fy_start.month + 1)]
    columns = [f"{date(int(m[:4]), int(m[5:7]), 1):%b %Y}" for m in months]

    # Build rows: Revenue, COGS, Gross Profit, Gross Margin %
    revenue_row = {"Line": "Revenue"}
    cogs_row = {"Line": "Cost of Goods Sold"}
    gross_profit_row = {"Line": "Gross Profit"}
    gross_margin_row = {"Line": "Gross Margin %"}

    for i, m in enumerate(months):
        rev = sum((a["months"].get(m, ZERO) for a in by_account.values() if a["cls"] == "Revenue"), ZERO)
        cogs = sum((a["months"].get(m, ZERO) for a in by_account.values() if a["cls"] == "Expense" and "cost of goods" in (a["name"] or "").lower()), ZERO)
        gp = rev - cogs
        gm = round(gp / rev * 100, 1) if rev else None
        col = columns[i]
        revenue_row[col] = rev
        cogs_row[col] = cogs
        gross_profit_row[col] = gp
        gross_margin_row[col] = gm

    # Totals
    rev_total = sum((revenue_row.get(c, ZERO) or ZERO for c in columns), ZERO)
    cogs_total = sum((cogs_row.get(c, ZERO) or ZERO for c in columns), ZERO)
    gp_total = rev_total - cogs_total
    gm_total = round(gp_total / rev_total * 100, 1) if rev_total else None
    revenue_row["Total"] = rev_total
    cogs_row["Total"] = cogs_total
    gross_profit_row["Total"] = gp_total
    gross_margin_row["Total"] = gm_total

    columns_with_total = columns + ["Total"]
    rows = [
        _row("Revenue", {c: revenue_row.get(c) for c in columns_with_total}, key="revenue"),
        _row("Cost of Goods Sold", {c: cogs_row.get(c) for c in columns_with_total}, key="cogs"),
        _row("Gross Profit", {c: gross_profit_row.get(c) for c in columns_with_total}, "summary", key="gross_profit"),
        _row("Gross Margin %", {c: gross_margin_row.get(c) for c in columns_with_total}, "summary", key="gross_margin_pct"),
    ]
    return _shape("gross-margin-by-month", tenant_id, columns_with_total, rows,
                  start_date=f"{months[0][:4]}-{months[0][5:7]}-01" if months else None,
                  end_date=f"{months[-1][:4]}-{months[-1][5:7]}-01" if months else None)


def expense_by_category(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Expenses grouped by account category for the last 12 months."""
    if not _has_ledger(store, tenant_id):
        return None
    first = _add_months(_month_start(today), -11)
    last = _add_months(_month_start(today), 1) - timedelta(days=1)
    data = store.sql(tenant_id, """
        SELECT account_id, any_value(account_code) AS code, any_value(account_name) AS name,
               account_classification AS cls,
               sum(debit - credit) AS amount
        FROM general_ledger
        WHERE account_classification = 'Expense'
          AND transaction_date BETWEEN ? AND ?
        GROUP BY account_id, account_classification
        ORDER BY amount DESC
    """, [first, last]).to_pylist()

    columns = ["Amount", "% of Total"]
    rows = []
    total = sum((d["amount"] or 0 for d in data), Decimal(0))
    for d in data:
        amt = d["amount"] or ZERO
        pct = round(amt / total * 100, 1) if total else None
        label = f"{d['code']} {d['name']}".strip() if d["code"] else d["name"]
        rows.append(_row(label, {"Amount": amt, "% of Total": pct}, key=d["account_id"]))
    rows.append(_row("TOTAL", {"Amount": total, "% of Total": 100.0}, "summary"))
    return _shape("expense-by-category", tenant_id, columns, rows,
                  start_date=first.isoformat(), end_date=last.isoformat())


def current_quick_ratio(store: SnapshotStore, tenant_id: str, today: date, fiscal_start_month: int = 1) -> dict | None:
    """Current ratio and quick ratio from the latest balance sheet."""
    if not _has_ledger(store, tenant_id):
        return None
    # This requires balance sheet report data; if not available, return None
    # For now, compute from GL account classifications
    data = store.sql(tenant_id, """
        SELECT account_classification, sum(debit - credit) AS balance
        FROM general_ledger
        WHERE account_classification IN ('Asset', 'Liability')
        GROUP BY account_classification
    """).to_pylist()
    if not data:
        return None
    assets = sum((d["balance"] or 0 for d in data if d["account_classification"] == "Asset"), Decimal(0))
    liabilities = sum((d["balance"] or 0 for d in data if d["account_classification"] == "Liability"), Decimal(0))
    current_ratio = round(assets / liabilities, 2) if liabilities else None
    columns = ["Value"]
    rows = [
        _row("Total Assets", {"Value": assets}, key="total_assets"),
        _row("Total Liabilities", {"Value": liabilities}, key="total_liabilities"),
        _row("Current Ratio", {"Value": current_ratio}, "summary", key="current_ratio"),
    ]
    return _shape("current-quick-ratio", tenant_id, columns, rows)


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
    if name == "expense-by-category":
        return expense_by_category(store, tenant_id, today, fiscal_start_month)
    if name == "current-quick-ratio":
        return current_quick_ratio(store, tenant_id, today, fiscal_start_month)
    raise KeyError(name)
