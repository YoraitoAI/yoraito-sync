"""Consolidation groups through the daemon, the CLI and the MCP tool.

Two members: the demo company (its second sync, variant 2, in USD) and
``demo-uk``, a copy of its first sync (variant 1) with every amount in GBP, so
the group needs exchange rates.
"""

import asyncio
from calendar import monthrange
from datetime import datetime, timezone
from decimal import Decimal

import pyarrow as pa
import pytest
from starlette.testclient import TestClient

from conftest import PORT
from yoraito_core.ledger import DATASETS
from yoraito_core.mcp import DaemonClient, ToolAudit
from yoraito_sync import cli, templates
from yoraito_sync.daemon import create_app
from yoraito_sync.demo import load_demo

UK = "demo-uk"
GROUP = "group-demo-group"
END = "2026-10-31"
BASE = f"/api/v1/groups/{GROUP}"


def copy_tenant(store, source, target, currency):
    """Every current snapshot of ``source`` written again for ``target`` with amounts in ``currency``."""
    for dataset in DATASETS:
        for info in store.current(source, dataset):
            _, table = store.read(source, dataset, info.snapshot_id)
            rows = table.to_pylist()
            for row in rows:
                row["tenant_id"] = target
                for column in ("currency", "transaction_currency"):
                    if row.get(column):
                        row[column] = currency
            store.write(target, dataset, pa.Table.from_pylist(rows, schema=DATASETS[dataset]), info.params,
                        partition=info.partition)


def gbp_rates(monthly=True):
    """GBP->USD: closing at the end, average for the year to date, and (for the P&L by month) each month."""
    rates = [{"from_currency": "GBP", "rate_type": "closing", "end_date": END, "rate": "1.30"},
             {"from_currency": "GBP", "rate_type": "average", "start_date": "2026-01-01", "end_date": END,
              "rate": "1.25"}]
    for month in range(1, 11) if monthly else ():
        last = monthrange(2026, month)[1]
        rates.append({"from_currency": "GBP", "rate_type": "average", "start_date": f"2026-{month:02d}-01",
                      "end_date": f"2026-{month:02d}-{last}", "rate": "1.25"})
    return rates


@pytest.fixture
def companies(services):
    load_demo(services.store, 1)
    copy_tenant(services.store, "demo", UK, "GBP")
    load_demo(services.store, 2)
    services.user_name = "controller"
    return services.store


def create(api, **extra):
    body = {"name": "Demo Group", "members": ["demo", {"tenant_id": UK, "name": "Demo UK"}],
            "reporting_currency": "USD", **extra}
    return api.post("/api/v1/groups", json=body)


def ready_group(api, rates=True):
    """A group with every suggestion confirmed and, unless told otherwise, the GBP rates."""
    assert create(api).status_code == 201
    api.post(f"{BASE}/mapping/suggest")
    api.post(f"{BASE}/mapping/confirm", json={"min_confidence": 0})
    if rates:
        assert api.put(f"{BASE}/fx-rates", json={"rates": gbp_rates()}).status_code == 200


def consolidate(api, end=END, **extra):
    return api.post(f"{BASE}/consolidate", json={"start": "2026-01-01", "end": end, **extra})


def report_row(api, report, key=None, line=None):
    table = api.get(f"/api/v1/tenants/{GROUP}/reports/{report}/table").json()
    return next(r for r in table["rows"] if (key is not None and r["Key"] == key) or
                (line is not None and r["Line"].strip() == line))


# -- groups, suggestions, validation, confirmation ----------------------------------------------------


