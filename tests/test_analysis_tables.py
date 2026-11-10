from datetime import date

import pytest

from yoraito_sync import excel, templates
from yoraito_sync.analysis_tables import analysis_table, fiscal_year_bounds
from yoraito_sync.demo import load_demo

TODAY = date(2026, 10, 31)


@pytest.fixture
def demo(services):
    load_demo(services.store)
    return services.store


def values(table, line):
    row = next(r for r in table["rows"] if r["Line"].strip() == line)
    return {c["name"]: row.get(c["name"]) for c in table["columns"] if c["type"] != "text"}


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


def test_no_ledger_means_no_table(services):
    assert analysis_table(services.store, "demo", "pnl-quarterly", TODAY, 1) is None
    assert analysis_table(services.store, "demo", "budget-vs-actual", TODAY, 1) is None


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


def test_all_templates_in_one_workbook_spec():
    spec = templates.workbook_spec(templates.ALL_TEMPLATES, "demo")
    assert len(spec["sheets"]) == len(templates.ALL_TEMPLATES)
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
