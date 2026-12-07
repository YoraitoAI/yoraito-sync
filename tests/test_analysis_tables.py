import json
import re
from datetime import date
from decimal import Decimal

import pytest

from yoraito_core.ledger import to_table
from yoraito_sync import excel, templates
from yoraito_sync.analysis_tables import ANALYSES, analysis_table, fiscal_year_bounds
from yoraito_sync.demo import load_demo

TODAY = date(2026, 10, 31)


@pytest.fixture
def demo(services):
    load_demo(services.store)
    return services.store


def values(table, line):
    row = next(r for r in table["rows"] if r["Line"].strip() == line)
    return {c["name"]: row.get(c["name"]) for c in table["columns"] if c["type"] != "text"}


def add_ledger_lines(store, lines, tenant_id="demo", source_system="quickbooks"):
    """Extra journal lines in their own partition: (date, account id, code, name, type, classification,
    debit, credit). Each pair of lines is one transaction."""
    rows = []
    for i, (day, account_id, code, name, account_type, cls, debit, credit) in enumerate(lines):
        rows.append({"tenant_id": tenant_id, "source_system": source_system, "transaction_id": f"je-{i // 2}",
                     "transaction_type": "JournalEntry", "line_item_id": str(i), "transaction_date": day,
                     "account_id": account_id, "account_code": code, "account_name": name,
                     "account_type": account_type, "account_classification": cls, "debit": Decimal(debit),
                     "credit": Decimal(credit), "amount": Decimal(debit) - Decimal(credit), "currency": "USD",
                     "entity_name": "Test", "is_deleted": False, "source_ref": f"test:{i}"})
    store.write(tenant_id, "general_ledger", to_table("general_ledger", rows), {"source": "test"},
                partition="Accrual.test")


OCT = date(2026, 10, 15)
# Cost of goods sold under a name without "cost of goods", plus other income and other expense.
COGS_AND_OTHER = [
    (OCT, "500", "5000", "Cost of Sales", "Cost of Goods Sold", "Expense", "1000", "0"),
    (OCT, "35", "1000", "Checking", "Bank", "Asset", "0", "1000"),
    (OCT, "35", "1000", "Checking", "Bank", "Asset", "200", "0"),
    (OCT, "790", "7900", "Interest Earned", "Other Income", "Revenue", "0", "200"),
    (OCT, "810", "8100", "Interest Paid", "Other Expense", "Expense", "50", "0"),
    (OCT, "35", "1000", "Checking", "Bank", "Asset", "0", "50"),
]


def write_cells(store, tenant_id, report, columns, rows, source_system="quickbooks", groups=True):
    """A stored report from (label, kind, group, path, values) rows; ``columns`` are
    (title, start, end), start and end None for a column that is not a period."""
    key = f"{report}.test"
    cells = []
    for r, (label, kind, group, path, values) in enumerate(rows, start=1):
        for c, ((title, start, end), value) in enumerate(zip(columns, values), start=1):
            cells.append({"tenant_id": tenant_id, "source_system": source_system, "report_name": report,
                          "report_key": key, "row_index": r, "row_kind": kind, "row_group": group if groups else None,
                          "row_path": path, "row_label": label, "column_index": c, "column_key": title,
                          "column_title": title, "column_start": start, "column_end": end,
                          "value_amount": None if value is None else Decimal(value), "source_ref": "test"})
    store.write(tenant_id, "report_cells", to_table("report_cells", cells), {"report": report}, partition=key)


def test_fiscal_year_bounds():
    assert fiscal_year_bounds(date(2026, 10, 31), 1) == (date(2026, 1, 1), date(2026, 12, 31))
    assert fiscal_year_bounds(date(2026, 2, 1), 4) == (date(2025, 4, 1), date(2026, 3, 31))


def test_pnl_by_quarter_against_last_year(demo):
    table = analysis_table(demo, "demo", "pnl-quarterly", TODAY, 1)
    names = [c["name"] for c in table["columns"]]
    assert names[1:6] == ["Q1 FY2026", "Q2 FY2026", "Q3 FY2026", "Q4 FY2026", "YTD"]
    assert names[6:11] == ["Q1 FY2025", "Q2 FY2025", "Q3 FY2025", "Q4 FY2025", "Prior YTD"]
    services = values(table, "4000 Services")
    assert services["YTD"] == 61230.15  # matches the P&L report
    assert services["Q4 FY2026"] == 7230.15  # October only so far
    assert services["Q4 FY2025"] == 5500.0  # the same month last year, not the whole quarter
    assert services["Prior YTD"] == 55000.0
    assert services["Change"] == 6230.15
    net = values(table, "Net Income")
    assert net["YTD"] == 36230.15 and net["Prior YTD"] == 30000.0
    kinds = [(r["Line"].strip(), r["Kind"]) for r in table["rows"]]
    assert ("Revenue", "header") in kinds and ("Total Expenses", "summary") in kinds


