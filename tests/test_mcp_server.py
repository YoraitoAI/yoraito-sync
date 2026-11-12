"""The MCP server end to end in-process: an MCP client, the server, the daemon app, demo data."""

import asyncio
import sys

import pytest
from starlette.testclient import TestClient

from conftest import PORT
from yoraito_core.mcp import DaemonClient, ToolAudit
from yoraito_sync.daemon import create_app
from yoraito_sync.demo import load_demo
from yoraito_sync.mcp_server import SKILL_URI, build_server

mcp = pytest.importorskip("mcp")
from mcp import Client  # noqa: E402


@pytest.fixture
def server(services, key, tmp_path):
    load_demo(services.store)
    app = TestClient(create_app(services), base_url=f"http://127.0.0.1:{PORT}")
    daemon = DaemonClient(f"http://127.0.0.1:{PORT}", key, http=app)
    audit = ToolAudit(tmp_path / "mcp_tool_calls.jsonl")
    srv = build_server(daemon, audit, tmp_path / "exports", key, PORT)
    srv.audit = audit
    srv.exports = tmp_path / "exports"
    return srv


def call(server, *calls):
    async def main():
        async with Client(server) as client:
            return [await client.call_tool(name, args) for name, args in calls]

    return asyncio.run(main())


def test_tools_and_annotations(server):
    async def main():
        async with Client(server) as client:
            return (await client.list_tools()).tools

    tools = {t.name: t for t in asyncio.run(main())}
    assert set(tools) == {"sync_status", "sync_connect", "sync_pull", "sync_reports", "sync_report", "sync_query",
                          "sync_diff", "sync_lineage", "sync_schedule", "sync_export", "sync_coa_map"}
    for name in ("sync_status", "sync_reports", "sync_report", "sync_query", "sync_diff", "sync_lineage"):
        assert tools[name].annotations.read_only_hint is True, name
    assert tools["sync_pull"].annotations.open_world_hint is True
    assert tools["sync_export"].annotations.read_only_hint is False
    assert tools["sync_coa_map"].annotations.read_only_hint is False  # some of its actions change a group


def test_reading_tools(server):
    status, reports, pnl, tb, query, lineage = call(
        server,
        ("sync_status", {}),
        ("sync_reports", {"tenant_id": "demo"}),
        ("sync_report", {"tenant_id": "demo", "name": "ProfitAndLoss", "max_rows": 5}),
        ("sync_report", {"tenant_id": "demo", "name": "TrialBalance"}),
        ("sync_query", {"tenant_id": "demo", "sql": "SELECT sum(credit) - sum(debit) AS revenue FROM general_ledger "
                        "WHERE account_id = '1' AND transaction_date >= DATE '2026-01-01'"}),
        ("sync_lineage", {"tenant_id": "demo", "account_id": "1"}),
    )
    assert not any(r.is_error for r in (status, reports, pnl, tb, query, lineage))
    assert status.structured_content["schedule"] == {"interval_minutes": 0, "on": False}
    assert {r["report"] for r in reports.structured_content["reports"]} >= {"ProfitAndLoss", "BalanceSheet"}
    assert "budget-vs-actual" in reports.structured_content["analyses"]
    assert len(pnl.structured_content["rows"]) == 5 and pnl.structured_content["truncated"] is True
    assert len(tb.structured_content["rows"]) == 8
    assert query.structured_content["rows"] == [["61230.1500"]]
    assert lineage.structured_content["ledger"]["difference_from_trial_balance"] == "0.0000"


def test_status_lists_stored_companies_an_ai_can_read(server, services):
    """With only the sample company loaded nothing is connected, but the AI still has to find `demo`."""
    (status,) = call(server, ("sync_status", {}))
    content = status.structured_content
    assert content["companies"] == []
    assert [c["tenant_id"] for c in content["stored_companies"]] == ["demo"]
    assert content["stored_companies"][0]["note"] == "The built-in sample company."
    assert content["stored_companies"][0]["trial_balance_stored_at"]
    assert content["groups"] == []


def test_diff_between_the_last_two_syncs(server, services):
    (first,) = call(server, ("sync_diff", {"tenant_id": "demo"}))
    assert first.is_error and "Only one trial balance" in first.content[0].text
    load_demo(services.store, variant=2)
    (diff,) = call(server, ("sync_diff", {"tenant_id": "demo"}))
    changes = {c["account_id"]: c["delta"] for c in diff.structured_content["changes"]}
    assert changes == {"35": -250.0, "7": 250.0}


