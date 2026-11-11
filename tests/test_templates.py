import subprocess
import sys
from datetime import date
from decimal import Decimal

import pytest

from yoraito_core.ledger import to_table
from yoraito_sync import excel, templates
from yoraito_sync.demo import load_demo
from yoraito_sync.report_tables import latest_report, report_table


def test_pnl_table_in_quickbooks_layout(services):
    load_demo(services.store)
    table = report_table(services.store, "demo", "ProfitAndLoss")
    names = [c["name"] for c in table["columns"]]
    assert names[:2] == ["Line", "Jan 2026"] and names[-4:] == ["Total", "Key", "Section", "Kind"]
    oct_col = next(c for c in table["columns"] if c["name"] == "Oct 2026")
    assert (oct_col["type"], oct_col["start"], oct_col["end"]) == ("money", "2026-10-01", "2026-10-31")
    lines = [(r["Line"], r["Kind"]) for r in table["rows"]]
    assert lines[:4] == [("Income", "header"), ("  Services", "data"), ("Total Income", "summary"),
                         ("Gross Profit", "summary")]
    assert ("  Travel", "header") in lines and ("    Meals and Entertainment", "data") in lines
    services_row = next(r for r in table["rows"] if r["Key"] == "1")
    assert services_row["Oct 2026"] == 7230.15 and services_row["Total"] == 61230.15
    heading = table["rows"][0]
    assert heading["Total"] is None and heading["Key"] == ""
    net = next(r for r in table["rows"] if r["Line"] == "Net Income")
    assert net["Total"] == 36230.15
    assert (table["start_date"], table["end_date"], table["basis"]) == ("2026-01-01", "2026-10-31", "Accrual")


def test_aging_blank_buckets_stay_blank(services):
    load_demo(services.store)
    rows = report_table(services.store, "demo", "AgedReceivables")["rows"]
    acme = next(r for r in rows if r["Key"] == "58")
    assert (acme["Current"], acme["31 - 60"], acme["Total"]) == (5000.0, None, 7000.0)
    total = rows[-1]
    assert (total["Line"], total["Kind"], total["Total"]) == ("TOTAL", "summary", 12400.0)


def test_aging_detail_ties_to_the_summary(services):
    load_demo(services.store)
    for detail, summary, contact in (("AgedReceivableDetail", "AgedReceivables", "Customer"),
                                     ("AgedPayableDetail", "AgedPayables", "Vendor")):
        rows = report_table(services.store, "demo", detail)["rows"]
        open_items = [r for r in rows if r["Kind"] == "data"]
        assert all(r[contact] and r["Due Date"] for r in open_items)
        total = next(r for r in rows if r["Line"] == "TOTAL")
        assert total["Open Balance"] == report_table(services.store, "demo", summary)["rows"][-1]["Total"]
        assert round(sum(r["Open Balance"] for r in open_items), 2) == total["Open Balance"]


def test_latest_run_of_a_report_wins(services):
    store = services.store
    load_demo(store)
    first = latest_report(store, "demo", "AgedPayables")
    cells = [{"tenant_id": "demo", "source_system": "quickbooks", "report_name": "AgedPayables",
              "report_key": "AgedPayables.report_date-2026-11-30", "end_date": date(2026, 11, 30),
              "row_index": 1, "row_kind": "data", "row_label": "Landlord LLC", "row_ref": "61", "column_index": 1,
              "column_key": "current", "column_title": "Current", "value_amount": Decimal("2400.00"),
              "source_ref": "x"}]
    store.write("demo", "report_cells", to_table("report_cells", cells), {"report": "AgedPayables"},
                partition="AgedPayables.report_date-2026-11-30")
    assert latest_report(store, "demo", "AgedPayables").partition != first.partition
    assert report_table(store, "demo", "AgedPayables")["end_date"] == "2026-11-30"


def test_duplicate_column_titles_get_distinct_names(services):
    cells = [{"tenant_id": "demo", "source_system": "quickbooks", "report_name": "X", "report_key": "X",
              "row_index": 1, "row_kind": "data", "row_label": "a", "column_index": i, "column_title": title,
              "value_text": str(i), "source_ref": "x"}
             for i, title in [(1, "Amount"), (2, "Amount"), (3, "Key")]]
    services.store.write("demo", "report_cells", to_table("report_cells", cells), {"report": "X"}, partition="X")
    names = [c["name"] for c in report_table(services.store, "demo", "X")["columns"]]
    assert names == ["Line", "Amount", "Amount (2)", "Key (2)", "Key", "Section", "Kind"]