def test_fiscal_year_not_starting_in_january(demo):
    table = analysis_table(demo, "demo", "pnl-quarterly", TODAY, 4)
    names = [c["name"] for c in table["columns"]]
    assert names[1:4] == ["Q1 FY2027", "Q2 FY2027", "Q3 FY2027"]  # April 2026 start, named by the year it ends
    assert values(table, "4000 Services")["YTD"] == 6000.0 * 6 + 7230.15  # April to October


def test_budget_versus_actual(demo):
    table = analysis_table(demo, "demo", "budget-vs-actual", TODAY, 1)
    assert table["budget_name"] == "FY2026 Budget"
    pct = next(c for c in table["columns"] if c["name"] == "% of budget YTD")
    assert pct["type"] == "percent"
    services = values(table, "4000 Services")
    assert (services["Budget YTD"], services["Actual YTD"], services["Over (under) budget"]) == (65000.0, 61230.15, -3769.85)
    assert services["% of budget YTD"] == 94.2
    assert services["Full-year budget"] == 78000.0
    meals = values(table, "6200 Travel:Meals and Entertainment")
    assert meals["Over (under) budget"] == -500.0


def test_revenue_by_customer_and_expense_by_vendor(demo):
    revenue = analysis_table(demo, "demo", "revenue-by-customer", TODAY, 1)
    names = [c["name"] for c in revenue["columns"]]
    assert names[1] == "Nov 2025" and names[12] == "Oct 2026" and names[13] == "Total"
    assert [r["Line"] for r in revenue["rows"]] == ["Acme Corporation", "Birch & Co", "TOTAL"]
    assert revenue["rows"][0]["Key"] == "58"
    assert values(revenue, "TOTAL")["Oct 2026"] == 7230.15
    assert values(revenue, "TOTAL")["Total"] == 5500.0 * 2 + 6000.0 * 9 + 7230.15
    expenses = analysis_table(demo, "demo", "expense-by-vendor", TODAY, 1)
    assert [r["Line"] for r in expenses["rows"]] == ["Landlord LLC", "Corner Cafe", "TOTAL"]
    assert values(expenses, "TOTAL")["Total"] == 2500.0 * 12


def test_no_data_means_no_table(services):
    for name in ANALYSES:
        assert analysis_table(services.store, "demo", name, TODAY, 1) is None, name


def test_tables_endpoint(api, demo):
    ok = api.get("/api/v1/tenants/demo/tables/budget-vs-actual", params={"as_of": "2026-10-31"})
    assert ok.status_code == 200 and ok.json()["budget_name"] == "FY2026 Budget"
    april = api.get("/api/v1/tenants/demo/tables/pnl-quarterly",
                    params={"as_of": "2026-10-31", "fiscal_start_month": 4}).json()
    assert april["start_date"] == "2026-04-01"
    assert api.get("/api/v1/tenants/demo/tables/forecast").status_code == 404
    assert api.get("/api/v1/tenants/empty/tables/pnl-quarterly").status_code == 404
    assert api.get("/api/v1/tenants/demo/tables/pnl-quarterly", params={"fiscal_start_month": 13}).status_code == 400


def test_cash_flow_report_table(api, demo):
    rows = api.get("/api/v1/tenants/demo/reports/CashFlow/table").json()["rows"]
    end = next(r for r in rows if r["Line"] == "CASH AT END OF PERIOD")
    assert end["Oct 2026"] == 48150.25


ALL_IDS = ["trial-balance", "pnl-monthly", "balance-sheet", "ar-aging", "ap-aging", "pnl-quarterly", "cash-flow",
           "budget-vs-actual", "revenue-by-customer", "expense-by-vendor", "gross-margin", "expense-by-account",
           "current-quick-ratio", "general-ledger", "ar-aging-detail", "ap-aging-detail", "cash-flow-quarterly",
           "net-income-by-month", "operating-margin", "working-capital", "dso-dpo", "budget-vs-actual-monthly",
           "transaction-list", "cash-movement", "segment-pnl"]


def test_all_templates_in_one_workbook_spec():
    assert templates.ALL_TEMPLATES == ALL_IDS
    spec = templates.workbook_spec(templates.ALL_TEMPLATES, "demo")
    assert [s["name"] for s in spec["sheets"]] == [templates.TEMPLATES[i].sheet for i in ALL_IDS]
    formulas = {q["name"]: q["formula"] for q in spec["queries"]}
    assert '"/tables/budget-vs-actual"' in formulas["BudgetVsActual"]
    assert '"/reports/CashFlow/table"' in formulas["CashFlowByMonth"]
    assert 'if [type] = "percent" then type number' in formulas["BudgetVsActual"]
    with pytest.raises(ValueError):
        excel.table_m("Bad Name", 8765)


