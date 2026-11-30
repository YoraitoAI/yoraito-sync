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


def test_removing_a_company_from_the_window(services, key, monkeypatch):
    api = real(services)
    load_demo(services.store)
    services.registry.add("qbo-123", "quickbooks", "123", "Cobalt Ridge")
    assert api.remove_company("qbo-123") == {"tenant_id": "qbo-123", "disconnected": True, "login": "none",
                                             "data_deleted": False}
    assert [c["tenant_id"] for c in api.companies()] == ["demo"]
    assert api.remove_company("demo", delete_data=True)["data_deleted"] is True
    assert api.companies() == []
    with pytest.raises(DaemonError) as err:
        api.remove_company("demo")
    assert err.value.code == "unknown_company" and "neither connected nor stored" in str(err.value)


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
    assert gui_api.company_label(listed[0]) == "demo"
    assert gui_api.is_group("group-demo-group") and not gui_api.is_group("demo") and not gui_api.is_group(None)
    with pytest.raises(DaemonError) as err:  # the window disables Sync for a group; the daemon refuses it too
        real(services).sync("group-demo-group")
    assert err.value.code == "groups_are_not_synced" and "consolidating" in str(err.value)


def test_new_calls_reach_the_cli_routes_with_the_key():
    secrets = MemorySecretStore()
    key = installkey.load_or_create(secrets, APP)
    url = {"authorize_url": "https://login.example"}
    api, recorder = mocked({
        ("POST", "/api/v1/connections/qbo-1/sync"): (202, {"started": True}),
        ("GET", "/api/v1/sync/log"): (200, {"entries": [{"tenant_id": "qbo-1", "ok": True}]}),
        ("POST", "/api/v1/xero/connect"): (200, url),
        ("POST", "/api/v1/zoho/connect"): (200, url),
        ("POST", "/api/v1/sage/connect"): (200, url),
        ("POST", "/api/v1/netsuite/connect"): (200, url),
        ("POST", "/api/v1/microsoft/connect"): (200, url),
        ("GET", "/api/v1/tally/companies"): (200, {"companies": [{"name": "Kumar Traders", "connected": False}]}),
        ("POST", "/api/v1/tally/connect"): (200, {"tenant_id": "tally-1", "company_name": "Kumar Traders",
                                                  "sync_started": True}),
        ("GET", "/api/v1/tenants/demo/sheets/target"): (200, {"tenant_id": "demo", "spreadsheet_id": None}),
        ("POST", "/api/v1/session-code"): (200, {"url": "http://127.0.0.1:8765/session?code=c"}),
        ("POST", "/api/v1/tenants/demo/excel-online/push"): (202, {"started": True}),
        ("GET", "/api/v1/tenants/demo/excel-online/status"): (200, {"running": False}),
    }, secrets=secrets)
    api.sync("qbo-1", "full")
    assert api.sync_log("qbo-1") == [{"tenant_id": "qbo-1", "ok": True}]
    assert {api.connect(system) for system in ("xero", "zoho", "sage")} == {"https://login.example"}
    assert api.connect("netsuite", " 1234567_SB1 ") == api.connect_microsoft() == "https://login.example"
    assert api.tally_companies("ACCOUNTS-PC", 9001)[0]["name"] == "Kumar Traders"
    assert api.connect_tally(" Kumar Traders ", "", 9000)["tenant_id"] == "tally-1"
    assert api.sheet_target("demo")["spreadsheet_id"] is None
    assert api.picker_url("demo").startswith("http://127.0.0.1:8765/session?code=")
    api.excel_online_push("demo", ["trial-balance", "ar-aging"])
    assert api.excel_online_status("demo") == {"running": False}

    sent = {(r.method, r.url.path): r for r in recorder.requests}
    assert all(r.headers[installkey.KEY_HEADER] == key for r in recorder.requests)
    assert json.loads(sent["POST", "/api/v1/connections/qbo-1/sync"].content) == {"mode": "full"}  # sync now --full
    assert dict(sent["GET", "/api/v1/sync/log"].url.params) == {"tenant_id": "qbo-1", "limit": "10"}
    assert json.loads(sent["POST", "/api/v1/netsuite/connect"].content) == {"account_id": "1234567_SB1"}
    assert dict(sent["GET", "/api/v1/tally/companies"].url.params) == {"host": "ACCOUNTS-PC", "port": "9001"}
    assert json.loads(sent["POST", "/api/v1/tally/connect"].content) == {"company": "Kumar Traders",
                                                                         "host": "localhost", "port": 9000}
    # The Picker page through a session link, as `sheets pick` opens it.
    assert json.loads(sent["POST", "/api/v1/session-code"].content) == {"next": "/sheets/pick?tenant=demo"}
    assert json.loads(sent["POST", "/api/v1/tenants/demo/excel-online/push"].content) == {
        "tables": ["trial-balance", "ar-aging"]}