def test_report_endpoints(api, services):
    load_demo(services.store)
    listed = api.get("/api/v1/tenants/demo/reports").json()["reports"]
    assert {r["report"] for r in listed} == {"ProfitAndLoss", "BalanceSheet", "CashFlow", "AgedReceivables",
                                             "AgedReceivableDetail", "AgedPayables", "AgedPayableDetail"}
    table = api.get("/api/v1/tenants/demo/reports/BalanceSheet/table").json()
    totals = {r["Line"]: r["Oct 2026"] for r in table["rows"] if r["Kind"] == "summary"}
    assert totals["TOTAL ASSETS"] == totals["TOTAL LIABILITIES AND EQUITY"] == 72550.25
    assert api.get("/api/v1/tenants/demo/reports/GeneralLedger/table").status_code == 404
    assert api.get("/api/v1/tenants/nobody/reports/BalanceSheet/table").status_code == 404
    assert api.get("/api/v1/tenants/demo/reports/BalanceSheet/table", headers={"X-Yoraito-Key": "no"}).status_code == 401
    ids = [t["id"] for t in api.get("/api/v1/excel/templates").json()["templates"]]
    assert ids == templates.ALL_TEMPLATES and ids[:5] == templates.FIRST_BATCH


def test_workbook_spec():
    spec = templates.workbook_spec(["pnl-monthly", "trial-balance", "pnl-monthly"], "qbo-123", 8765)
    assert [q["name"] for q in spec["queries"]] == ["YoraitoTenant", "ProfitAndLossByMonth", "TrialBalance"]
    assert spec["queries"][0]["formula"].startswith('"qbo-123" meta [IsParameterQuery=true')
    assert [s["name"] for s in spec["sheets"]] == ["P&L by Month", "Trial Balance"]
    pnl, tb = spec["sheets"]
    assert (pnl["hide"], pnl["kind_column"]) == (["Section", "Kind"], "Kind")
    assert (tb["hide"], tb["kind_column"]) == (["Source"], None)
    # The key query is added by the builder from its environment; the spec never holds it.
    assert "YoraitoKey" not in [q["name"] for q in spec["queries"]]
    with pytest.raises(ValueError, match="unknown template"):
        templates.workbook_spec(["cash-flow-forecast"], "qbo-123")
    with pytest.raises(ValueError):
        templates.workbook_spec(["trial-balance"], "bad tenant!")


def test_report_query():
    m = excel.report_m("ProfitAndLoss", 8765)
    assert 'RelativePath = "api/v1/tenants/" & YoraitoTenant & "/reports/ProfitAndLoss/table"' in m
    assert '#"X-Yoraito-Key" = YoraitoKey' in m
    assert 'if [type] = "money" then Currency.Type' in m
    assert "Body[detail]" in m  # FastAPI's error field
    with pytest.raises(ValueError):
        excel.report_m('P" & Web.Contents("https://evil") & "', 8765)


def test_trial_balance_query_for_templates():
    m = excel.trial_balance_m(port=8765, tenant_query="YoraitoTenant", display_names=True)
    assert '"api/v1/tenants/" & YoraitoTenant & "/trial-balance"' in m
    assert '{"account_id", "Key"}' in m and m.rstrip().endswith("Named")
    with pytest.raises(ValueError):
        excel.trial_balance_m(port=8765)


def test_build_workbook_guards(tmp_path, monkeypatch):
    spec = templates.workbook_spec(["trial-balance"], "demo")
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(excel.BuildError, match="Excel for Windows"):
        excel.build_workbook(spec, tmp_path / "a.xlsx", "k" * 43)
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(excel.BuildError, match=".xlsx"):
        excel.build_workbook(spec, tmp_path / "a.csv", "k" * 43)
    existing = tmp_path / "b.xlsx"
    existing.write_bytes(b"")
    with pytest.raises(excel.BuildError, match="already exists"):
        excel.build_workbook(spec, existing, "k" * 43)
    with pytest.raises(excel.BuildError, match="key"):
        excel.build_workbook(spec, tmp_path / "c.xlsx", "short")


def test_build_workbook_timeout_is_a_build_error(tmp_path, monkeypatch):
    spec = templates.workbook_spec(["trial-balance"], "demo")
    monkeypatch.setattr(sys, "platform", "win32")

    def slow(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(excel.subprocess, "run", slow)
    with pytest.raises(excel.BuildError) as err:
        excel.build_workbook(spec, tmp_path / "Book.xlsx", "k" * 43, timeout=600)
    message = str(err.value)
    assert "within 10 minutes" in message and "Task Manager" in message and "Book.xlsx" in message
    assert "powershell" not in message.lower()  # not Python's text with the builder's command line
    assert err.value.__cause__ is None


def test_builder_script_ships_with_the_package():
    from importlib import resources

    script = resources.files("yoraito_sync").joinpath("excel_builder.ps1").read_text(encoding="utf-8")
    assert "$env:YORAITO_KEY" in script and "RefreshOnFileOpen" in script