def test_tables_default_to_the_last_complete_month(api, demo):
    from datetime import timedelta

    last_complete = date.today().replace(day=1) - timedelta(days=1)
    table = api.get("/api/v1/tenants/demo/tables/budget-vs-actual").json() if last_complete.year == 2026 else None
    if table is not None:  # the demo budget covers 2026 only
        assert table["end_date"] == last_complete.isoformat()
    revenue = api.get("/api/v1/tenants/demo/tables/revenue-by-customer").json()
    assert revenue["end_date"] == last_complete.isoformat()


def test_every_template_query_answers_for_the_demo(api, demo):
    spec = templates.workbook_spec(templates.ALL_TEMPLATES, "demo")
    for query in spec["queries"][1:]:
        path = re.search(r'"api/v1/tenants/" & YoraitoTenant & "(/[^"]+)"', query["formula"]).group(1)
        params = {"as_of": TODAY.isoformat()} if path.startswith("/tables/") else {}
        response = api.get(f"/api/v1/tenants/demo{path}", params=params)
        assert response.status_code == 200, (query["name"], path, response.text)
        assert response.json()["rows"], (query["name"], path)


def test_gross_margin_by_month(demo):
    table = analysis_table(demo, "demo", "gross-margin-by-month", TODAY, 1)
    names = [c["name"] for c in table["columns"]]
    assert names[1] == "Jan 2026" and names[10] == "Oct 2026" and names[11] == "Total"
    assert values(table, "Revenue")["Oct 2026"] == 7230.15 and values(table, "Revenue")["Total"] == 61230.15
    assert values(table, "Cost of Goods Sold")["Total"] == 0.0  # the demo has no cost of goods sold
    assert values(table, "Gross Margin %")["Oct 2026"] == 100.0

    add_ledger_lines(demo, COGS_AND_OTHER)
    table = analysis_table(demo, "demo", "gross-margin-by-month", TODAY, 1)
    assert values(table, "Revenue")["Oct 2026"] == 7230.15  # interest earned is other income, not revenue
    assert values(table, "Cost of Goods Sold")["Oct 2026"] == 1000.0  # found by type, whatever its name
    assert values(table, "Gross Profit")["Oct 2026"] == 6230.15
    assert values(table, "Gross Margin %")["Oct 2026"] == 86.2
    assert values(table, "Gross Margin %")["Total"] == 98.4  # 60,230.15 / 61,230.15, not an average of months
    assert values(table, "Gross Margin %")["Sep 2026"] == 100.0


def test_expense_by_account(demo):
    table = analysis_table(demo, "demo", "expense-by-account", TODAY, 1)
    assert (table["start_date"], table["end_date"]) == ("2025-11-01", "2026-10-31")
    assert [(r["Line"], r["Key"]) for r in table["rows"]] == [
        ("6100 Rent or Lease", "7"), ("6200 Travel:Meals and Entertainment", "13"), ("TOTAL", "")]
    assert values(table, "6100 Rent or Lease") == {"Amount": 28800.0, "% of Total": 96.0}
    assert values(table, "6200 Travel:Meals and Entertainment") == {"Amount": 1200.0, "% of Total": 4.0}
    assert values(table, "TOTAL") == {"Amount": 30000.0, "% of Total": 100.0}


def test_current_and_quick_ratio_from_the_trial_balance(demo):
    table = analysis_table(demo, "demo", "current-quick-ratio", TODAY, 1)
    assert table["as_of"] == "2026-10-31"
    value = {r["Key"]: r["Value"] for r in table["rows"]}
    # Checking and A/R; the fixed asset (Old Equipment, 12,000) is not a current asset.
    assert value["current_assets"] == 60550.25
    assert (value["cash"], value["receivables"]) == (48150.25, 12400.0)
    assert value["current_liabilities"] == 6320.1  # A/P, a credit balance, counted positive
    assert value["current_ratio"] == 9.58  # 60,550.25 / 6,320.10
    assert value["quick_ratio"] == 9.58  # (48,150.25 + 12,400.00) / 6,320.10: no other current assets


XERO_TB = [  # account id, code, name, Xero type, classification, debit, credit
    ("a1", "090", "Business Bank Account", "BANK", "Asset", "10000", "0"),
    ("a2", "610", "Accounts Receivable", "CURRENT", "Asset", "5000", "0"),
    ("a3", "620", "Prepayments", "PREPAYMENT", "Asset", "1000", "0"),
    ("a4", "710", "Office Equipment", "FIXED", "Asset", "3000", "0"),
    ("l1", "800", "Accounts Payable", "CURRLIAB", "Liability", "0", "2000"),
    ("l2", "820", "GST", "CURRLIAB", "Liability", "0", "500"),
    ("l3", "900", "Loan", "TERMLIAB", "Liability", "0", "4000"),
    ("e1", "970", "Owner A Funds Introduced", "EQUITY", "Equity", "0", "12500"),
]
AGING_COLUMNS = [(t, None, None) for t in ("Current", "1 - 30", "31 - 60", "61 - 90", "91 and over", "Total")]


