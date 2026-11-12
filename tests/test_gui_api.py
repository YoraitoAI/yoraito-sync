"""The window's and tray's way to the daemon (``yoraito_sync.gui.api``). No Tk windows here."""

import json
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from conftest import PORT
from yoraito_core import installkey
from yoraito_core.secretstore import MemorySecretStore
from yoraito_sync import APP, excel, templates
from yoraito_sync.daemon import create_app
from yoraito_sync.demo import load_demo
from yoraito_sync.gui import api as gui_api
from yoraito_sync.gui.api import DaemonApi, DaemonError
from yoraito_sync.settings import Settings


def real(services):
    """A DaemonApi on the real daemon app, reading the key from the daemon's keychain."""
    client = TestClient(create_app(services), base_url=f"http://127.0.0.1:{PORT}")
    return DaemonApi(services.settings, services.secrets, client=client)


class Recorder:
    def __init__(self, routes):
        self.routes = routes
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        status, body = self.routes.get((request.method, request.url.path), (404, {"detail": "not_found"}))
        return httpx.Response(status, json=body)


def mocked(routes, settings=None, secrets=None):
    recorder = Recorder(routes)
    settings = settings or Settings(port=PORT)
    client = httpx.Client(base_url=settings.base_url, transport=httpx.MockTransport(recorder))
    return DaemonApi(settings, secrets or MemorySecretStore(), client=client), recorder


def test_companies_come_from_the_daemon(services, key):
    api = real(services)
    assert api.companies() == []
    load_demo(services.store)
    # Connected, but its first sync has not written anything yet.
    services.registry.add("qbo-123", "quickbooks", "123", "Cobalt Ridge")
    assert api.companies() == [{"tenant_id": "demo", "name": "", "connected": False, "kind": "company"},
                               {"tenant_id": "qbo-123", "name": "Cobalt Ridge", "connected": True, "kind": "company"}]


def test_the_daemon_refuses_a_client_without_its_key(services, key):
    api = real(services)
    assert api.sync_status() == {"interval_minutes": 0, "companies": []}
    stranger = DaemonApi(services.settings, MemorySecretStore(), client=api._client)
    with pytest.raises(DaemonError) as err:
        stranger.companies()
    assert (err.value.status, err.value.code) == (401, "install_key_required")
    assert key not in str(err.value)


def test_every_call_sends_the_install_key():
    secrets = MemorySecretStore()
    key = installkey.load_or_create(secrets, APP)
    api, recorder = mocked({
        ("GET", "/api/v1/connections"): (200, {"connections": [{"tenant_id": "qbo-1", "company_name": "One"}]}),
        ("GET", "/api/v1/tenants"): (200, {"tenants": [{"tenant_id": "demo", "trial_balance": None}]}),
        ("GET", "/api/v1/sync/status"): (200, {"interval_minutes": 60, "companies": []}),
        ("POST", "/api/v1/connections/qbo-1/sync"): (202, {"started": True}),
        ("POST", "/api/v1/qbo/connect"): (200, {"authorize_url": "https://appcenter.intuit.com/connect/oauth2"}),
        ("POST", "/api/v1/google/connect"): (200, {"authorize_url": "https://accounts.google.com/o/oauth2"}),
        ("POST", "/api/v1/tenants/demo/sheets/push"): (200, {"spreadsheet_id": "s", "url": "u", "rows": 8}),
        ("POST", "/api/v1/session-code"): (200, {"url": "http://127.0.0.1:8765/session?code=c"}),
    }, secrets=secrets)
    api.companies()
    api.sync_status()
    assert api.sync_all() == (["qbo-1"], [])
    api.connect_qbo()
    api.connect_google()
    api.push_sheets("demo")
    api.session_url()
    assert len(recorder.requests) == 9
    assert all(r.headers[installkey.KEY_HEADER] == key for r in recorder.requests)


