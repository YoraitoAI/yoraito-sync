"""Excel for the web through the daemon: the Microsoft login routes, the push and its status, the CLI."""

import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from conftest import PORT
from fake_microsoft import FakeMicrosoft
from yoraito_core.secretstore import MemorySecretStore
from yoraito_core.storage import SnapshotStore
from yoraito_sync import cli, graph
from yoraito_sync.daemon import Services
from yoraito_sync.demo import load_demo
from yoraito_sync.settings import Settings


@pytest.fixture
def microsoft():
    return FakeMicrosoft()


@pytest.fixture
def services(tmp_path, cloud, microsoft, monkeypatch):
    """The conftest's services, with Microsoft's hosts answered by the fake."""
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    settings = Settings(port=PORT, google_client_id="g-client", google_client_secret="g-secret",
                        ms_client_id="ms-client", sync_on_connect=False, sync_interval_minutes=0)

    def route(request: httpx.Request) -> httpx.Response:
        if request.url.host in ("login.microsoftonline.com", "graph.microsoft.com"):
            return microsoft(request)
        return cloud(request)

    return Services(settings=settings, secrets=MemorySecretStore(), store=SnapshotStore(tmp_path / "storage"),
                    http=httpx.Client(transport=httpx.MockTransport(route)))


def connect(api) -> dict:
    """Log in to Microsoft through the daemon; returns the authorize URL's query."""
    url = api.post("/api/v1/microsoft/connect").json()["authorize_url"]
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    page = api.get("/oauth/microsoft/callback", params={"code": "ms-code", "state": q["state"]})
    assert page.status_code == 200, page.text
    return q


def wait_idle(services, tenant: str) -> None:
    deadline = time.monotonic() + 10
    while services.excel_pushes.is_running(tenant) and time.monotonic() < deadline:
        time.sleep(0.02)


def test_routes_need_the_install_key_except_the_callback(daemon):
    assert daemon.post("/api/v1/microsoft/connect").status_code == 401
    assert daemon.post("/api/v1/tenants/demo/excel-online/push", json={}).status_code == 401
    assert daemon.get("/api/v1/tenants/demo/excel-online/status").status_code == 401
    expired = daemon.get("/oauth/microsoft/callback", params={"code": "c", "state": "v1.unknown.8765"})
    assert expired.status_code == 400 and "Login link expired" in expired.text


def test_microsoft_login_with_pkce(api, services, microsoft):
    q = connect(api)
    parsed_redirect = urlparse(q["redirect_uri"])
    assert (parsed_redirect.netloc, parsed_redirect.path) == (f"localhost:{PORT}", "/oauth/microsoft/callback")
    assert q["client_id"] == "ms-client" and q["code_challenge_method"] == "S256"
    form = microsoft.token_forms[0]
    digest = hashlib.sha256(form["code_verifier"].encode()).digest()
    assert base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == q["code_challenge"]
    assert form["redirect_uri"] == q["redirect_uri"] and "client_secret" not in form
    assert json.loads(services.secrets.get(graph.SECRET_ENTRY))["refresh_token"] == "ms-refresh-1"
    # The state works once.
    again = api.get("/oauth/microsoft/callback", params={"code": "ms-code", "state": q["state"]})
    assert again.status_code == 400
    status = api.get("/api/v1/tenants/demo/excel-online/status").json()
    assert status["microsoft"] == {"configured": True, "connected": True, "account": "Ada Lovelace <ada@contoso.example>"}
    assert status["workbook"] is None and status["last_push"] is None and status["running"] is False


def test_login_failures_show_a_page(api):
    def state():
        url = api.post("/api/v1/microsoft/connect").json()["authorize_url"]
        return parse_qs(urlparse(url).query)["state"][0]

    cancelled = api.get("/oauth/microsoft/callback", params={"state": state(), "error": "access_denied"})
    assert cancelled.status_code == 400 and "cancelled" in cancelled.text
    failed = api.get("/oauth/microsoft/callback", params={
        "state": state(), "error": "invalid_request",
        "error_description": "AADSTS50011: The redirect URI <script>x</script> does not match.\nTrace ID: 1"})
    assert failed.status_code == 400 and "AADSTS50011" in failed.text
    assert "<script>x" not in failed.text and "Trace ID" not in failed.text
    refused = api.get("/oauth/microsoft/callback", params={"state": state(), "code": "stale"})
    assert refused.status_code == 502 and "invalid_grant" in refused.text


def test_microsoft_must_be_set_up(api, services):
    services.settings.ms_client_id = ""
    assert api.post("/api/v1/microsoft/connect").json()["detail"] == "microsoft_client_not_configured"
    assert api.get("/api/v1/tenants/demo/excel-online/status").json()["microsoft"]["configured"] is False
    services.settings.ms_client_id, services.settings.ms_tenant = "ms-client", "common/../x"
    reply = api.post("/api/v1/microsoft/connect")
    assert (reply.status_code, reply.json()["detail"]) == (409, "bad_ms_tenant")