def test_create_suggest_validate_confirm(api, companies):
    created = create(api)
    assert created.status_code == 201
    group = created.json()
    assert group["group_id"] == GROUP and group["kind"] == "group" and group["created_by"] == "controller"
    assert group["members"] == [{"tenant_id": "demo", "name": None}, {"tenant_id": UK, "name": "Demo UK"}]
    assert [g["group_id"] for g in api.get("/api/v1/groups").json()["groups"]] == [GROUP]
    assert api.get(BASE).json()["setup"] == {"rules": 0, "confirmed": 0, "suggested": 0, "fx_rates": 0,
                                             "eliminations": 0}

    report = api.get(f"{BASE}/mapping/validate", params={"as_of": END}).json()
    assert report["ready"] is False and len(report["unmapped"]) == 16 and report["awaiting_confirmation"] == []

    suggested = api.post(f"{BASE}/mapping/suggest").json()
    assert (len(suggested["added"]), suggested["kept"], suggested["no_suggestion"]) == (16, 0, [])
    checking = next(r for r in suggested["added"] if r["key"] == "demo/35")
    assert (checking["standard_code"], checking["status"], checking["confidence"]) == ("1000", "suggested", 1.0)
    again = api.post(f"{BASE}/mapping/suggest").json()
    assert (again["added"], again["kept"]) == ([], 16)

    report = api.get(f"{BASE}/mapping/validate", params={"as_of": END}).json()
    assert report["unmapped"] == [] and len(report["awaiting_confirmation"]) == 16 and not report["ready"]
    assert "16 account(s) with a balance have only an unconfirmed suggestion" in report["summary"]
    preview = api.get(f"{BASE}/mapping/validate", params={"as_of": END, "include_suggested": "true"}).json()
    assert preview["ready"] is True

    rule = api.put(f"{BASE}/mapping/demo/13", json={"standard_code": "6900", "reason": "meals are general"}).json()
    assert (rule["standard_code"], rule["status"], rule["confirmed_by"]) == ("6900", "confirmed", "controller")
    across = api.put(f"{BASE}/mapping/demo/1", json={"standard_code": "1000"})
    assert across.status_code == 400 and across.json()["error"] == "mapping_refused"
    assert "override_cross_class" in across.json()["message"]
    unknown = api.put(f"{BASE}/mapping/demo/1", json={"standard_code": "9999"})
    assert unknown.status_code == 400 and "not in the standard chart" in unknown.json()["message"]

    one = api.post(f"{BASE}/mapping/confirm", json={"rules": [{"member_tenant_id": "demo", "account_id": "35"}]})
    assert [r["key"] for r in one.json()["confirmed"]] == ["demo/35"]
    bulk = api.post(f"{BASE}/mapping/confirm", json={"min_confidence": 0.9}).json()["confirmed"]
    assert len(bulk) == 12 and all(float(r["confidence"]) >= 0.9 for r in bulk)
    report = api.get(f"{BASE}/mapping/validate", params={"as_of": END}).json()
    waiting = {(a["key"], a["suggested_code"]) for a in report["awaiting_confirmation"]}
    assert waiting == {("demo/61", "3000"), (f"{UK}/61", "3000")}  # Owner's Equity, confidence 0.85
    api.post(f"{BASE}/mapping/confirm", json={"rules": [{"member_tenant_id": m, "account_id": "61"}
                                                        for m in ("demo", UK)]})
    assert api.get(f"{BASE}/mapping/validate", params={"as_of": END}).json()["ready"] is True

    mapping = api.get(f"{BASE}/mapping").json()
    assert (len(mapping["rules"]), len(mapping["source_accounts"])) == (16, 16)
    only_uk = api.get(f"{BASE}/mapping", params={"member": UK}).json()
    assert {r["member_tenant_id"] for r in only_uk["rules"]} == {UK} and len(only_uk["source_accounts"]) == 8
    assert api.get(f"{BASE}/mapping", params={"member": "nobody"}).json()["error"] == "unknown_member"

    assert api.delete(f"{BASE}/mapping/demo/13").json()["deleted"] == "demo/13"
    assert api.delete(f"{BASE}/mapping/demo/13").status_code == 404
    report = api.get(f"{BASE}/mapping/validate", params={"as_of": END}).json()
    assert [a["key"] for a in report["unmapped"]] == ["demo/13"]
    assert api.get(BASE).json()["setup"] == {"rules": 15, "confirmed": 15, "suggested": 0, "fx_rates": 0,
                                             "eliminations": 0}


