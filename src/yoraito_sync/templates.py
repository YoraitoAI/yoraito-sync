"""Spreadsheet templates: ready-made report sheets that refresh from yoraito-sync.

Each template is one sheet holding one Power Query table in the report's own
layout. Every row has a ``Key`` (the QuickBooks account, customer or vendor
id), so formulas elsewhere in a workbook can look values up by key and keep
working when a refresh adds or removes rows.

First batch: trial balance, P&L by month, balance sheet, AR aging, AP aging.
Second: P&L by quarter against last year, cash flow, budget versus actual,
revenue by customer, expense by vendor. All of the second batch except cash
flow is computed from the normalized ledger, so it works for every connector.
Third: gross margin by month, expense by account, current and quick ratio
(from the trial balance), the general ledger, AR and AP aging detail
(QuickBooks' detail reports) and cash flow by quarter (the monthly cash flow
report rolled up). Fourth: net income and operating margin by month, working
capital and DSO/DPO (balances from the trial balance), and budget versus
actual by month.

A consolidation group (``group-<name>``) uses the same templates: its
consolidated P&L by month and balance sheet are stored as the reports
``ProfitAndLoss`` and ``BalanceSheet`` and its trial balance as a trial
balance, so the P&L, balance sheet and trial balance templates read them with
the same Power Query once ``YoraitoTenant`` names the group. The templates built
from a company's own ledger have nothing to read for a group and are refused.
"""

from __future__ import annotations

from dataclasses import dataclass

from yoraito_core.consolidation.group import GROUP_PREFIX

from . import excel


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
                 "Income and expenses by month with a total column, in QuickBooks' layout."),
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
                 "QuickBooks and Zoho provide this report; Xero does not."),
        Template("ap-aging-detail", "AP aging detail", "AP Aging Detail", "APAgingDetail", "AgedPayableDetail",
                 "Each unpaid bill by age: date, number, vendor, due date and open balance. "
                 "QuickBooks and Zoho provide this report; Xero does not."),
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
    ]
}

FIRST_BATCH = ["trial-balance", "pnl-monthly", "balance-sheet", "ar-aging", "ap-aging"]
ALL_TEMPLATES = list(TEMPLATES)
# What a consolidation group has: its consolidated trial balance, P&L by month and balance sheet.
GROUP_TEMPLATES = ["trial-balance", "pnl-monthly", "balance-sheet"]


def default_templates(tenant_id: str) -> list[str]:
    """Every template the company or group has data for."""
    return list(GROUP_TEMPLATES if tenant_id.startswith(GROUP_PREFIX) else ALL_TEMPLATES)


def check_for_tenant(template_ids: list[str], tenant_id: str) -> list[str]:
    """``template_ids`` as they are, or ValueError naming the ones a group cannot fill."""
    if tenant_id.startswith(GROUP_PREFIX):
        other = [t for t in template_ids if t not in GROUP_TEMPLATES]
        if other:
            raise ValueError(f"{tenant_id} is a consolidation group; it has the {', '.join(GROUP_TEMPLATES)} "
                             f"templates, not {', '.join(other)}")
    return template_ids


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