def test_errors_reach_the_model_as_messages(server):
    unknown, refused, missing = call(
        server,
        ("sync_report", {"tenant_id": "nobody", "name": "ProfitAndLoss"}),
        ("sync_query", {"tenant_id": "demo", "sql": "COPY (SELECT 1) TO 'x.csv'"}),
        ("sync_pull", {"tenant_id": "qbo-404"}),
    )
    assert unknown.is_error and "no_report" in unknown.content[0].text
    assert refused.is_error and "single read-only SELECT" in refused.content[0].text
    assert missing.is_error and "not_connected" in missing.content[0].text


def test_connect_returns_a_link_for_the_user(server):
    (qbo,) = call(server, ("sync_connect", {"provider": "quickbooks"}))
    assert not qbo.is_error
    assert qbo.structured_content["authorize_url"].startswith("https://appcenter.intuit.com/connect/oauth2?")
    # Xero needs the app's client id in settings; without it the daemon says so.
    (xero,) = call(server, ("sync_connect", {"provider": "xero"}))
    assert xero.is_error and "xero_client_not_configured" in xero.content[0].text
    assert "xero_client_id" in xero.content[0].text


def test_connect_zoho(server, services):
    # Without the Zoho app's keys the tool says how to add them.
    (missing,) = call(server, ("sync_connect", {"provider": "zoho"}))
    assert missing.is_error and "zoho_app_not_configured" in missing.content[0].text
    assert "yoraito-sync zoho set-app" in missing.content[0].text
    services.secrets.set("zoho:app", '{"client_id": "zoho-app", "client_secret": "zoho-secret"}')
    (zoho,) = call(server, ("sync_connect", {"provider": "zoho"}))
    assert not zoho.is_error
    assert zoho.structured_content["authorize_url"].startswith("https://accounts.zoho.com/oauth/v2/auth?")
    assert "zoho-secret" not in zoho.content[0].text


def test_schedule_change(server, services):
    (changed,) = call(server, ("sync_schedule", {"interval_minutes": 180}))
    assert changed.structured_content == {"interval_minutes": 180, "on": True}
    services.runner.stop()


def test_csv_export_never_overwrites(server):
    ok, again = call(
        server,
        ("sync_export", {"tenant_id": "demo", "format": "csv", "report": "AgedReceivables", "file_name": "ar"}),
        ("sync_export", {"tenant_id": "demo", "format": "csv", "report": "AgedReceivables", "file_name": "ar"}),
    )
    path = server.exports / "ar.csv"
    assert ok.structured_content == {"path": str(path), "rows": 3}
    text = path.read_text(encoding="utf-8-sig")
    assert text.splitlines()[0].startswith("Line,") and "Acme Corporation" in text
    assert again.is_error and "already exists" in again.content[0].text
    (bad,) = call(server, ("sync_export", {"tenant_id": "demo", "format": "csv", "report": "AgedReceivables",
                                           "file_name": "../escape"}))
    assert bad.is_error and not (server.exports.parent / "escape.csv").exists()


def test_csv_export_keeps_formula_text_as_text(server, services):
    """Names come from the accounting system; Excel must not run one as a formula when it opens the CSV."""
    import csv
    from decimal import Decimal

    from yoraito_core.ledger import to_table

    labels = ['=HYPERLINK("https://attacker.example","x")', "+cmd", "@SUM(A1)", "-2+3", "\tTab", "Rent"]
    cells = [{"tenant_id": "demo", "source_system": "quickbooks", "report_name": "Evil", "report_key": "Evil",
              "row_index": i, "row_kind": "data", "row_label": label, "row_ref": str(i), "column_index": 1,
              "column_key": "total", "column_title": "Total", "value_amount": Decimal("-5.25"), "source_ref": "x"}
             for i, label in enumerate(labels, 1)]
    services.store.write("demo", "report_cells", to_table("report_cells", cells), {"report": "Evil"}, partition="Evil")
    (ok,) = call(server, ("sync_export", {"tenant_id": "demo", "format": "csv", "report": "Evil", "file_name": "evil"}))
    assert not ok.is_error, ok.content
    with (server.exports / "evil.csv").open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == ["Line", "Total", "Key", "Section", "Kind"]
    assert [r[0] for r in rows[1:]] == ["'" + label for label in labels[:5]] + ["Rent"]
    assert {r[1] for r in rows[1:]} == {"-5.25"}  # numbers stay numbers, minus sign and all