def test_netsuite_needs_an_account_id_before_anything_is_sent():
    api, recorder = mocked({})
    with pytest.raises(DaemonError, match="Company Information"):
        api.connect("netsuite", "  ")
    assert recorder.requests == []


def test_setup_messages_say_what_the_administrator_enters(services, key):
    for code in ("zoho_app_not_configured", "netsuite_app_not_configured", "netsuite_redirect_not_configured",
                 "sage_app_not_configured", "xero_client_not_configured", "hosted_exchange_not_configured",
                 "byo_app_not_configured", "google_client_not_configured", "google_picker_not_configured",
                 "microsoft_client_not_configured"):
        assert "administrator" in gui_api.MESSAGES[code] and "in Settings, on the " in gui_api.MESSAGES[code], code
        assert "yoraito-sync " not in gui_api.MESSAGES[code], code  # the installed app has no command line
    with pytest.raises(DaemonError) as err:
        real(services).connect("xero")
    assert str(err.value) == gui_api.MESSAGES["xero_client_not_configured"]
    assert "Settings, on the Xero tab" in str(err.value)


def test_text_for_the_window():
    assert gui_api.describe_target({"spreadsheet_id": None}) == "No spreadsheet chosen: each push creates a new one."
    assert gui_api.describe_target({"spreadsheet_id": "abc123", "title": "Board pack"}) == (
        "Pushes write to “Board pack”.")
    assert gui_api.describe_push({"running": True}) == "Pushing to Excel for the web..."
    assert gui_api.describe_push({"microsoft": {"configured": False}}).startswith("Microsoft is not set up")
    assert gui_api.describe_push({"microsoft": {"configured": True, "connected": False}}) == (
        "Microsoft is not connected.")
    done = {"microsoft": {"configured": True, "connected": True, "account": "kim@firm.example"},
            "last_push": {"ok": True, "finished_at": "2026-11-11T09:15:00+00:00", "name": "Demo (demo).xlsx",
                          "sheets": [{"sheet": "Trial Balance", "rows": 8}, {"sheet": "AR Aging", "rows": 4}]}}
    text = gui_api.describe_push(done)
    assert text.startswith("Signed in as kim@firm.example. Last push ") and text.endswith(
        ": 2 sheets to Demo (demo).xlsx.")
    ok = {"ok": True, "mode": "incremental", "finished_at": "2026-11-11T09:15:00+00:00",
          "reason": "3 month(s) changed or recent", "new_snapshots": 2, "months": ["2026-09", "2026-11"],
          "notes": ["Xero did not allow the Journals endpoint"]}
    lines = gui_api.describe_sync(ok).splitlines()
    assert lines[0].endswith("  Incremental sync done") and lines[0][:2].isdigit()
    assert lines[1:] == ["    Why this kind of sync: 3 month(s) changed or recent",
                         "    New snapshots: 2; ledger months pulled: 2026-09 to 2026-11",
                         "    Note: Xero did not allow the Journals endpoint"]
    failed = gui_api.describe_sync({"ok": False, "mode": "full", "started_at": "2026-11-11T08:00:00+00:00",
                                    "error": "ZohoDailyLimit: Zoho API 429"})
    assert failed.endswith("Full sync failed. ZohoDailyLimit: Zoho API 429")
    assert gui_api.local_time("not a time") == "not a time" and gui_api.local_time(None) == ""


# -- Settings (administrator) -----------------------------------------------------------------------------


def test_settings_are_checked_and_typed():
    changes = gui_api.check_settings({
        "qbo_mode": "byo", "qbo_environment": "sandbox",
        "qbo_byo_redirect_uri": "http://localhost:8765/oauth/qbo/callback",
        "qbo_hosted_exchange_url": " https://auth.example ", "xero_client_id": " xero-app ",
        "netsuite_redirect_uri": "", "google_client_secret": "", "google_app_id": "123456789012",
        "ms_tenant": "", "sync_interval_minutes": "30",
        "tally_allowed_hosts": "203.0.113.7, tally.vpn.example.com\n203.0.113.7"})
    assert changes == {"qbo_mode": "byo", "qbo_environment": "sandbox",
                       "qbo_byo_redirect_uri": "http://localhost:8765/oauth/qbo/callback",
                       "qbo_hosted_exchange_url": "https://auth.example", "xero_client_id": "xero-app",
                       "netsuite_redirect_uri": Settings().netsuite_redirect_uri, "google_app_id": "123456789012",
                       "ms_tenant": "common", "sync_interval_minutes": 30,
                       "tally_allowed_hosts": ["203.0.113.7", "tally.vpn.example.com"]}
    assert "google_client_secret" not in changes  # left empty: the saved one stays
    for values, message in [
        ({"sync_interval_minutes": "an hour"}, "whole number of minutes"),
        ({"sync_interval_minutes": "-5"}, "between 0"),
        ({"netsuite_redirect_uri": "http://relay.example/"}, "Relay page address must start with https://"),
        ({"qbo_hosted_exchange_url": "http://auth.example"}, "Hosted exchange URL must start with https://"),
        ({"tally_allowed_hosts": "http://203.0.113.7/"}, "is not a host name or address"),
        ({"google_app_id": "my-project"}, "digits only"),
        ({"ms_tenant": "contoso.com/../x"}, "Microsoft tenant must be"),
        ({"qbo_mode": "other"}, "QuickBooks login must be"),
        ({"port": "8766"}, "not a setting the Settings dialog changes"),
    ]:
        with pytest.raises(ValueError) as err:
            gui_api.check_settings(values)
        assert message in str(err.value), values