def test_group_errors_and_changes(api, companies):
    unknown = api.post("/api/v1/groups", json={"name": "X", "members": ["qbo-404"], "reporting_currency": "USD"})
    assert unknown.status_code == 400 and unknown.json()["error"] == "unknown_company"
    assert "demo, demo-uk" in unknown.json()["message"]
    assert create(api, reporting_currency="usd").json()["error"] == "consolidation_refused"
    assert create(api).status_code == 201
    again = create(api)
    assert again.status_code == 409 and again.json()["error"] == "group_exists"
    nested = api.post("/api/v1/groups", json={"name": "Y", "members": [GROUP], "reporting_currency": "USD"})
    assert nested.status_code == 400 and nested.json()["error"] == "group_as_member"
    assert api.get("/api/v1/groups/group-nope").status_code == 404
    assert api.get("/api/v1/groups/demo").json()["error"] == "unknown_group"

    changed = api.patch(BASE, json={"name": "Demo Holdings", "members": ["demo"]}).json()
    assert (changed["name"], [m["tenant_id"] for m in changed["members"]]) == ("Demo Holdings", ["demo"])
    assert changed["updated_by"] == "controller"
    api.patch(BASE, json={"members": ["demo", UK]})

    chart = api.get(f"{BASE}/chart").json()
    assert chart["name"] == "yoraito-default" and len(chart["accounts"]) == 36
    cta = next(a for a in chart["accounts"] if a["role"] == "cta")
    assert (cta["code"], cta["section"], cta["statement"]) == ("3900", "equity", "BalanceSheet")
    bad = api.put(f"{BASE}/chart", json={"name": "mine", "accounts": [
        {"code": "1000", "name": "Cash", "section": "current_assets"},
        {"code": "1000", "name": "Bank", "section": "nowhere"}]})
    assert bad.status_code == 400 and bad.json()["error"] == "invalid_chart"
    assert "code 1000 is used more than once" in bad.json()["problems"]

    incomplete = consolidate(api)
    assert incomplete.status_code == 409 and incomplete.json()["error"] == "mapping_incomplete"
    assert len(incomplete.json()["report"]["unmapped"]) == 16
    api.post(f"{BASE}/mapping/suggest")
    api.post(f"{BASE}/mapping/confirm", json={"min_confidence": 0})
    no_tb = consolidate(api, end="2026-09-30")
    assert no_tb.status_code == 409 and no_tb.json()["error"] == "missing_data"
    assert "no Accrual trial balance as of 2026-09-30" in no_tb.json()["message"]


# -- consolidation, rates, reports ---------------------------------------------------------------------


def test_missing_rates_are_refused_and_named(api, companies):
    ready_group(api, rates=False)
    refused = consolidate(api)
    assert refused.status_code == 409 and refused.json()["error"] == "missing_rates"
    assert refused.json()["message"] == ("missing exchange rates: closing GBP->USD rate at 2026-10-31; "
                                         "average GBP->USD rate for 2026-01-01..2026-10-31")
    api.put(f"{BASE}/fx-rates", json={"rates": gbp_rates(monthly=False)})
    monthly = consolidate(api).json()  # the trial balance can run now; the P&L by month needs each month's rate
    assert monthly["error"] == "missing_rates" and len(monthly["missing"]) == 10
    assert monthly["missing"][0]["description"] == "average GBP->USD rate for 2026-01-01..2026-01-31"
    assert api.get(f"/api/v1/tenants/{GROUP}/reports/ProfitAndLoss/table").status_code == 404  # nothing stored

    stored = api.get(f"{BASE}/fx-rates").json()["rates"]
    assert len(stored) == 2 and stored[0]["entered_by"] == "controller"
    assert api.delete(f"{BASE}/fx-rates", params={"from_currency": "GBP", "rate_type": "closing",
                                                  "end_date": END}).json()["deleted"] is True
    assert api.delete(f"{BASE}/fx-rates", params={"from_currency": "GBP", "rate_type": "closing",
                                                  "end_date": END}).status_code == 404