def write_trial_balance(store, tenant_id, accounts, source_system):
    rows = [{"tenant_id": tenant_id, "source_system": source_system, "as_of": TODAY, "account_id": account_id,
             "account_code": code, "account_name": name, "account_type": account_type, "classification": cls,
             "debit": Decimal(debit), "credit": Decimal(credit), "currency": "USD", "source_ref": "test"}
            for account_id, code, name, account_type, cls, debit, credit in accounts]
    store.write(tenant_id, "trial_balance", to_table("trial_balance", rows), {"as_of": TODAY.isoformat()})


def write_xero_aging(store, tenant_id):
    for report, owed in (("AgedReceivables", "5000"), ("AgedPayables", "2000")):
        write_cells(store, tenant_id, report, AGING_COLUMNS, [
            ("Some Contact", "data", None, None, [owed, None, None, None, None, owed]),
            ("TOTAL", "summary", "GrandTotal", None, [owed, "0", "0", "0", "0", owed]),
        ], source_system="xero")


def test_xero_receivables_come_from_the_aging_report(services):
    store = services.store
    write_trial_balance(store, "xero-1", XERO_TB, "xero")
    table = analysis_table(store, "xero-1", "current-quick-ratio", TODAY, 1)
    value = {r["Key"]: r["Value"] for r in table["rows"]}
    assert (value["current_assets"], value["cash"], value["current_liabilities"]) == (16000.0, 10000.0, 2500.0)
    assert value["current_ratio"] == 6.4
    # Xero has no receivables account type: without its aging report there is no quick ratio.
    assert value["receivables"] is None and value["quick_ratio"] is None
    write_xero_aging(store, "xero-1")
    value = {r["Key"]: r["Value"] for r in analysis_table(store, "xero-1", "current-quick-ratio", TODAY, 1)["rows"]}
    assert value["receivables"] == 5000.0
    assert value["quick_ratio"] == 6.0  # (10,000 + 5,000) / 2,500; prepayments are not quick assets


def test_balance_tables_need_a_known_system(services):
    write_trial_balance(services.store, "other-1", XERO_TB, "unknown-system")
    assert analysis_table(services.store, "other-1", "current-quick-ratio", TODAY, 1) is None


# A TallyPrime company. Trial balance rows carry the top-level group as account_type ("Current Assets" for
# a bank, a debtor and stock alike); the accounts' master data and ledger rows carry the predefined group.
# (account id, name, top-level group, predefined group, classification, debit, credit)
TALLY_TB = [
    ("hdfc", "HDFC Bank", "Current Assets", "Bank Accounts", "Asset", "40000", "0"),
    ("cash", "Cash", "Current Assets", "Cash-in-Hand", "Asset", "5000", "0"),
    ("acme", "Acme Retail", "Current Assets", "Sundry Debtors", "Asset", "15000", "0"),
    ("closing-stock", "Closing Stock", "Current Assets", None, "Asset", "20000", "0"),  # not in master data
    ("deposit", "Rent Deposit", "Current Assets", "Deposits (Asset)", "Asset", "2000", "0"),
    ("furniture", "Furniture", "Fixed Assets", "Fixed Assets", "Asset", "10000", "0"),
    ("od", "HDFC Overdraft", "Loans (Liability)", "Bank OD A/c", "Liability", "0", "6000"),
    ("term", "Term Loan", "Loans (Liability)", "Secured Loans", "Liability", "0", "30000"),
    ("supplier", "Supplier Co", "Current Liabilities", "Sundry Creditors", "Liability", "0", "9000"),
    ("gst", "Output GST", "Current Liabilities", "Duties & Taxes", "Liability", "0", "3000"),
    ("capital", "Capital", "Capital Account", "Capital Account", "Equity", "0", "44000"),
]
TALLY = "tally-kumar"


