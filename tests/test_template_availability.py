"""Which templates a company has data for (``GET /api/v1/excel/templates?tenant=``), and the three
workbook builders that use it: the window, ``yoraito-sync excel template`` and the MCP ``sync_export``.
Also the Google Sheets source line and the wording that used to name QuickBooks for every system."""

import json
from datetime import date
from decimal import Decimal
from importlib import resources

import pytest
from starlette.testclient import TestClient

from conftest import PORT, call_tools
from yoraito_core.ledger import to_table
from yoraito_sync import cli, excel, templates
from yoraito_sync.daemon import create_app
from yoraito_sync.demo import load_demo
from yoraito_sync.gui.api import DaemonApi

THROUGH = date(2026, 10, 31)
XERO = "xero-abc"
TALLY = "tally-kumar"
GROUP = "group-acme"


def tb(store, tenant, source, account_type):
    row = {"tenant_id": tenant, "source_system": source, "as_of": THROUGH, "account_id": "1",
           "account_name": "Checking", "account_type": account_type, "debit": Decimal("100"), "credit": Decimal(0),
           "currency": "USD", "source_ref": "x"}
    store.write(tenant, "trial_balance", to_table("trial_balance", [row]), {"as_of": THROUGH.isoformat()})


def report(store, tenant, source, name):
    cells = [{"tenant_id": tenant, "source_system": source, "report_name": name, "report_key": name,
              "end_date": THROUGH, "row_index": 1, "row_kind": "data", "row_label": "Line", "row_ref": "1",
              "column_index": 1, "column_key": "total", "column_title": "Total", "value_amount": Decimal("1.00"),
              "source_ref": "x"}]
    store.write(tenant, "report_cells", to_table("report_cells", cells), {"report": name}, partition=name)


@pytest.fixture
def stored(services):
    """The demo company; a Xero company synced below Xero's Advanced tier (no ledger); a TallyPrime company
    without a ledger; a consolidation group whose balance sheet is missing."""
    store = services.store
    load_demo(store)
    tb(store, XERO, "xero", "BANK")
    for name in ("ProfitAndLoss", "BalanceSheet", "AgedReceivables", "AgedReceivableDetail",
                 "AgedPayables", "AgedPayableDetail"):
        report(store, XERO, "xero", name)
    services.registry.add(XERO, "xero", "abc", "Xero Co", auth_id="a")
    tb(store, TALLY, "tally", "Bank Accounts")
    for name in ("ProfitAndLoss", "BalanceSheet", "AgedReceivables", "AgedReceivableDetail", "AgedPayables",
                 "AgedPayableDetail"):
        report(store, TALLY, "tally", name)
    services.registry.add(TALLY, "tally", "kumar", "Kumar Traders")
    tb(store, GROUP, "consolidation", "Bank")
    report(store, GROUP, "consolidation", "ProfitAndLoss")
    return store


# -- the catalog for one company -----------------------------------------------------------------------


def test_the_demo_company_has_data_for_every_template(stored):
    found = templates.availability(stored, "demo", THROUGH, 1)
    assert found == {t: (True, None) for t in templates.ALL_TEMPLATES}


def test_a_xero_company_without_the_ledger(stored):
    found = templates.availability(stored, XERO, THROUGH, 1)
    available = [t for t, (ok, _) in found.items() if ok]
    assert set(available) == {"trial-balance", "pnl-monthly", "balance-sheet", "ar-aging", "ap-aging",
                              "ar-aging-detail", "ap-aging-detail", "current-quick-ratio", "working-capital"}
    assert found["cash-flow"] == (False, "Xero does not provide a statement of cash flows")
    assert found["cash-flow-quarterly"] == (False, "Xero does not provide a statement of cash flows")
    assert found["ar-aging-detail"] == (True, None)
    assert found["budget-vs-actual"] == (False, "no budget has been synced yet")
    assert found["general-ledger"][1].startswith("no general ledger has been synced; Xero lets only apps")


def test_a_tallyprime_company_says_what_tallyprime_lacks(stored):
    found = templates.availability(stored, TALLY, THROUGH, 1)
    assert found["ar-aging-detail"] == found["ap-aging-detail"] == (True, None)
    assert found["budget-vs-actual"] == (False, "TallyPrime does not provide budgets")
    assert found["cash-flow"] == (False, "TallyPrime does not provide a statement of cash flows")
    assert found["current-quick-ratio"] == found["working-capital"] == (True, None)
    assert found["dso-dpo"] == (False, "no general ledger has been synced yet")
    assert found["pnl-quarterly"] == (False, "no general ledger has been synced yet")