def test_consolidate_then_read_the_reports(api, companies):
    ready_group(api)
    result = consolidate(api)
    assert result.status_code == 200, result.text
    body = result.json()
    tb = body["trial_balance"]
    assert tb["balanced"] is True and tb["debit"] == tb["credit"] and tb["as_of"] == END
    members = {m["tenant_id"]: m for m in body["members"]}
    assert (members["demo"]["currency"], members["demo"]["closing_rate"]) == ("USD", "1")
    assert (members[UK]["currency"], members[UK]["closing_rate"]) == ("GBP", "1.3000000000")
    assert set(body["reports"]) == {"ProfitAndLoss", "BalanceSheet"}

    # The group's reports through the same routes as a company's.
    pnl = api.get(f"/api/v1/tenants/{GROUP}/reports/ProfitAndLoss/table").json()
    names = [c["name"] for c in pnl["columns"]]
    assert names[:2] == ["Line", "Jan 2026"] and names[-7:] == ["demo", "Demo UK", "Eliminations", "Total", "Key",
                                                                "Section", "Kind"]
    revenue = report_row(api, "ProfitAndLoss", key="4100")
    assert (revenue["demo"], revenue["Demo UK"], revenue["Total"]) == (61230.15, 76537.69, 137767.84)
    assert report_row(api, "ProfitAndLoss", line="Net Income")["Total"] == 81517.84
    assert report_row(api, "BalanceSheet", key="1000")["Total"] == 110495.58  # 47,900.25 + 48,150.25 x 1.30
    assert report_row(api, "BalanceSheet", line="Total Assets")["Total"] == \
        report_row(api, "BalanceSheet", line="Total Liabilities and Equity")["Total"]
    assert report_row(api, "BalanceSheet", key="3900")["Demo UK"] == 1811.51  # the translation adjustment

    flat = api.get(f"/api/v1/tenants/{GROUP}/trial-balance").json()
    assert flat["snapshot_id"] == tb["snapshot_id"] and flat["as_of"] == END and len(flat["rows"]) == 9
    assert round(sum(r["debit"] for r in flat["rows"]), 2) == round(sum(r["credit"] for r in flat["rows"]), 2)

    stored = api.get(f"{BASE}/trial-balance").json()
    assert stored["stored"] is True and stored["snapshot_id"] == tb["snapshot_id"] and stored["balanced"] is True
    cash = next(line for line in stored["lines"] if line["code"] == "1000")
    assert cash["by_member"] == {"demo": "47900.2500", UK: "62595.3300"} and cash["net"] == "110495.5800"
    uk_cash = next(c for c in cash["contributions"] if c["member_tenant_id"] == UK)
    assert (uk_cash["account_id"], uk_cash["local_amount"], uk_cash["rate"]) == ("35", "48150.2500", "1.3000000000")
    live = api.get(f"{BASE}/trial-balance", params={"as_of": END}).json()
    assert live["stored"] is False and live["balanced"] is True
    assert {x["code"]: Decimal(x["net"]) for x in live["lines"]} == {x["code"]: Decimal(x["net"]) for x in stored["lines"]}

    shown = api.get(BASE).json()
    assert shown["last_consolidation"]["as_of"] == END and shown["last_consolidation"]["include_suggested"] is False
    assert {r["report"] for r in shown["reports"]} == {"ProfitAndLoss", "BalanceSheet"}

    query = api.post(f"/api/v1/tenants/{GROUP}/query", json={
        "sql": "SELECT member_tenant_id, amount FROM consolidation_detail WHERE standard_code = '1000' ORDER BY 1"})
    assert query.json()["rows"] == [["demo", "47900.2500"], [UK, "62595.3300"]]
    lineage = api.get(f"/api/v1/tenants/{GROUP}/lineage/trial-balance/1000").json()
    assert [c["member_tenant_id"] for c in lineage["consolidation"]["contributions"]] == ["demo", UK]
    assert lineage["ledger"] is None and "consolidated line" in lineage["note"]