def write_tally_company(store):
    write_trial_balance(store, TALLY, [(a, None, n, top, cls, dr, cr) for a, n, top, _, cls, dr, cr in TALLY_TB],
                        "tally")
    master = [{"tenant_id": TALLY, "source_system": "tally", "entity_type": "Account", "entity_id": a, "name": n,
               "record_json": json.dumps({"primary_group": top, "predefined_group": group}),
               "source_ref": f"tally:Account/{a}"} for a, n, top, group, *_ in TALLY_TB if group]
    store.write(TALLY, "master_data", to_table("master_data", master), {"entity": "Account"}, partition="Account")
    # June: sales on credit, a purchase, stock up by 21,400 (yoraito-core's Stock Valuation entry), interest
    # received and rent. (date, account id, name, top-level group, predefined group, classification, debit, credit)
    june = date(2026, 6, 30)
    lines = [
        (june, "acme", "Acme Retail", "Current Assets", "Sundry Debtors", "Asset", "107000", "0"),
        (june, "sales", "Sales", "Sales Accounts", "Sales Accounts", "Revenue", "0", "107000"),
        (june, "purchases", "Purchases", "Purchase Accounts", "Purchase Accounts", "Expense", "64200", "0"),
        (june, "supplier", "Supplier Co", "Current Liabilities", "Sundry Creditors", "Liability", "0", "64200"),
        (june, "closing-stock", "Closing Stock", "Current Assets", "Stock-in-Hand", "Asset", "21400", "0"),
        (june, "change-in-stock", "Change in Stock", "Change in Stock", None, "Expense", "0", "21400"),
        (june, "hdfc", "HDFC Bank", "Current Assets", "Bank Accounts", "Asset", "1000", "0"),
        (june, "interest", "Interest Received", "Indirect Incomes", "Indirect Incomes", "Revenue", "0", "1000"),
        (june, "rent", "Rent", "Indirect Expenses", "Indirect Expenses", "Expense", "5000", "0"),
        (june, "hdfc", "HDFC Bank", "Current Assets", "Bank Accounts", "Asset", "0", "5000"),
    ]
    rows = [{"tenant_id": TALLY, "source_system": "tally", "transaction_id": f"v-{i // 2}",
             "transaction_type": "Journal", "line_item_id": str(i), "transaction_date": day, "account_id": a,
             "account_name": name, "account_type": top, "account_sub_type": group, "account_classification": cls,
             "debit": Decimal(dr), "credit": Decimal(cr), "amount": Decimal(dr) - Decimal(cr), "currency": "INR",
             "entity_name": "Kumar Traders", "is_deleted": False, "source_ref": f"test:{i}"}
            for i, (day, a, name, top, group, cls, dr, cr) in enumerate(lines)]
    store.write(TALLY, "general_ledger", to_table("general_ledger", rows), {"source": "test"},
                partition="Accrual.2026-06")


def test_tallyprime_balances_go_by_predefined_group(services):
    store = services.store
    write_tally_company(store)
    value = {r["Key"]: r["Value"] for r in analysis_table(store, TALLY, "current-quick-ratio", TODAY, 4)["rows"]}
    # Bank, cash, debtor, stock and deposit are current; furniture is not. The overdraft counts as current,
    # the term loan does not.
    assert (value["current_assets"], value["cash"], value["receivables"]) == (82000.0, 45000.0, 15000.0)
    assert value["current_liabilities"] == 18000.0
    assert (value["current_ratio"], value["quick_ratio"]) == (4.56, 3.33)  # 82,000 and 60,000 over 18,000
    capital = analysis_table(store, TALLY, "working-capital", TODAY, 4)
    assert by_key(capital, "working_capital")["Value"] == 64000.0
    assert [r["Line"].strip() for r in capital["rows"] if r["Section"] == "Current Liabilities" and r["Key"]
            and r["Kind"] == "data"] == ["HDFC Overdraft", "Output GST", "Supplier Co"]


def test_tallyprime_dso_dpo_and_margin_count_the_change_in_stock(services):
    store = services.store
    write_tally_company(store)
    table = analysis_table(store, TALLY, "dso-dpo", TODAY, 4)
    assert (table["start_date"], table["days"]) == ("2026-04-01", 214)
    value = {r["Key"]: r["Value"] for r in table["rows"]}
    assert value["revenue"] == 107000.0  # interest received (Indirect Incomes) is other income
    cost = next(r for r in table["rows"] if r["Key"] == "cost_base")
    assert cost["Line"].startswith("Cost of Goods Sold") and cost["Value"] == 42800.0  # 64,200 less 21,400 of stock
    assert (value["dso"], value["dpo"]) == (30.0, 45.0)  # 15,000 / 500 a day; 9,000 / 200 a day
    margin = analysis_table(store, TALLY, "gross-margin-by-month", TODAY, 4)
    assert values(margin, "Cost of Goods Sold")["Jun 2026"] == 42800.0
    assert by_key(margin, "gross_margin_pct")["Jun 2026"] == 60.0  # 64,200 of 107,000