def test_a_group_has_three_templates(stored):
    found = templates.availability(stored, GROUP, THROUGH, 1)
    assert found["trial-balance"] == found["pnl-monthly"] == (True, None)
    assert found["balance-sheet"] == (False, "the group has not been consolidated yet")
    assert found["ar-aging"] == (False, templates.GROUP_ONLY)


def test_the_route_answers_as_the_routes_the_queries_read(api, stored):
    """``available`` is true exactly when the route a template's Power Query reads answers 200."""
    for tenant in ("demo", XERO, TALLY, GROUP):
        listed = api.get("/api/v1/excel/templates", params={"tenant": tenant}).json()
        assert listed["tenant_id"] == tenant
        for t in listed["templates"]:
            template = templates.TEMPLATES[t["id"]]
            if template.table:
                path = f"/api/v1/tenants/{tenant}/tables/{template.table}"
            elif template.report:
                path = f"/api/v1/tenants/{tenant}/reports/{template.report}/table"
            else:
                path = f"/api/v1/tenants/{tenant}/trial-balance"
            status = api.get(path).status_code
            assert t["available"] is (status == 200), (tenant, t["id"], status, t["reason"])
            assert (t["reason"] is None) is t["available"]


def test_the_route_without_a_company_and_with_a_wrong_one(api, stored):
    plain = api.get("/api/v1/excel/templates").json()["templates"]
    assert [t["id"] for t in plain] == templates.ALL_TEMPLATES and "available" not in plain[0]
    unknown = api.get("/api/v1/excel/templates", params={"tenant": "qbo-404"})
    assert unknown.status_code == 404 and unknown.json()["error"] == "unknown_tenant"
    assert api.get("/api/v1/excel/templates", params={"tenant": "../demo"}).status_code == 400


# -- choosing what to build -----------------------------------------------------------------------------


LISTED = [
    {"id": "trial-balance", "title": "Trial balance", "available": True, "reason": None},
    {"id": "pnl-monthly", "title": "Profit and loss by month", "available": True, "reason": None},
    {"id": "cash-flow", "title": "Statement of cash flows", "available": False,
     "reason": "Xero does not provide a statement of cash flows"},
    {"id": "budget-vs-actual", "title": "Budget versus actual", "available": False,
     "reason": "no budget has been synced yet"},
]


def test_all_templates_builds_the_ones_with_data():
    chosen, skipped = templates.choose_available(None, LISTED, XERO)
    assert chosen == ["trial-balance", "pnl-monthly"]
    assert [s["id"] for s in skipped] == ["cash-flow", "budget-vs-actual"]
    assert templates.describe_skipped(skipped) == (
        "Skipped 2 templates without data: Statement of cash flows (Xero does not provide a statement of cash "
        "flows); Budget versus actual (no budget has been synced yet).")


def test_a_template_without_data_is_refused_before_excel():
    assert templates.choose_available(["pnl-monthly"], LISTED, XERO) == (["pnl-monthly"], [])
    with pytest.raises(templates.NoTemplateData) as one:
        templates.choose_available(["cash-flow"], LISTED, XERO)
    assert str(one.value) == ("Statement of cash flows has no data for xero-abc: Xero does not provide a "
                              "statement of cash flows.")
    with pytest.raises(templates.NoTemplateData, match="These templates have no data for xero-abc: Statement"):
        templates.choose_available(["cash-flow", "budget-vs-actual", "trial-balance"], LISTED, XERO)
    with pytest.raises(ValueError, match="unknown template"):
        templates.choose_available(["cash-flow-forecast"], LISTED, XERO)
    nothing = [{**t, "available": False, "reason": "no trial balance has been synced yet"} for t in LISTED]
    with pytest.raises(templates.NoTemplateData, match="No template has data for xero-abc yet: no trial balance"):
        templates.choose_available(None, nothing, XERO)


# -- the window, the command line and MCP -------------------------------------------------------------


@pytest.fixture
def built(monkeypatch):
    """Excel's builder, replaced: what it was asked to build."""
    calls = []

    def build(spec, out, key):
        calls.append([s["name"] for s in spec["sheets"]])
        return {"out": str(out), "sheets": [{"name": s["name"], "rows": 1} for s in spec["sheets"]]}

    monkeypatch.setattr(excel, "build_workbook", build)
    return calls