def test_app_keys_keep_or_need_their_secret():
    saved = {"client_id": "zoho-app", "client_secret": "s3cret"}
    check = gui_api.check_app_keys
    assert check("zoho", "", "", saved) is None  # nothing entered: leave the saved app
    assert check("zoho", "zoho-app", "", saved) is None  # unchanged
    assert check("zoho", "zoho-app", "new-secret", saved) == {"client_id": "zoho-app", "client_secret": "new-secret"}
    with pytest.raises(ValueError, match="Enter the Zoho app's client secret"):
        check("zoho", "another-app", "", saved)  # a new app needs its own secret
    with pytest.raises(ValueError, match="client ID"):
        check("sage", "", "secret", None)
    assert check("netsuite", "ns-client", "", None, public=True) == {"client_id": "ns-client", "client_secret": ""}
    with pytest.raises(ValueError, match="NetSuite integration record's client secret"):
        check("netsuite", "ns-client", "", None)


def test_app_keys_go_to_the_entries_the_daemon_reads(services, key):
    from yoraito_core.connectors.sage.auth import load_app

    from yoraito_sync import daemon

    assert gui_api.APP_KEY_ENTRIES == {"quickbooks": daemon.BYO_APP_ENTRY, "zoho": daemon.ZOHO_APP_ENTRY,
                                       "netsuite": daemon.NETSUITE_APP_ENTRY, "sage": daemon.SAGE_APP_ENTRY}
    api = real(services)
    for system in gui_api.APP_KEY_ENTRIES:
        api.save_app_keys(system, {"client_id": f"{system}-id", "client_secret": f"{system}-secret"})
    assert services.byo_app() == {"client_id": "quickbooks-id", "client_secret": "quickbooks-secret"}
    assert services.zoho_app()["client_secret"] == "zoho-secret"
    assert services.netsuite_app()["client_id"] == "netsuite-id"
    assert load_app(services.secrets) == ("sage-id", "sage-secret")
    shown = api.app_keys()
    assert shown["zoho"] == {"client_id": "zoho-id", "secret_saved": True, "saved": True}
    assert "-secret" not in json.dumps(shown)  # the dialog never gets a secret back


def test_saving_settings_writes_the_file_and_the_daemon_reads_it(services, key):
    from yoraito_core.paths import app_dir

    client = TestClient(create_app(services), base_url=f"http://127.0.0.1:{PORT}")
    window_settings = Settings(port=PORT)  # as if the daemon ran in another process
    api = DaemonApi(window_settings, services.secrets, client=client)
    try:
        result = api.save_settings({"xero_client_id": "xero-app", "sync_interval_minutes": 15,
                                    "tally_allowed_hosts": ["203.0.113.7"]})
        assert result == {"restart_needed": False}
        saved = json.loads((app_dir(APP) / "settings.json").read_text(encoding="utf-8"))
        assert (saved["xero_client_id"], saved["sync_interval_minutes"], saved["tally_allowed_hosts"]) == (
            "xero-app", 15, ["203.0.113.7"])
        # The daemon's settings and schedule, without a restart; and the window's own copy.
        assert services.settings.xero_client_id == window_settings.xero_client_id == "xero-app"
        assert services.settings.tally_allowed_hosts == ["203.0.113.7"]
        assert services.runner.interval_minutes == 15 and services.runner._thread is not None
        assert api.connect("xero").startswith("https://login.xero.com/")
    finally:
        services.runner.stop()