def test_elimination(api, companies):
    ready_group(api)
    lines = [{"standard_code": "2000", "debit": "500.00", "memo": "owed to demo-uk"},
             {"standard_code": "1100", "credit": "500.00"}]
    added = api.post(f"{BASE}/eliminations", json={"entry_date": END, "description": "Intercompany balance",
                                                   "lines": lines})
    assert added.status_code == 201
    entry = added.json()
    assert (entry["entry_id"], entry["currency"], entry["created_by"]) == ("E0001", "USD", "controller")
    unbalanced = api.post(f"{BASE}/eliminations", json={"entry_date": END, "description": "x", "lines": [
        {"standard_code": "2000", "debit": "500"}, {"standard_code": "1100", "credit": "400"}]})
    assert unbalanced.status_code == 400 and "does not balance" in unbalanced.json()["message"]
    assert [e["entry_id"] for e in api.get(f"{BASE}/eliminations").json()["entries"]] == ["E0001"]

    assert consolidate(api).json()["trial_balance"]["balanced"] is True
    receivable = report_row(api, "BalanceSheet", key="1100")
    payable = report_row(api, "BalanceSheet", key="2000")
    assert (receivable["Eliminations"], receivable["Total"]) == (-500.0, 28020.0)  # 12,400 + 12,400 x 1.30 - 500
    assert (payable["Eliminations"], payable["Total"]) == (-500.0, 14036.23)
    assert report_row(api, "BalanceSheet", line="Total Assets")["Total"] == \
        report_row(api, "BalanceSheet", line="Total Liabilities and Equity")["Total"]
    line = next(x for x in api.get(f"{BASE}/trial-balance").json()["lines"] if x["code"] == "1100")
    assert line["eliminations"] == "-500.0000"
    assert [(c["contributor"], c["account_id"]) for c in line["contributions"]][-1] == ("elimination", "E0001")

    assert api.delete(f"{BASE}/eliminations/E0001").json()["deleted"] == "E0001"
    assert api.delete(f"{BASE}/eliminations/E0001").status_code == 404


# -- groups beside companies ---------------------------------------------------------------------------


def test_groups_are_not_companies_and_never_synced(api, services, companies):
    create(api)
    listed = api.get("/api/v1/tenants").json()
    assert [(t["tenant_id"], t["kind"]) for t in listed["tenants"]] == [("demo", "company"), (UK, "company")]
    assert [(g["tenant_id"], g["kind"], g["name"]) for g in listed["groups"]] == [(GROUP, "group", "Demo Group")]
    page = api.get("/").text
    companies_part, groups_part = page.split("Consolidation groups:")
    assert GROUP not in companies_part and GROUP in groups_part

    refused = api.post(f"/api/v1/connections/{GROUP}/sync", json={"mode": "full"})
    assert refused.status_code == 400 and refused.json()["detail"] == "groups_are_not_synced"
    with pytest.raises(ValueError, match="consolidation group"):
        services.registry.add(GROUP, "quickbooks", "1")
    with pytest.raises(ValueError, match="never connected or synced"):
        services.runner.run_now(GROUP)
    # Even a connections file edited by hand never makes a group a connection or due for a sync.
    services.registry._write({"qbo-1": {"provider": "quickbooks", "account_id": "1"},
                              GROUP: {"provider": "quickbooks", "account_id": "2"}})
    assert list(services.registry.all()) == ["qbo-1"]
    assert services.runner.due(datetime.now(timezone.utc)) == ["qbo-1"]
    assert [c["tenant_id"] for c in api.get("/api/v1/sync/status").json()["companies"]] == ["qbo-1"]

    assert api.get(f"/api/v1/tenants/{GROUP}/tables/pnl-quarterly").json()["detail"] == "tables_are_for_companies"


def test_templates_take_a_group_id(api, companies):
    assert templates.default_templates(GROUP) == ["trial-balance", "pnl-monthly", "balance-sheet"]
    assert templates.default_templates("demo") == templates.ALL_TEMPLATES
    spec = templates.workbook_spec(templates.default_templates(GROUP), GROUP, PORT)
    assert spec["queries"][0] == {"name": "YoraitoTenant", "formula": templates.excel.tenant_parameter_m(GROUP)}
    pnl = next(q for q in spec["queries"] if q["name"] == "ProfitAndLossByMonth")
    assert '"/reports/ProfitAndLoss/table"' in pnl["formula"] and "YoraitoTenant" in pnl["formula"]
    with pytest.raises(ValueError, match="consolidation group"):
        templates.workbook_spec(["ar-aging"], GROUP, PORT)
    create(api)
    pushed = api.post(f"/api/v1/tenants/{GROUP}/excel-online/push", json={"tables": ["ar-aging"]})
    assert pushed.status_code == 400 and "trial-balance, pnl-monthly, balance-sheet" in pushed.json()["detail"]