def test_the_window_plans_the_workbook(services, key, stored):
    api = DaemonApi(services.settings, services.secrets,
                    client=TestClient(create_app(services), base_url=f"http://127.0.0.1:{PORT}"))
    chosen, skipped = api.plan_workbook(XERO, None)
    assert "cash-flow" not in chosen and "trial-balance" in chosen
    assert {"id": "cash-flow", "title": "Statement of cash flows",
            "reason": "Xero does not provide a statement of cash flows"} in skipped
    assert api.plan_workbook(XERO, "ar-aging") == (["ar-aging"], [])
    with pytest.raises(templates.NoTemplateData, match="has no data for xero-abc"):
        api.plan_workbook(XERO, "cash-flow")
    assert api.plan_workbook(GROUP, None) == (["trial-balance", "pnl-monthly"], [
        {"id": "balance-sheet", "title": "Balance sheet", "reason": "the group has not been consolidated yet"}])


def test_the_command_line_skips_and_refuses(api, services, stored, built, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(cli, "_api", lambda settings, store: api)
    monkeypatch.setattr(cli, "_secrets", lambda args: services.secrets)
    cli.main(["excel", "template", "--tenant", XERO, "--out", str(tmp_path / "Xero.xlsx")])
    out = capsys.readouterr()
    assert built == [["Trial Balance", "P&L by Month", "Balance Sheet", "AR Aging", "AP Aging",
                      "Current Quick Ratio", "AR Aging Detail", "AP Aging Detail", "Working Capital"]]
    assert out.err.startswith("Skipped 13 templates without data: Profit and loss by quarter, against last year "
                              "(no general ledger has been synced; Xero lets only apps")
    assert "Statement of cash flows (Xero does not provide a statement of cash flows)" in out.err
    assert "Saved" in out.out
    with pytest.raises(SystemExit) as refused:
        cli.main(["excel", "template", "--tenant", XERO, "--template", "cash-flow", "--out",
                  str(tmp_path / "CF.xlsx")])
    assert str(refused.value.code) == ("Statement of cash flows has no data for xero-abc: Xero does not provide "
                                       "a statement of cash flows.")
    assert len(built) == 1  # Excel was never started for it


def test_mcp_export_skips_and_refuses(services, stored, built, tmp_path):
    whole, single = call_tools(services, tmp_path,
                               ("sync_export", {"tenant_id": XERO}),
                               ("sync_export", {"tenant_id": XERO, "templates": ["budget-vs-actual"],
                                                "file_name": "budget"}))
    result = whole.structured_content
    assert [s["name"] for s in result["sheets"]][:3] == ["Trial Balance", "P&L by Month", "Balance Sheet"]
    assert {"template": "cash-flow", "reason": "Xero does not provide a statement of cash flows"} in result["skipped"]
    assert single.is_error and "Budget versus actual has no data for xero-abc" in single.content[0].text
    assert len(built) == 1


# -- Google Sheets, the About sheet, the expired-link page --------------------------------------------


def test_the_sheet_names_the_company_s_system(api, services, cloud, stored):
    services.secrets.set("google:connection", json.dumps({"refresh_token": "g-refresh"}))
    for tenant, source in (("demo", "QuickBooks Online"), (XERO, "Xero"), (TALLY, "TallyPrime"),
                           (GROUP, "Consolidation group")):
        cloud.sheets_writes.clear()
        assert api.post(f"/api/v1/tenants/{tenant}/sheets/push", json={}).status_code == 200
        raw = next(w for w in cloud.sheets_writes if w["path"].endswith("/values:batchUpdate"))
        line = raw["body"]["data"][0]["values"][1][0]
        assert line.startswith(f"Source: {source} - snapshot "), line


def test_no_template_text_names_quickbooks_for_every_system():
    script = resources.files("yoraito_sync").joinpath("excel_builder.ps1").read_text(encoding="utf-8")
    assert "the source system's id" in script and "QuickBooks id" not in script
    for t in templates.TEMPLATES.values():
        assert "QuickBooks'" not in t.description and "QuickBooks id" not in t.description, t.id


def test_an_expired_session_link_points_at_the_tray_menu(daemon):
    page = daemon.get("/session", params={"code": "used-already"})
    assert page.status_code == 400 and "Open dashboard" in page.text and "tray icon" in page.text
    assert "yoraito-sync open" in page.text  # still there for source installs