def test_general_ledger(api, demo):
    table = analysis_table(demo, "demo", "general-ledger", TODAY, 1)
    assert [c["name"] for c in table["columns"]] == ["Date", "Type", "Number", "Account", "Contact", "Memo", "Debit",
                                                     "Credit", "Amount", "Key", "Section", "Kind"]
    assert (table["start_date"], table["end_date"]) == ("2026-01-01", "2026-10-31")
    rows = table["rows"]
    assert len(rows) == 80  # ten months of two invoices, a bill and an expense, two lines each
    assert all("2026-01-01" <= r["Date"] <= "2026-10-31" for r in rows)
    debits, credits = round(sum(r["Debit"] for r in rows), 2), round(sum(r["Credit"] for r in rows), 2)
    assert debits == credits == 86230.15  # 61,230.15 of invoices, 25,000.00 of bills and expenses
    # By account code, then date.
    assert rows[0]["Account"] == "1000 Checking" and rows[-1]["Account"] == "6200 Travel:Meals and Entertainment"
    assert [r["Date"] for r in rows if r["Key"] == "7"] == sorted(r["Date"] for r in rows if r["Key"] == "7")
    services = [r for r in rows if r["Key"] == "1"]
    assert round(sum(r["Credit"] for r in services), 2) == 61230.15  # the P&L's revenue
    acme = next(r for r in services if r["Number"] == "INV-202610-58")
    assert acme == {"Date": "2026-10-05", "Type": "Invoice", "Number": "INV-202610-58", "Account": "4000 Services",
                    "Contact": "Acme Corporation", "Memo": "Services", "Debit": 0.0, "Credit": 4338.09,
                    "Amount": -4338.09, "Key": "1", "Section": "Revenue", "Kind": "data"}
    assert api.get("/api/v1/tenants/demo/tables/general-ledger", params={"as_of": "2026-10-31"}).status_code == 200


def test_cash_flow_by_quarter_from_the_demo(demo):
    table = analysis_table(demo, "demo", "cash-flow-quarterly", TODAY, 1)
    assert [c["name"] for c in table["columns"]][1:-3] == ["Q4 FY2026"]  # the demo report has October only
    assert values(table, "Net Income")["Q4 FY2026"] == 4730.15
    assert values(table, "Cash at beginning of period")["Q4 FY2026"] == 43500.0
    assert values(table, "CASH AT END OF PERIOD")["Q4 FY2026"] == 48150.25


MONTHS = [("Aug 2026", date(2026, 8, 1), date(2026, 8, 31)), ("Sep 2026", date(2026, 9, 1), date(2026, 9, 30)),
          ("Oct 2026", date(2026, 10, 1), date(2026, 10, 31)), ("Nov 2026", date(2026, 11, 1), date(2026, 11, 30)),
          ("Total", None, None)]


@pytest.mark.parametrize("groups", [True, False], ids=["row groups", "labels only"])
def test_cash_flow_by_quarter_sums_flows_not_balances(services, groups):
    write_cells(services.store, "demo", "CashFlow", MONTHS, [
        ("Net Income", "data", "NetIncome", "OPERATING ACTIVITIES", ["100", "200", "300", "999", "1599"]),
        ("Net cash provided by operating activities", "summary", "OperatingActivities", "OPERATING ACTIVITIES",
         ["100", "200", "300", "999", "1599"]),
        ("NET CASH INCREASE FOR PERIOD", "summary", "CashIncrease", None, ["100", "200", "300", "999", "1599"]),
        ("Cash at beginning of period", "summary", "BeginningCash", None, ["1000", "1100", "1300", "1600", "1000"]),
        ("CASH AT END OF PERIOD", "summary", "EndingCash", None, ["1100", "1300", "1600", "2599", "2599"]),
    ], groups=groups)
    table = analysis_table(services.store, "demo", "cash-flow-quarterly", TODAY, 1)
    # November is after the month the table runs through; the report's own Total column is not a month.
    assert [c["name"] for c in table["columns"]][1:-3] == ["Q3 FY2026", "Q4 FY2026"]
    assert (table["start_date"], table["end_date"]) == ("2026-08-01", "2026-10-31")
    assert values(table, "Net Income") == {"Q3 FY2026": 300.0, "Q4 FY2026": 300.0}
    assert values(table, "NET CASH INCREASE FOR PERIOD") == {"Q3 FY2026": 300.0, "Q4 FY2026": 300.0}
    assert values(table, "Cash at beginning of period") == {"Q3 FY2026": 1000.0, "Q4 FY2026": 1300.0}
    assert values(table, "CASH AT END OF PERIOD") == {"Q3 FY2026": 1300.0, "Q4 FY2026": 1600.0}
    assert [r["Line"] for r in table["rows"]][:2] == ["OPERATING ACTIVITIES", "  Net Income"]

    april = analysis_table(services.store, "demo", "cash-flow-quarterly", TODAY, 4)
    assert [c["name"] for c in april["columns"]][1:-3] == ["Q2 FY2027", "Q3 FY2027"]  # Jul-Sep, Oct-Dec