def test_cli_groups(api, services, companies, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_api", lambda settings, store: api)
    monkeypatch.setattr(cli, "_secrets", lambda args: services.secrets)
    cli.main(["groups", "create", "--name", "Demo Group", "--members", f"demo,{UK}", "--currency", "USD"])
    assert f'"group_id": "{GROUP}"' in capsys.readouterr().out
    cli.main(["groups", "list"])
    assert GROUP in capsys.readouterr().out
    cli.main(["groups", "suggest", "--group", GROUP])
    assert "Suggested 16 rule(s)" in capsys.readouterr().err
    cli.main(["groups", "validate", "--group", GROUP, "--as-of", END])
    assert "Not ready: 16 account(s) with a balance have only an unconfirmed suggestion" in capsys.readouterr().err
    with pytest.raises(SystemExit) as stopped:
        cli.main(["groups", "consolidate", "--group", GROUP, "--start", "2026-01-01", "--end", END])
    assert str(stopped.value.code).startswith("409 mapping_incomplete: mapping is not complete: 16 account(s)")


# -- the MCP tool --------------------------------------------------------------------------------------


mcp = pytest.importorskip("mcp")
from mcp import Client  # noqa: E402

from yoraito_sync.mcp_server import build_server  # noqa: E402


@pytest.fixture
def server(services, key, tmp_path, companies):
    app = TestClient(create_app(services), base_url=f"http://127.0.0.1:{PORT}")
    daemon = DaemonClient(f"http://127.0.0.1:{PORT}", key, http=app)
    audit = ToolAudit(tmp_path / "mcp_tool_calls.jsonl")
    srv = build_server(daemon, audit, tmp_path / "exports", key, PORT)
    srv.audit = audit
    return srv


def call(server, *calls):
    async def main():
        async with Client(server) as client:
            return [await client.call_tool(name, args) for name, args in calls]

    return asyncio.run(main())


def coa(server, **args):
    (result,) = call(server, ("sync_coa_map", args))
    return result


def test_mcp_tool_is_marked_as_changing_and_asks_first(server):
    async def main():
        async with Client(server) as client:
            return {t.name: t for t in (await client.list_tools()).tools}

    tool = asyncio.run(main())["sync_coa_map"]
    assert tool.annotations.read_only_hint is False and tool.annotations.open_world_hint is False
    assert "wait for their yes" in tool.description and "never make one up" in tool.description
    actions = tool.input_schema["properties"]["action"]["enum"]
    assert set(actions) == {"list_groups", "show_group", "show_mapping", "validate", "create_group", "suggest",
                            "set_rule", "confirm", "delete_rule", "set_fx_rate", "add_elimination", "consolidate"}


def test_mcp_consolidation_workflow(server):
    created = coa(server, action="create_group", name="Demo Group", members=["demo", UK], reporting_currency="USD")
    assert not created.is_error, created.content[0].text
    assert created.structured_content["did"].startswith(
        f"Created consolidation group {GROUP} (Demo Group) with members demo, demo-uk, reporting in USD")
    assert created.structured_content["changed"] is True
    listed = coa(server, action="list_groups").structured_content
    assert (listed["count"], listed["changed"]) == (1, False)

    suggested = coa(server, action="suggest", group_id=GROUP).structured_content
    assert suggested["did"].startswith(f"Added 16 suggested rule(s) to {GROUP}.")
    mapping = coa(server, action="show_mapping", group_id=GROUP, max_rows=3).structured_content
    assert mapping["counts"] == {"rules": 16, "confirmed": 0, "suggested": 16, "accounts": 16,
                                 "accounts_without_rule": 0}
    assert mapping["truncated"] is True and len(mapping["rules"]) == 3 and len(mapping["chart"]) == 36
    assert mapping["rules"][0]["account_id"] == "61"  # the least confident suggestion first
    checked = coa(server, action="validate", group_id=GROUP, as_of=END).structured_content
    assert checked["status"] == "not ready" and len(checked["awaiting_confirmation"]) == 16

    one = coa(server, action="confirm", group_id=GROUP, rules=["demo/61"]).structured_content
    assert one["did"].startswith(f"Confirmed 1 suggested rule(s) in {GROUP} (1 named rule(s))")
    rest = coa(server, action="confirm", group_id=GROUP, min_confidence=0).structured_content
    assert rest["did"].startswith("Confirmed 15 suggested rule(s)")
    bad = coa(server, action="confirm", group_id=GROUP, rules=["nonsense"])
    assert bad.is_error and "'<member_tenant_id>/<account_id>'" in bad.content[0].text
    mapped = coa(server, action="set_rule", group_id=GROUP, member_tenant_id="demo", account_id="13",
                 standard_code="6900", reason="general")
    assert mapped.structured_content["did"] == ("Mapped demo account Travel:Meals and Entertainment (13) to standard "
                                                "account 6900, as a confirmed rule by controller.")
    removed = coa(server, action="delete_rule", group_id=GROUP, member_tenant_id="demo", account_id="13")
    assert "Removed the rule for demo/13" in removed.structured_content["did"]
    coa(server, action="set_rule", group_id=GROUP, member_tenant_id="demo", account_id="13", standard_code="6500")
    missing = coa(server, action="set_rule", group_id=GROUP, member_tenant_id="demo")
    assert missing.is_error and "set_rule needs account_id, standard_code" in missing.content[0].text

    no_rates = coa(server, action="consolidate", group_id=GROUP, start="2026-01-01", end=END)
    assert no_rates.is_error and "missing exchange rates: closing GBP->USD rate at 2026-10-31" in no_rates.content[0].text
    rates = coa(server, action="set_fx_rate", group_id=GROUP, rates=gbp_rates()).structured_content
    assert rates["did"].startswith(f"Set 12 exchange rate(s) in {GROUP}: closing GBP->USD 2026-10-31 = 1.3000000000")
    entry = coa(server, action="add_elimination", group_id=GROUP, entry_date=END, description="Intercompany balance",
                lines=[{"standard_code": "2000", "debit": 500}, {"standard_code": "1100", "credit": "500.00"}])
    assert entry.structured_content["did"] == (f"Added elimination entry E0001 dated {END} to {GROUP}: "
                                               "Intercompany balance, 2 lines in USD.")
    done = coa(server, action="consolidate", group_id=GROUP, start="2026-01-01", end=END).structured_content
    assert done["trial_balance"]["balanced"] is True
    assert done["did"].startswith(f"Consolidated {GROUP} for 2026-01-01..{END} (Accrual) and stored the trial "
                                  f"balance as of {END} (snapshot {done['trial_balance']['snapshot_id']})")
    shown = coa(server, action="show_group", group_id=GROUP).structured_content
    assert shown["setup"] == {"rules": 16, "confirmed": 16, "suggested": 0, "fx_rates": 12, "eliminations": 1}

    reports, balance_sheet, lineage = call(
        server,
        ("sync_reports", {"tenant_id": GROUP}),
        ("sync_report", {"tenant_id": GROUP, "name": "BalanceSheet"}),
        ("sync_lineage", {"tenant_id": GROUP, "account_id": "1100"}),
    )
    assert {r["report"] for r in reports.structured_content["reports"]} == {"ProfitAndLoss", "BalanceSheet"}
    assert reports.structured_content["analyses"] == []
    receivable = next(r for r in balance_sheet.structured_content["rows"] if r["Key"] == "1100")
    assert (receivable["Eliminations"], receivable["Total"]) == (-500.0, 28020.0)
    kinds = [c["contributor"] for c in lineage.structured_content["consolidation"]["contributions"]]
    assert kinds == ["member", "member", "elimination"]


def test_mcp_calls_are_audited(server):
    coa(server, action="create_group", name="Demo Group", members=["demo", UK], reporting_currency="USD")
    coa(server, action="show_group", group_id=GROUP)
    coa(server, action="consolidate", group_id=GROUP, start="2026-01-01", end=END)
    entries = server.audit.entries()
    assert [(e["tool"], e["arguments"]["action"], e["status"]) for e in entries] == [
        ("sync_coa_map", "consolidate", "error"), ("sync_coa_map", "show_group", "ok"),
        ("sync_coa_map", "create_group", "ok")]
    assert "mapping is not complete" in entries[0]["error"]
    assert entries[2]["arguments"]["members"] == ["demo", UK]
    assert entries[2]["summary"] == f"tenant_id={GROUP} status=created"
    assert server.audit.verify() == (True, None)