def test_push_writes_the_workbook_and_reports_it(api, services, microsoft):
    load_demo(services.store)
    services.registry.add("demo", "quickbooks", "1", "Demo Co")
    connect(api)
    result = api.post("/api/v1/tenants/demo/excel-online/push", json={"tables": ["pnl-monthly"], "wait": True})
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["ok"] is True and body["created"] is True and body["name"] == "Demo Co (demo).xlsx"
    assert body["tables"] == ["trial-balance", "pnl-monthly"]
    assert [s["sheet"] for s in body["sheets"]] == ["Trial Balance", "P&L by Month"]
    assert body["sheets"][0]["rows"] == 9
    item = microsoft.file_named("Yoraito/Demo Co (demo).xlsx")
    assert microsoft.cell(item["id"], "Trial Balance", "B5")["value"] == "Checking"
    assert microsoft.cell(item["id"], "P&L by Month", "A4")["value"] == "Line"
    assert "Last pushed" in microsoft.cell(item["id"], "P&L by Month", "A2")["value"]

    status = api.get("/api/v1/tenants/demo/excel-online/status").json()
    assert status["workbook"] == {"name": "Demo Co (demo).xlsx", "url": item["webUrl"]}
    assert status["last_push"]["ok"] is True and status["last_push"]["url"] == item["webUrl"]
    # A second push writes into the same workbook.
    again = api.post("/api/v1/tenants/demo/excel-online/push", json={"wait": True}).json()
    assert again["created"] is False and again["workbook_id"] == item["id"]


def test_push_runs_in_the_background(api, services):
    load_demo(services.store)
    connect(api)
    started = api.post("/api/v1/tenants/demo/excel-online/push", json={"tables": ["all"]})
    assert started.status_code == 202
    assert started.json()["tables"][0] == "trial-balance" and len(started.json()["tables"]) == 22
    wait_idle(services, "demo")
    status = api.get("/api/v1/tenants/demo/excel-online/status").json()
    assert status["running"] is False and status["last_push"]["ok"] is True, status
    assert len(status["last_push"]["sheets"]) == 22


def test_push_refusals(api, services, microsoft):
    assert api.post("/api/v1/tenants/demo/excel-online/push", json={"tables": ["nope"]}).status_code == 400
    assert api.post("/api/v1/tenants/demo/excel-online/push", json={}).json()["detail"] == "no_trial_balance"
    load_demo(services.store)
    assert api.post("/api/v1/tenants/demo/excel-online/push", json={}).json()["detail"] == "microsoft_not_connected"
    connect(api)
    services.excel_pushes._running.add("demo")
    assert api.post("/api/v1/tenants/demo/excel-online/push", json={}).json()["detail"] == "push_already_running"
    services.excel_pushes._running.discard("demo")
    microsoft.drive_type = "personal"
    failed = api.post("/api/v1/tenants/demo/excel-online/push", json={"wait": True})
    assert failed.status_code == 502 and "work or school account" in failed.json()["detail"]
    last = api.get("/api/v1/tenants/demo/excel-online/status").json()["last_push"]
    assert last["ok"] is False and "work or school account" in last["error"] and last["finished_at"]


# -- the CLI ---------------------------------------------------------------------------------


@pytest.fixture
def run_cli(api, services, monkeypatch, capsys):
    opened: list[str] = []
    monkeypatch.setattr(cli, "_api", lambda settings, store: api)
    monkeypatch.setattr(cli, "_secrets", lambda args: services.secrets)
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    real_sleep = time.sleep
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: real_sleep(0.02))

    def run(*argv):
        cli.main(list(argv))
        return capsys.readouterr().out, opened

    return run


def test_cli_microsoft_connect_opens_the_login(run_cli):
    out, opened = run_cli("microsoft", "connect")
    assert "Finish the login" in out
    assert opened[0].startswith("https://login.microsoftonline.com/common/oauth2/v2.0/authorize?")


def test_cli_excel_online_push_and_status(run_cli, api, services):
    load_demo(services.store)
    connect(api)
    out, _ = run_cli("excel-online", "push", "--tenant", "demo", "--tables", "pnl-monthly", "ar-aging")
    assert "Pushing trial-balance, pnl-monthly, ar-aging" in out
    assert "Trial Balance: 9 rows" in out and "AR Aging:" in out
    assert "Workbook: demo.xlsx" in out and "https://contoso-my.sharepoint.example/demo.xlsx" in out
    out, _ = run_cli("excel-online", "status", "--tenant", "demo")
    assert json.loads(out)["last_push"]["ok"] is True


def test_cli_excel_online_push_reports_failures(run_cli, services):
    load_demo(services.store)
    with pytest.raises(SystemExit) as err:
        run_cli("excel-online", "push", "--tenant", "demo")
    assert "409" in str(err.value) and "microsoft_not_connected" in str(err.value)