def by_key(table, key):
    row = next(r for r in table["rows"] if r["Key"] == key)
    return {c["name"]: row.get(c["name"]) for c in table["columns"] if c["type"] != "text"}


def test_net_income_by_month(demo):
    table = analysis_table(demo, "demo", "net-income-by-month", TODAY, 1)
    assert values(table, "Net Income")["Oct 2026"] == 4730.15
    assert values(table, "Net Income")["Total"] == 36230.15  # ties to the P&L
    # Every month of the fiscal year to date is a column, empty ones as zero.
    december = analysis_table(demo, "demo", "net-income-by-month", date(2026, 12, 31), 1)
    names = [c["name"] for c in december["columns"]]
    assert names[1:14] == [f"{date(2026, m, 1):%b %Y}" for m in range(1, 13)] + ["Total"]
    assert values(december, "Revenue")["Nov 2026"] == values(december, "Net Income")["Dec 2026"] == 0.0
    assert values(december, "Net Income")["Total"] == 36230.15


def test_operating_margin_leaves_out_other_income_and_expense(demo):
    table = analysis_table(demo, "demo", "operating-margin-by-month", TODAY, 1)
    assert values(table, "Operating Margin %")["Total"] == 59.2  # no other income or expense in the demo

    add_ledger_lines(demo, COGS_AND_OTHER)
    table = analysis_table(demo, "demo", "operating-margin-by-month", TODAY, 1)
    october = {line: values(table, line)["Oct 2026"]
               for line in ("Revenue", "Operating Expenses", "Operating Income", "Operating Margin %")}
    # Revenue 7,230.15 without the 200 of interest; expenses 2,500 + 1,000 of cost of sales, not the 50 of interest.
    assert october == {"Revenue": 7230.15, "Operating Expenses": 3500.0, "Operating Income": 3730.15,
                       "Operating Margin %": 51.6}
    net = analysis_table(demo, "demo", "net-income-by-month", TODAY, 1)
    assert values(net, "Net Income")["Oct 2026"] == 3880.15  # 7,430.15 - 3,550.00: the net margin differs


def test_working_capital_from_the_trial_balance(demo):
    table = analysis_table(demo, "demo", "working-capital", TODAY, 1)
    assert table["as_of"] == "2026-10-31"
    assert [(r["Line"], r["Key"], r["Value"]) for r in table["rows"]] == [
        ("Current Assets", "", None),
        ("  1000 Checking", "35", 48150.25),
        ("  1200 Accounts Receivable (A/R)", "84", 12400.0),
        ("Total Current Assets", "current_assets", 60550.25),
        ("Current Liabilities", "", None),
        ("  2000 Accounts Payable (A/P)", "33", 6320.1),
        ("Total Current Liabilities", "current_liabilities", 6320.1),
        ("Working Capital", "working_capital", 54230.15),  # Old Equipment, a fixed asset, is left out
    ]


def test_dso_and_dpo(demo):
    table = analysis_table(demo, "demo", "dso-dpo", TODAY, 1)
    assert (table["start_date"], table["end_date"], table["days"]) == ("2026-01-01", "2026-10-31", 304)
    value = {r["Key"]: r["Value"] for r in table["rows"]}
    assert (value["ar_balance"], value["revenue"]) == (12400.0, 61230.15)
    assert value["dso"] == 61.6  # 12,400.00 / (61,230.15 / 304)
    assert value["ap_balance"] == 6320.1
    cost = next(r for r in table["rows"] if r["Key"] == "cost_base")
    assert cost["Line"].startswith("Cost base: all expenses") and cost["Value"] == 25000.0  # the demo has no COGS
    assert value["dpo"] == 76.9  # 6,320.10 / (25,000.00 / 304)

    add_ledger_lines(demo, COGS_AND_OTHER)
    table = analysis_table(demo, "demo", "dso-dpo", TODAY, 1)
    value = {r["Key"]: r["Value"] for r in table["rows"]}
    cost = next(r for r in table["rows"] if r["Key"] == "cost_base")
    assert cost["Line"].startswith("Cost of Goods Sold") and cost["Value"] == 1000.0
    assert value["dpo"] == 1921.3  # 6,320.10 / (1,000.00 / 304)
    assert value["dso"] == 61.6  # interest earned is not revenue