@pytest.mark.parametrize("settings, body", [
    (Settings(port=PORT, qbo_hosted_exchange_url="https://auth.example", qbo_hosted_client_id="app",
              qbo_byo_redirect_uri="https://relay.example/qbo.html"),
     {"mode": "hosted", "environment": "production"}),
    (Settings(port=PORT, qbo_byo_redirect_uri="http://localhost:8765/oauth/qbo/callback", qbo_environment="sandbox"),
     {"mode": "byo", "environment": "sandbox"}),
    (Settings(port=PORT, qbo_mode="byo", qbo_hosted_exchange_url="https://auth.example", qbo_hosted_client_id="app"),
     {"mode": "byo", "environment": "production"}),
])
def test_connect_quickbooks_uses_the_login_in_settings(settings, body):
    api, recorder = mocked({("POST", "/api/v1/qbo/connect"): (200, {"authorize_url": "https://intuit.example"})},
                           settings)
    assert api.connect_qbo() == "https://intuit.example"
    assert json.loads(recorder.requests[0].content) == body


def test_connect_quickbooks_against_the_daemon(services, key):
    services.settings.qbo_environment = "sandbox"
    assert "client_id=yoraito-app" in real(services).connect_qbo()


def test_cli_qbo_connect_sends_the_same_login(monkeypatch):
    from yoraito_sync import cli

    settings = Settings(port=PORT, qbo_byo_redirect_uri="http://localhost:8765/oauth/qbo/callback",
                        qbo_environment="sandbox")
    recorder = Recorder({("POST", "/api/v1/qbo/connect"): (200, {"authorize_url": "https://intuit.example"})})
    monkeypatch.setattr(cli.Settings, "load", classmethod(lambda cls: settings))
    monkeypatch.setattr(cli, "_api", lambda s, store: httpx.Client(base_url=s.base_url,
                                                                   transport=httpx.MockTransport(recorder)))
    opened = []
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    cli.main(["--no-keychain", "qbo", "connect"])
    cli.main(["--no-keychain", "qbo", "connect", "--environment", "production"])
    assert [json.loads(r.content) for r in recorder.requests] == [{"mode": "byo", "environment": "sandbox"},
                                                                  {"mode": "byo", "environment": "production"}]
    assert opened == ["https://intuit.example"] * 2


def test_sync_all_skips_companies_already_syncing():
    api, recorder = mocked({
        ("GET", "/api/v1/connections"): (200, {"connections": [{"tenant_id": "qbo-1"}, {"tenant_id": "xero-abc"}]}),
        ("POST", "/api/v1/connections/qbo-1/sync"): (202, {"started": True}),
        ("POST", "/api/v1/connections/xero-abc/sync"): (409, {"detail": "sync_already_running"}),
    })
    assert api.sync_all() == (["qbo-1"], ["xero-abc"])
    assert [json.loads(r.content) for r in recorder.requests[1:]] == [{"mode": "auto"}] * 2


def test_syncing_the_demo_company_explains_why_not(services, key):
    load_demo(services.store)
    with pytest.raises(DaemonError) as err:
        real(services).sync("demo")
    assert err.value.code == "not_connected" and "nothing to sync" in str(err.value)


def test_errors_never_show_the_key():
    secrets = MemorySecretStore()
    key = installkey.load_or_create(secrets, APP)
    api, _ = mocked({("POST", "/api/v1/tenants/demo/sheets/push"): (502, {"detail": f"echoed {key} back"})},
                    secrets=secrets)
    with pytest.raises(DaemonError) as err:
        api.push_sheets("demo")
    assert key not in str(err.value) and "[install key]" in str(err.value)
    assert key not in api.safe_message(RuntimeError(f"powershell said {key}"))


def test_a_stopped_daemon_is_a_plain_message():
    def refuse(request):
        raise httpx.ConnectError("connection refused", request=request)

    settings = Settings(port=PORT)
    client = httpx.Client(base_url=settings.base_url, transport=httpx.MockTransport(refuse))
    api = DaemonApi(settings, MemorySecretStore(), client=client)
    assert api.running() is False
    with pytest.raises(DaemonError) as err:
        api.sync_status()
    assert err.value.status == 0 and str(err.value) == f"yoraito-sync is not running on port {PORT}."


def test_push_takes_a_sheet_link_or_nothing():
    api, recorder = mocked({("POST", "/api/v1/tenants/demo/sheets/push"): (200, {"rows": 8})})
    api.push_sheets("demo", "https://docs.google.com/spreadsheets/d/1aB_c-9/edit#gid=0")
    api.push_sheets("demo", "  ")
    assert [json.loads(r.content) for r in recorder.requests] == [{"spreadsheet_id": "1aB_c-9"},
                                                                  {"spreadsheet_id": None}]