def test_reloading_takes_nothing_from_the_request(services, key, api):
    from yoraito_core.paths import app_dir

    path = app_dir(APP) / "settings.json"
    path.write_text(json.dumps({"port": 9999, "sync_interval_minutes": 0}), encoding="utf-8")
    reply = api.post("/api/v1/settings/reload", json={"tally_allowed_hosts": ["8.8.8.8"], "port": 1})
    assert reply.json() == {"reloaded": True, "restart_needed": True}  # the file names another port
    assert services.settings.tally_allowed_hosts == [] and services.settings.port == PORT
    path.write_text("{oops", encoding="utf-8")
    broken = api.post("/api/v1/settings/reload")
    assert broken.status_code == 409 and broken.json()["error"] == "bad_settings"
    assert "settings.json is not valid JSON at line 1" in broken.json()["message"]
    assert api.post("/api/v1/settings/reload", headers={installkey.KEY_HEADER: "wrong"}).status_code == 401


# -- the install key, the AI assistant, a second start --------------------------------------------------


def test_replacing_the_key_takes_effect_at_once(services, key):
    api = real(services)
    assert api.install_key() == key
    new = api.rotate_key()
    assert new != key and installkey.load_or_create(services.secrets, APP) == new
    assert api.sync_status()["companies"] == []  # the daemon takes the new key straight away
    assert key not in api.safe_message(RuntimeError(f"old {key}"))
    assert new not in api.safe_message(RuntimeError(f"new {new}"))


def test_the_ai_assistant_snippet(monkeypatch, capsys):
    import sys

    from yoraito_sync import cli

    source = cli.mcp_config()["mcpServers"]["yoraito-sync"]
    assert source == {"command": sys.executable, "args": ["-m", "yoraito_sync.cli", "mcp"]}
    monkeypatch.setattr(sys, "frozen", True, raising=False)  # the installed app
    assert cli.mcp_config()["mcpServers"]["yoraito-sync"] == {"command": sys.executable, "args": ["mcp"]}
    cli.main(["--no-keychain", "mcp", "config"])
    assert json.loads(capsys.readouterr().out) == cli.mcp_config()


def test_the_installed_app_runs_the_mcp_server_when_asked(monkeypatch):
    import yoraito_sync.__main__ as entry
    from yoraito_sync import cli

    pytest.importorskip("tkinter")
    import yoraito_sync.gui.app as app

    ran = []
    monkeypatch.setattr(cli, "main", lambda argv=None: ran.append(("cli", argv)))
    monkeypatch.setattr(app, "main", lambda secrets=None: ran.append(("window", None)))
    entry.main(["mcp"])
    entry.main([])
    entry.main(["--anything", "else"])
    assert ran == [("cli", ["mcp"]), ("window", None), ("window", None)]


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="a named Windows mutex")
def test_a_second_start_brings_the_first_window_forward(tmp_path):
    import threading

    from yoraito_sync.gui.instance import SingleInstance, instance_name

    name = instance_name(str(tmp_path))
    assert name.startswith("Local\\YoraitoSync-") and name == instance_name(str(tmp_path).upper())
    first, second = SingleInstance(name), SingleInstance(name)
    shown = threading.Event()
    try:
        assert first.acquire() is True
        first.listen(shown.set)
        assert second.acquire() is False
        assert second.show_first() is True
        assert shown.wait(5)
        other = SingleInstance(instance_name(str(tmp_path / "other")))
        assert other.acquire() is True  # another data folder
        other.close()
    finally:
        first.close()
        second.close()
    third = SingleInstance(name)
    assert third.acquire() is True  # the first one ended
    third.close()


def test_the_tray_menu_offers_add_company_when_the_window_is_there(monkeypatch):
    from yoraito_sync.gui import tray as tray_module

    asked = []
    alone = tray_module.TrayIcon(gui_api.DaemonApi(Settings(), MemorySecretStore()))
    with_window = tray_module.TrayIcon(gui_api.DaemonApi(Settings(), MemorySecretStore()),
                                       on_add_company=lambda: asked.append("add"))
    with_window._add_company()
    assert asked == ["add"]
    if tray_module.HAS_TRAY:
        texts = lambda icon: [str(item.text) for item in icon._build_menu().items]  # noqa: E731
        assert "Add company..." in texts(with_window) and "Add company..." not in texts(alone)


def test_the_window_has_add_company_next_to_the_company_list(monkeypatch):
    tk = pytest.importorskip("tkinter")
    from yoraito_sync.gui import app

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    for name in ("_pump", "_start_tray", "_start_daemon"):
        monkeypatch.setattr(app.YoraitoSyncGUI, name, lambda self: None)
    opened = []
    monkeypatch.setattr(app.YoraitoSyncGUI, "_open_connect", lambda self: opened.append("connect"))
    try:
        window = app.YoraitoSyncGUI(root, MemorySecretStore(), settings=Settings())
        button = window.add_company_button
        assert button.cget("text") == "Add company..."
        assert button.master.cget("text") == "Company"
        button.invoke()
        assert opened == ["connect"]
        window._show_sync_status()
        assert window.sync_status.cget("text") == app.NO_COMPANY_HINT
        assert "Add company..." in app.NO_COMPANY_HINT
    finally:
        root.destroy()