def test_xero_dso_and_dpo_use_the_aging_reports(services):
    store = services.store
    write_trial_balance(store, "xero-1", XERO_TB, "xero")
    write_xero_aging(store, "xero-1")
    day = date(2026, 6, 30)
    add_ledger_lines(store, [
        (day, "a2", "610", "Accounts Receivable", "CURRENT", "Asset", "30400", "0"),
        (day, "r1", "200", "Sales", "REVENUE", "Revenue", "0", "30400"),
        (day, "c1", "310", "Cost of Goods Sold", "DIRECTCOSTS", "Expense", "15200", "0"),
        (day, "l1", "800", "Accounts Payable", "CURRLIAB", "Liability", "0", "15200"),
    ], tenant_id="xero-1", source_system="xero")
    value = {r["Key"]: r["Value"] for r in analysis_table(store, "xero-1", "dso-dpo", TODAY, 1)["rows"]}
    assert (value["ar_balance"], value["ap_balance"]) == (5000.0, 2000.0)  # aging totals, not account balances
    assert value["dso"] == 50.0  # 5,000 / (30,400 / 304)
    assert value["dpo"] == 40.0  # 2,000 / (15,200 / 304)
    capital = analysis_table(store, "xero-1", "working-capital", TODAY, 1)
    assert by_key(capital, "working_capital")["Value"] == 13500.0  # 16,000 - 2,500


def test_budget_versus_actual_by_month(demo):
    table = analysis_table(demo, "demo", "budget-vs-actual-by-month", TODAY, 1)
    names = [c["name"] for c in table["columns"]]
    assert names[1] == "Jan 2026" and names[10:13] == ["Oct 2026", "YTD", "Full-year budget"]
    assert [r["Line"].strip() for r in table["rows"] if r["Kind"] == "header"] == ["Revenue", "Expenses", "Net Income"]
    october = {k: by_key(table, k)["Oct 2026"] for k in (
        "revenue-budget", "revenue-actual", "revenue-variance", "expenses-budget", "expenses-actual",
        "expenses-variance", "net-budget", "net-actual", "net-variance")}
    assert october == {"revenue-budget": 6500.0, "revenue-actual": 7230.15, "revenue-variance": 730.15,
                       "expenses-budget": 2550.0, "expenses-actual": 2500.0, "expenses-variance": -50.0,
                       "net-budget": 3950.0, "net-actual": 4730.15, "net-variance": 780.15}
    # Year to date against year to date; the year-to-date sheet says the same for Services.
    assert by_key(table, "revenue-variance")["YTD"] == -3769.85
    assert (by_key(table, "expenses-budget")["YTD"], by_key(table, "expenses-actual")["YTD"]) == (25500.0, 25000.0)
    assert (by_key(table, "net-budget")["YTD"], by_key(table, "net-actual")["YTD"]) == (39500.0, 36230.15)
    # The full-year budget stands alone and is never set against actuals.
    assert [by_key(table, f"{s}-budget")["Full-year budget"] for s in ("revenue", "expenses", "net")] == [
        78000.0, 30600.0, 47400.0]
    assert by_key(table, "net-actual")["Full-year budget"] is None
    assert by_key(table, "net-variance")["Full-year budget"] is None


def test_transaction_list_from_documents(demo):
    table = analysis_table(demo, "demo", "transaction-list", TODAY, 1)
    assert (table["start_date"], table["end_date"]) == ("2026-01-01", "2026-10-31")
    assert len(table["rows"]) == 40  # the demo's 2026 transactions, latest last
    assert {r["Type"] for r in table["rows"]} == {"Invoice", "Bill", "Purchase"}
    first = table["rows"][0]
    assert first["Date"].startswith("2026-01-") and first["Contact"] and first["Currency"] == "USD"
    assert all(r["Key"] for r in table["rows"])
    invoice = next(r for r in table["rows"] if r["Type"] == "Invoice")
    assert invoice["Outstanding"] is not None and invoice["Total"] >= invoice["Outstanding"]


def test_cash_movement_from_the_ledger(demo):
    table = analysis_table(demo, "demo", "cash-movement", TODAY, 1)
    months = [r for r in table["rows"] if r["Kind"] == "data" and r["Section"] == "Cash movement"]
    assert [r["Line"] for r in months[:3]] == ["Jan 2026", "Feb 2026", "Mar 2026"]
    assert all(round(r["Opening"] + r["Receipts"] - r["Payments"], 2) == round(r["Closing"], 2)
               for r in months)
    assert months[-1]["Closing"] == 48150.25  # the demo's checking balance at 31 October
    assert by_key(table, "total")["Net movement"] == round(sum(r["Net movement"] for r in months), 2)
    assert by_key(table, "cash_total")["Closing"] == 48150.25


def test_segment_pnl_by_class_and_location(demo):
    table = analysis_table(demo, "demo", "segment-pnl", TODAY, 1)
    assert by_key(table, "class:total") == {**by_key(table, "class:total"),
                                           "Revenue": 61230.15, "Expenses": 25000.0, "Net income": 36230.15}
    assert by_key(table, "class:cls-enterprise")["Revenue"] == 36738.09
    assert by_key(table, "class:cls-retail")["Revenue"] == 24492.06
    assert by_key(table, "location:total")["Revenue"] == 61230.15
    assert {"Class", "Location"} <= {r["Section"] for r in table["rows"]}