def test_a_stopped_daemon_names_how_to_start_it(monkeypatch, tmp_path):
    """The installed app has no `serve` command, so its MCP server says to start the app instead."""
    import httpx

    from yoraito_sync import cli, mcp_server

    def refuse(request):
        raise httpx.ConnectError("connection refused", request=request)

    assert mcp_server.start_hint() == "Start it with: yoraito-sync serve"  # a source install
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert mcp_server.start_hint() == "Start the Yoraito Sync app (Start menu or desktop shortcut)."
    daemon = DaemonClient(f"http://127.0.0.1:{PORT}", "k" * 43, http=httpx.Client(transport=httpx.MockTransport(refuse)),
                          start_hint=mcp_server.start_hint())
    server = build_server(daemon, ToolAudit(tmp_path / "audit.jsonl"), tmp_path / "exports", "k" * 43, PORT)
    (status,) = call(server, ("sync_status", {}))
    assert status.is_error and "Start the Yoraito Sync app (Start menu or desktop shortcut)." in status.content[0].text

    started = []  # `yoraito-sync.exe mcp` builds its daemon client with the same hint
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(mcp_server, "run_stdio", lambda daemon, *rest: started.append(daemon.start_hint))
    cli.main(["--no-keychain", "mcp"])
    assert started == ["Start the Yoraito Sync app (Start menu or desktop shortcut)."]


def test_xlsx_export_explains_when_excel_is_missing(server, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    (result,) = call(server, ("sync_export", {"tenant_id": "demo"}))
    assert result.is_error and "Excel for Windows" in result.content[0].text


def test_every_call_is_audited(server):
    call(server, ("sync_status", {}), ("sync_query", {"tenant_id": "demo", "sql": "DROP TABLE trial_balance"}))
    entries = server.audit.entries()
    assert [(e["tool"], e["status"]) for e in entries] == [("sync_query", "error"), ("sync_status", "ok")]
    assert entries[0]["arguments"]["sql"] == "DROP TABLE trial_balance"
    assert server.audit.verify() == (True, None)


def test_skill_resource_and_prompt(server):
    async def main():
        async with Client(server) as client:
            skill = await client.read_resource(SKILL_URI)
            prompt = await client.get_prompt("review_month", {"tenant_id": "demo", "month": "2026-10"})
            return skill, prompt

    skill, prompt = asyncio.run(main())
    assert skill.contents[0].text.startswith("---\nname: yoraito-sync")
    assert "sync_lineage" in prompt.messages[0].content.text


# -- the yoraito-mcp pack -----------------------------------------------------------------


class SharedServer:
    """What yoraito-mcp's shared server offers a pack (yoraito-mcp docs/packs.md): tool, resource, prompt, skill."""

    def __init__(self):
        from yoraito_core.mcp import create_server

        self.server = create_server("shared", "test")
        self.skills = []

    def tool(self, *args, **kwargs):
        return self.server.tool(*args, **kwargs)

    def resource(self, *args, **kwargs):
        return self.server.resource(*args, **kwargs)

    def prompt(self, *args, **kwargs):
        return self.server.prompt(*args, **kwargs)

    def skill(self, path):
        self.skills.append(path)


def test_mcp_pack_entry_point():
    from importlib.metadata import entry_points

    from yoraito_sync.mcp_server import register

    (ep,) = [ep for ep in entry_points(group="yoraito.mcp_packs") if ep.name == "sync"]
    assert ep.load() is register


def test_mcp_pack_registers_the_same_tools_prompt_and_skill(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from yoraito_core.secretstore import MemorySecretStore
    from yoraito_sync.mcp_server import register

    monkeypatch.setattr("yoraito_core.secretstore.KeyringSecretStore", lambda service: MemorySecretStore())
    shared = SharedServer()
    register(shared, SimpleNamespace(contract=1, audit=ToolAudit(tmp_path / "shared.jsonl"), log=None))

    async def main():
        async with Client(shared.server) as client:
            return (await client.list_tools()).tools, (await client.list_prompts()).prompts

    tools, prompts = asyncio.run(main())
    assert {t.name for t in tools} == {"sync_status", "sync_connect", "sync_pull", "sync_reports", "sync_report",
                                       "sync_query", "sync_diff", "sync_lineage", "sync_schedule", "sync_export",
                                       "sync_coa_map"}
    assert [p.name for p in prompts] == ["review_month"]
    (skill,) = shared.skills
    assert skill.name == "yoraito-sync.md" and "name: yoraito-sync" in skill.read_text(encoding="utf-8")
