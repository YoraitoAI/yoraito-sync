"""Spreadsheet templates: ready-made report sheets that refresh from yoraito-sync.

Each template is one sheet holding one Power Query table in the report's own
layout. Every row has a ``Key`` (the account, customer or vendor id in the
source system), so formulas elsewhere in a workbook can look values up by key
and keep working when a refresh adds or removes rows.

First batch: trial balance, P&L by month, balance sheet, AR aging, AP aging.
Second: P&L by quarter against last year, cash flow, budget versus actual,
revenue by customer, expense by vendor. All of the second batch except cash
flow is computed from the normalized ledger, so it works for every connector.
Third: gross margin by month, expense by account, current and quick ratio
(from the trial balance), the general ledger, AR and AP aging detail
(the systems' detail reports) and cash flow by quarter (the monthly cash flow
report rolled up). Fourth: net income and operating margin by month, working
capital and DSO/DPO (balances from the trial balance), and budget versus
actual by month. Fifth: the transaction list (documents), cash movement (a
summary, not a classified cash flow statement) and P&L by segment (class,
department, location or cost centre) where the ledger carries those dimensions.

Not every company has data for every template: only QuickBooks Online has a
statement of cash flows, only QuickBooks Online, Xero and NetSuite have budgets,
and so on. :func:`availability` says which templates a company
has data for, from what the daemon's routes would answer, and why not; a
workbook of "all" templates is built from the available ones
(:func:`choose_available`).

A consolidation group (``group-<name>``) uses the same templates: its
consolidated P&L by month and balance sheet are stored as the reports
``ProfitAndLoss`` and ``BalanceSheet`` and its trial balance as a trial
balance, so the P&L, balance sheet and trial balance templates read them with
the same Power Query once ``YoraitoTenant`` names the group. The templates built
from a company's own ledger have nothing to read for a group and are refused.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from yoraito_core.consolidation.group import GROUP_PREFIX
from yoraito_core.storage import SnapshotStore

from . import analysis_tables, excel, report_tables, systems


@dataclass(frozen=True)
class Template:
    id: str
    title: str
    sheet: str
    query: str
    report: str | None  # a stored report (report_cells); None for the trial balance and ledger tables
    description: str
    table: str | None = None  # a table computed from the normalized ledger (analysis_tables)


TEMPLATES: dict[str, Template] = {
    t.id: t
    for t in [
        Template("trial-balance", "Trial balance", "Trial Balance", "TrialBalance", None,
                 "Every account's debit and credit at the last sync's as-of date."),
        Template("pnl-monthly", "Profit and loss by month", "P&L by Month", "ProfitAndLossByMonth", "ProfitAndLoss",
                 "Income and expenses by month with a total column, in the accounting system's layout."),
        Template("balance-sheet", "Balance sheet", "Balance Sheet", "BalanceSheetByMonth", "BalanceSheet",
                 "Assets, liabilities and equity at each month end."),
        Template("ar-aging", "Accounts receivable aging", "AR Aging", "ARAging", "AgedReceivables",
                 "What each customer owes, by age: current, 1-30, 31-60, 61-90, over 90 days."),
        Template("ap-aging", "Accounts payable aging", "AP Aging", "APAging", "AgedPayables",
                 "What is owed to each vendor, by age."),
        Template("pnl-quarterly", "Profit and loss by quarter, against last year", "P&L by Quarter",
                 "ProfitAndLossByQuarter", None,
                 "This fiscal year's quarters so far, the same quarters last year, and the change year to date.",
                 table="pnl-quarterly"),
        Template("cash-flow", "Statement of cash flows", "Cash Flow", "CashFlowByMonth", "CashFlow",
                 "Operating, investing and financing cash flows by month."),
        Template("budget-vs-actual", "Budget versus actual", "Budget vs Actual", "BudgetVsActual", None,
                 "This fiscal year's budget against the books, year to date and for the full year.",
                 table="budget-vs-actual"),
        Template("revenue-by-customer", "Revenue by customer", "Revenue by Customer", "RevenueByCustomer", None,
                 "Revenue per customer for the last twelve months, largest first.", table="revenue-by-customer"),
        Template("expense-by-vendor", "Expenses by vendor", "Expense by Vendor", "ExpenseByVendor", None,
                 "Expenses per vendor for the last twelve months, largest first.", table="expense-by-vendor"),
        Template("gross-margin", "Gross margin by month", "Gross Margin", "GrossMarginByMonth", None,
                 "Revenue, cost of goods sold, gross profit and gross margin % for each month of the fiscal year "
                 "to date. Cost of goods sold is found by account type; other income is left out.",
                 table="gross-margin-by-month"),
        Template("expense-by-account", "Expenses by account", "Expense by Account", "ExpenseByAccount", None,
                 "Expenses per account for the last twelve months, largest first, with each one's share of the total.",
                 table="expense-by-account"),
        Template("current-quick-ratio", "Current and quick ratio", "Current Quick Ratio", "CurrentQuickRatio", None,
                 "Current assets, cash, receivables and current liabilities from the latest trial balance; "
                 "the current ratio and the quick ratio ((cash + receivables) / current liabilities).",
                 table="current-quick-ratio"),
        Template("general-ledger", "General ledger detail", "General Ledger", "GeneralLedger", None,
                 "Every ledger line for the fiscal year to date, by account and date: date, type, number, "
                 "account, contact, memo, debit, credit and amount.", table="general-ledger"),
        Template("ar-aging-detail", "AR aging detail", "AR Aging Detail", "ARAgingDetail", "AgedReceivableDetail",
                 "Each open invoice by age: date, number, customer, due date and open balance. "
                 "QuickBooks Online, Zoho Books, TallyPrime, NetSuite and Sage Accounting provide this report; "
                 "Xero is computed from its open invoices."),
        Template("ap-aging-detail", "AP aging detail", "AP Aging Detail", "APAgingDetail", "AgedPayableDetail",
                 "Each unpaid bill by age: date, number, vendor, due date and open balance. "
                 "QuickBooks Online, Zoho Books, TallyPrime, NetSuite and Sage Accounting provide this report; "
                 "Xero is computed from its open bills."),
        Template("cash-flow-quarterly", "Cash flow by quarter", "Cash Flow Quarterly", "CashFlowByQuarter", None,
                 "Operating, investing and financing cash flows by fiscal quarter, from the monthly statement of "
                 "cash flows; cash at the beginning and end of each quarter are balances, not sums.",
                 table="cash-flow-quarterly"),
        Template("net-income-by-month", "Net income by month", "Net Income by Month", "NetIncomeByMonth", None,
                 "Revenue, expenses and net income for every month of the fiscal year to date, empty months as zero.",
                 table="net-income-by-month"),
        Template("operating-margin", "Operating margin by month", "Operating Margin", "OperatingMarginByMonth", None,
                 "Revenue, operating expenses, operating income and operating margin % for each month of the fiscal "
                 "year to date. Other income and other expense are left out, so this is not the net margin.",
                 table="operating-margin-by-month"),
        Template("working-capital", "Working capital", "Working Capital", "WorkingCapital", None,
                 "Current assets less current liabilities from the latest trial balance, account by account.",
                 table="working-capital"),
        Template("dso-dpo", "DSO and DPO", "DSO and DPO", "DSODPO", None,
                 "Days sales outstanding (receivables / average daily revenue) and days payable outstanding "
                 "(payables / average daily cost of goods sold, or all expenses without it) for the fiscal year "
                 "to date, with balances from the latest trial balance.", table="dso-dpo"),
        Template("budget-vs-actual-monthly", "Budget vs. actual by month", "Budget vs Actual Monthly",
                 "BudgetVsActualMonthly", None,
                 "Budget, actual and variance for revenue, expenses and net income, each month of the fiscal year "
                 "to date and year to date, with the full-year budget in its own column.",
                 table="budget-vs-actual-by-month"),
        Template("transaction-list", "Transaction list", "Transactions", "Transactions", None,
                 "Every invoice, bill, payment, credit note, order and journal for the fiscal year to date: date, "
                 "type, number, contact, status, due date, total, paid, outstanding and currency.",
                 table="transaction-list"),
        Template("cash-movement", "Cash movement", "Cash Movement", "CashMovement", None,
                 "Cash and bank receipts, payments and month-end balances for the fiscal year to date, then each "
                 "account's latest balance. A movement summary, not a classified cash flow statement.",
                 table="cash-movement"),
        Template("segment-pnl", "P&L by segment", "Segment P&L", "SegmentPnL", None,
                 "Revenue, expenses and net income by class, department and location, where the ledger carries "
                 "those dimensions.", table="segment-pnl"),
    ]
}

FIRST_BATCH = ["trial-balance", "pnl-monthly", "balance-sheet", "ar-aging", "ap-aging"]
ALL_TEMPLATES = list(TEMPLATES)
# What a consolidation group has: its consolidated trial balance, P&L by month and balance sheet.
GROUP_TEMPLATES = ["trial-balance", "pnl-monthly", "balance-sheet"]


def default_templates(tenant_id: str) -> list[str]:
    """Every template a company or group can have; :func:`choose_available` narrows it to the ones with data."""
    return list(GROUP_TEMPLATES if tenant_id.startswith(GROUP_PREFIX) else ALL_TEMPLATES)


def check_for_tenant(template_ids: list[str], tenant_id: str) -> list[str]:
    """``template_ids`` as they are, or ValueError naming the ones a group cannot fill."""
    if tenant_id.startswith(GROUP_PREFIX):
        other = [t for t in template_ids if t not in GROUP_TEMPLATES]
        if other:
            raise ValueError(f"{tenant_id} is a consolidation group; it has the {', '.join(GROUP_TEMPLATES)} "
                             f"templates, not {', '.join(other)}")
    return template_ids


# -- which templates have data ----------------------------------------------------------------

# What each ledger table is computed from, to say why one has no data: "ledger" (the general
# ledger), "budget" (a budget covering the fiscal year), "balances" (a trial balance whose account
# types analysis_tables can sort into current and non-current), or a stored report's name.
TABLE_NEEDS: dict[str, tuple[str, ...]] = {
    "pnl-quarterly": ("ledger",),
    "budget-vs-actual": ("budget",),
    "revenue-by-customer": ("ledger",),
    "expense-by-vendor": ("ledger",),
    "gross-margin-by-month": ("ledger",),
    "expense-by-account": ("ledger",),
    "current-quick-ratio": ("balances",),
    "general-ledger": ("ledger",),
    "cash-flow-quarterly": ("CashFlow",),
    "net-income-by-month": ("ledger",),
    "operating-margin-by-month": ("ledger",),
    "working-capital": ("balances",),
    "dso-dpo": ("balances", "ledger"),
    "budget-vs-actual-by-month": ("budget",),
    "transaction-list": ("documents",),
    "cash-movement": ("ledger",),
    "segment-pnl": ("ledger",),
}
# The tables that are None exactly when one of their needs is missing. The cash flow by quarter also needs a
# month of the statement up to the date it runs through, so that one is computed to find out.
DECIDED_BY_NEEDS = frozenset(TABLE_NEEDS) - {"cash-flow-quarterly", "transaction-list", "cash-movement",
                                              "segment-pnl"}

REPORT_NAMES = {
    "ProfitAndLoss": "profit and loss report",
    "BalanceSheet": "balance sheet",
    "CashFlow": "statement of cash flows",
    "AgedReceivables": "AR aging report",
    "AgedPayables": "AP aging report",
    "AgedReceivableDetail": "AR aging detail report",
    "AgedPayableDetail": "AP aging detail report",
}

GROUP_ONLY = ("a consolidation group has only the trial balance, profit and loss by month and balance sheet "
              "templates")


def availability(store: SnapshotStore, tenant_id: str, through: date, fiscal_start_month: int = 1,
                 provider: str | None = None) -> dict[str, tuple[bool, str | None]]:
    """For every template: whether the company or group has data for it, and if not, why.

    "Has data" means the route the template's query reads would answer 200: a trial balance is
    stored (``/trial-balance``), the report is stored (``/reports/<name>/table``), or the ledger
    table is not None (``/tables/<name>``, run through ``through`` with ``fiscal_start_month``).
    ``provider`` (``quickbooks``, ``xero``, ...) words the reasons; by default it is the
    ``source_system`` of the stored trial balance.
    """
    group = tenant_id.startswith(GROUP_PREFIX)
    tb = store.latest(tenant_id, "trial_balance")
    if group:
        provider = "consolidation"
    elif provider is None and tb is not None:
        rows = store.read(tenant_id, "trial_balance")[1].slice(0, 1).to_pylist()
        provider = rows[0]["source_system"] if rows else ""
    system = systems.name(provider)
    known = provider in systems.NAMES
    fy_start, fy_end = analysis_tables.fiscal_year_bounds(through, fiscal_start_month)

    found: dict[str, bool] = {}

    def has(need: str) -> bool:
        if need not in found:
            if need == "ledger":
                found[need] = bool(store.current(tenant_id, "general_ledger"))
            elif need == "documents":
                found[need] = bool(store.current(tenant_id, "documents"))
            elif need == "budget":
                found[need] = bool(store.current(tenant_id, "budget")) and \
                    analysis_tables._chosen_budget(store, tenant_id, fy_start, fy_end) is not None
            elif need == "balances":
                found[need] = analysis_tables._trial_balance(store, tenant_id) is not None
            else:
                found[need] = report_tables.latest_report(store, tenant_id, need) is not None
        return found[need]

    def why(need: str) -> str:
        if group:
            return "the group has not been consolidated yet"
        if need == "trial_balance":
            return "no trial balance has been synced yet"
        if need == "ledger":
            if provider == "xero":
                return "no general ledger has been synced; Xero lets only apps on its Advanced tier and above read it"
            return "no general ledger has been synced yet"
        if need == "documents":
            return "no transactions have been synced yet"
        if need == "budget":
            if known and provider not in systems.BUDGETS:
                return f"{system} does not provide budgets"
            if not store.current(tenant_id, "budget"):
                return "no budget has been synced yet"
            return f"no budget covers the fiscal year starting {fy_start.isoformat()}"
        if need == "balances":
            if tb is None:
                return "no trial balance has been synced yet"
            return f"Yoraito Sync cannot yet tell {system or 'this system'}'s current accounts from its other accounts"
        report = REPORT_NAMES.get(need, need)
        if known and need not in systems.REPORTS.get(provider, frozenset()):
            return f"{system} does not provide {'an' if report[0] in 'AEIOUaeiou' else 'a'} {report}"
        return f"no {report} has been synced yet"

    out: dict[str, tuple[bool, str | None]] = {}
    for t in TEMPLATES.values():
        if group and t.id not in GROUP_TEMPLATES:
            out[t.id] = (False, GROUP_ONLY)
        elif t.table:
            missing = [n for n in TABLE_NEEDS.get(t.table, ()) if not has(n)]
            if missing:
                out[t.id] = (False, why(missing[0]))
            elif t.table in DECIDED_BY_NEEDS:
                # Never None once its needs are there, so it is not computed here (a whole ledger, for some);
                # test_template_availability checks this against the /tables routes.
                out[t.id] = (True, None)
            else:
                try:
                    table = analysis_tables.analysis_table(store, tenant_id, t.table, through, fiscal_start_month)
                except (KeyError, ValueError):  # as the /tables route
                    table = None
                if table is not None:
                    out[t.id] = (True, None)
                elif t.table == "transaction-list":
                    out[t.id] = (False, "no transactions in the fiscal year to date")
                elif t.table == "cash-movement":
                    out[t.id] = (False, "no cash or bank account has a balance in the trial balance")
                elif t.table == "segment-pnl":
                    out[t.id] = (False, "the ledger has no class, department or location on its lines")
                else:
                    out[t.id] = (False, f"the stored statement of cash flows has no month up to {through.isoformat()}")
        elif t.report:
            out[t.id] = (True, None) if has(t.report) else (False, why(t.report))
        else:
            out[t.id] = (True, None) if tb is not None else (False, why("trial_balance"))
    return out


class NoTemplateData(ValueError):
    """A workbook was asked for templates the company has no data for. The message says which and why."""


def no_data_message(missing: list[dict], tenant_id: str) -> str:
    if len(missing) == 1:
        return f"{missing[0]['title']} has no data for {tenant_id}: {missing[0]['reason']}."
    return (f"These templates have no data for {tenant_id}: "
            + "; ".join(f"{t['title']} ({t['reason']})" for t in missing) + ".")


def describe_skipped(skipped: list[dict]) -> str:
    """One sentence naming the templates left out of an "all templates" workbook, with the reasons."""
    if not skipped:
        return ""
    count = f"{len(skipped)} template{'' if len(skipped) == 1 else 's'}"
    return f"Skipped {count} without data: " + "; ".join(f"{t['title']} ({t['reason']})" for t in skipped) + "."


def choose_available(requested: list[str] | None, listed: list[dict], tenant_id: str) -> tuple[list[str], list[dict]]:
    """The templates to build, and the ones skipped, from the daemon's list for one company
    (``GET /api/v1/excel/templates?tenant=<id>``, which has ``available`` and ``reason``).

    No ``requested`` ids means every template the company or group can have: the ones with data
    are built and the rest skipped (each ``{"id", "title", "reason"}``). Requested ids are built as
    asked, or :class:`NoTemplateData` names the ones without data, so nothing starts Excel for a
    sheet that cannot refresh. With no template available at all, :class:`NoTemplateData` too.
    """
    by_id = {t["id"]: t for t in listed}
    if requested:
        unknown = [t for t in requested if t not in by_id]
        if unknown:
            raise ValueError(f"unknown template(s): {', '.join(unknown)}; choose from {', '.join(by_id)}")
        wanted = list(dict.fromkeys(requested))
        missing = [by_id[t] for t in wanted if not by_id[t].get("available", True)]
        if missing:
            raise NoTemplateData(no_data_message(missing, tenant_id))
        return wanted, []
    candidates = [by_id[t] for t in default_templates(tenant_id) if t in by_id]
    chosen = [t["id"] for t in candidates if t.get("available", True)]
    skipped = [{"id": t["id"], "title": t["title"], "reason": t.get("reason") or "no data"}
               for t in candidates if not t.get("available", True)]
    if not chosen:
        reason = skipped[0]["reason"] if skipped else "no data"
        raise NoTemplateData(f"No template has data for {tenant_id} yet: {reason}.")
    return chosen, skipped


def workbook_spec(template_ids: list[str], tenant_id: str, port: int = 8765) -> dict:
    """What the builder needs, without the key (that travels separately)."""
    unknown = [t for t in template_ids if t not in TEMPLATES]
    if unknown:
        raise ValueError(f"unknown template(s): {', '.join(unknown)}; choose from {', '.join(TEMPLATES)}")
    if not template_ids:
        raise ValueError("choose at least one template")
    check_for_tenant(template_ids, tenant_id)
    queries = [{"name": "YoraitoTenant", "formula": excel.tenant_parameter_m(tenant_id)}]
    sheets = []
    for template_id in dict.fromkeys(template_ids):
        t = TEMPLATES[template_id]
        if t.table:
            formula = excel.table_m(t.table, port)
            hide, kind = ["Section", "Kind"], "Kind"
        elif t.report:
            formula = excel.report_m(t.report, port)
            hide, kind = ["Section", "Kind"], "Kind"
        else:
            formula = excel.trial_balance_m(port=port, tenant_query="YoraitoTenant", display_names=True)
            hide, kind = ["Source"], None
        queries.append({"name": t.query, "formula": formula})
        sheets.append({
            "name": t.sheet,
            "title": t.title,
            "subtitle": f"{t.description} Data > Refresh All updates it from yoraito-sync.",
            "query": t.query,
            "table": t.query,
            "hide": hide,
            "kind_column": kind,
        })
    return {"tenant_id": tenant_id, "port": port, "queries": queries, "sheets": sheets}