def test_generate_excel_runs_the_cli_code_in_process(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(excel, "build_workbook",
                        lambda spec, out, key: seen.append((spec, out, key)) or {"out": str(out)})
    secrets = MemorySecretStore()
    key = installkey.load_or_create(secrets, APP)
    api = DaemonApi(Settings(port=PORT), secrets, client=httpx.Client(transport=httpx.MockTransport(lambda r: None)))
    api.build_workbook("demo", ["pnl-monthly"], tmp_path / "Book.xlsx")
    api.build_workbook("demo", [], tmp_path / "All.xlsx")
    assert seen == [(templates.workbook_spec(["pnl-monthly"], "demo", PORT), tmp_path / "Book.xlsx", key),
                    (templates.workbook_spec(templates.ALL_TEMPLATES, "demo", PORT), tmp_path / "All.xlsx", key)]


def test_open_path_uses_startfile_on_windows(monkeypatch):
    opened, launched = [], []
    monkeypatch.setattr(gui_api.os, "startfile", opened.append, raising=False)
    monkeypatch.setattr(gui_api.subprocess, "Popen", launched.append)
    path = Path("C:/Client Books/Yoraito demo.xlsx")
    monkeypatch.setattr(gui_api.sys, "platform", "win32")
    gui_api.open_path(path)
    monkeypatch.setattr(gui_api.sys, "platform", "darwin")
    gui_api.open_path("/Users/me/Client Books/x.xlsx")
    assert opened == [str(path)]
    assert launched == [["open", "/Users/me/Client Books/x.xlsx"]]


def test_tray_syncs_every_company_and_says_so(monkeypatch):
    from yoraito_sync.gui.tray import TrayIcon

    secrets = MemorySecretStore()
    key = installkey.load_or_create(secrets, APP)
    api, recorder = mocked({
        ("GET", "/api/v1/connections"): (200, {"connections": [{"tenant_id": "qbo-1"}]}),
        ("POST", "/api/v1/connections/qbo-1/sync"): (202, {"started": True}),
        ("GET", "/api/v1/sync/status"): (200, {"companies": [{"tenant_id": "qbo-1", "running": True}]}),
    }, secrets=secrets)
    tray = TrayIcon(api)
    notes = []
    monkeypatch.setattr(tray, "notify", lambda title, message: notes.append((title, message)))
    tray.sync_all()
    assert notes == [("Sync started", "Syncing 1 company.")]
    assert tray._status_text == "Syncing"
    assert all(r.headers[installkey.KEY_HEADER] == key for r in recorder.requests)


def test_the_window_and_tray_modules_import():
    pytest.importorskip("tkinter")
    import yoraito_sync.gui.app as app
    import yoraito_sync.gui.tray as tray

    assert callable(app.main) and app.YoraitoSyncGUI and tray.TrayIcon


def test_tray_module_loads_without_a_display(monkeypatch):
    # On a Linux server or CI there is no display: pystray's X11 backend raises
    # Xlib.error.DisplayNameError at import, not ImportError. The module must still load.
    import importlib
    import sys

    import yoraito_sync.gui.tray as tray

    class NoDisplay:
        def find_spec(self, name, path=None, target=None):
            if name == "pystray":
                raise RuntimeError('Bad display name ""')
            return None

    monkeypatch.delitem(sys.modules, "pystray", raising=False)
    monkeypatch.setattr(sys, "meta_path", [NoDisplay(), *sys.meta_path])
    assert importlib.reload(tray).HAS_TRAY is False
    monkeypatch.undo()
    importlib.reload(tray)


# -- the window's other tasks: connect, sync, Sheets, Excel for the web, key, AI, groups -----------------


def test_groups_are_in_the_company_list(services, key, api):
    load_demo(services.store)
    created = api.post("/api/v1/groups", json={"name": "Demo Group", "members": ["demo"], "reporting_currency": "USD"})
    assert created.status_code == 201, created.text
    listed = real(services).companies()
    assert listed[-1] == {"tenant_id": "group-demo-group", "name": "Demo Group", "connected": False, "kind": "group"}
    assert gui_api.company_label(listed[-1]) == "Consolidation group: Demo Group (group-demo-group)"
