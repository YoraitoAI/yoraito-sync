import base64
import json
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from starlette.testclient import TestClient

from yoraito_core import installkey
from yoraito_core.connectors.xero.connector import XeroConnector
from yoraito_core.secretstore import MemorySecretStore
from yoraito_core.storage import SnapshotStore
from yoraito_sync import APP
from yoraito_sync.daemon import Services, create_app
from yoraito_sync.settings import Settings
from yoraito_sync.sync_loop import SyncLog, SyncResult, SyncStateStore, run_sync

ORG_A, ORG_B = "70784a63-d24b-46a9-a4db-0e70a274b056", "e0da6937-de07-4a14-adee-37abfac298ce"


def jwt(claims):
    return "h." + base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode() + ".s"


class FakeXeroLogin:
    def __init__(self):
        self.token_forms = []
        self.logins = 0
        # Organisations connected to the app, with the login (authEventId) that connected each.
        self.connections = [
            {"tenantId": ORG_A, "tenantType": "ORGANISATION", "tenantName": "Maple <Florist>", "authEventId": "ev-1"},
            {"tenantId": ORG_B, "tenantType": "ORGANISATION", "tenantName": "Demo Company (NZ)", "authEventId": "ev-1"},
            {"tenantId": "pm-1", "tenantType": "PRACTICEMANAGER", "tenantName": None, "authEventId": "ev-1"}]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "identity.xero.com":
            form = parse_qs(request.content.decode())
            self.token_forms.append(form)
            self.logins += form.get("grant_type") == ["authorization_code"]
            claims = {"xero_userid": "user-1", "authentication_event_id": f"ev-{self.logins}"}
            return httpx.Response(200, json={"access_token": jwt(claims), "expires_in": 1800,
                                             "refresh_token": "rt", "token_type": "Bearer"})
        if request.url.path == "/connections":
            event = request.url.params.get("authEventId")
            return httpx.Response(200, json=[c for c in self.connections if not event or c["authEventId"] == event])
        return httpx.Response(404)


@pytest.fixture
def xero_login():
    return FakeXeroLogin()


@pytest.fixture
def services(tmp_path, monkeypatch, xero_login):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    return Services(settings=Settings(port=8765, sync_on_connect=False, sync_interval_minutes=0,
                                      xero_client_id="xero-app"),
                    secrets=MemorySecretStore(), store=SnapshotStore(tmp_path / "storage"),
                    http=httpx.Client(transport=httpx.MockTransport(xero_login)))


@pytest.fixture
def api(services):
    client = TestClient(create_app(services), base_url="http://127.0.0.1:8765")
    client.headers[installkey.KEY_HEADER] = installkey.load_or_create(services.secrets, APP)
    return client


def test_xero_connect_flow(api, services, xero_login):
    url = api.post("/api/v1/xero/connect").json()["authorize_url"]
    q = parse_qs(urlparse(url).query)
    assert url.startswith("https://login.xero.com/identity/connect/authorize?")
    assert q["redirect_uri"] == ["http://localhost:8765/oauth/xero/callback"]
    assert q["code_challenge_method"] == ["S256"] and q["client_id"] == ["xero-app"]
    # Xero sends the browser back to localhost, which the guard accepts.
    page = api.get("/oauth/xero/callback", params={"code": "c", "state": q["state"][0]},
                   headers={"Host": "localhost:8765"})
    assert page.status_code == 200, page.text
    assert "Maple &lt;Florist&gt;" in page.text and "Demo Company (NZ)" in page.text
    form = xero_login.token_forms[0]
    assert "code_verifier" in form and "client_secret" not in form
    registry = services.registry.all()
    assert registry[f"xero-{ORG_A}"] == {"provider": "xero", "account_id": ORG_A, "company_name": "Maple <Florist>",
                                         "auth_id": "user-1"}
    assert f"xero-{ORG_B}" in registry and "xero-pm-1" not in registry
    assert json.loads(services.secrets.get("xero:user-1:login"))["refresh_token"] == "rt"
    replay = api.get("/oauth/xero/callback", params={"code": "c", "state": q["state"][0]},
                     headers={"Host": "localhost:8765"})
    assert replay.status_code == 400


def test_reconnecting_adds_only_the_organisations_ticked_this_time(api, services, xero_login):
    def connect():
        q = parse_qs(urlparse(api.post("/api/v1/xero/connect").json()["authorize_url"]).query)
        return api.get("/oauth/xero/callback", params={"code": "c", "state": q["state"][0]},
                       headers={"Host": "localhost:8765"})

    assert connect().status_code == 200
    started = []
    services.settings.sync_on_connect = True
    services.runner.run_now = lambda tenant_id, mode="auto", wait=False: started.append(tenant_id) or True
    # The same Xero user connects again and ticks one new organisation.
    xero_login.connections.append({"tenantId": "org-new", "tenantType": "ORGANISATION", "tenantName": "New Co",
                                   "authEventId": "ev-2"})
    page = connect()
    assert page.status_code == 200 and "New Co" in page.text and "Maple" not in page.text
    assert started == ["xero-org-new"]  # the earlier organisations are not re-synced
    assert set(services.registry.all()) == {f"xero-{ORG_A}", f"xero-{ORG_B}", "xero-org-new"}


def test_daemon_builds_a_xero_connector(api, services):
    services.registry.add(f"xero-{ORG_A}", "xero", ORG_A, "Maple", auth_id="user-1")
    connector = services.connector(f"xero-{ORG_A}")
    assert isinstance(connector, XeroConnector)
    assert (connector.tenant_id, connector.client.auth_id) == (f"xero-{ORG_A}", "user-1")
    assert connector.client.limiter is services.xero_limiter


def test_xero_needs_a_client_id(tmp_path, monkeypatch):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    services = Services(settings=Settings(port=8765, sync_interval_minutes=0), secrets=MemorySecretStore(),
                        store=SnapshotStore(tmp_path / "s"), http=httpx.Client())
    api = TestClient(create_app(services), base_url="http://127.0.0.1:8765")
    api.headers[installkey.KEY_HEADER] = installkey.load_or_create(services.secrets, APP)
    assert api.post("/api/v1/xero/connect").json() == {"detail": "xero_client_not_configured"}


def test_schedule_respects_each_providers_interval(services):
    now = datetime(2026, 11, 9, 12, 0, tzinfo=timezone.utc)
    services.registry.add("qbo-1", "quickbooks", "1", "Q")
    services.registry.add("xero-a", "xero", "a", "X", auth_id="u")
    services.registry.add("xero-new", "xero", "new", "N", auth_id="u")
    for tenant in ("qbo-1", "xero-a"):
        services.sync_log.append(SyncResult(tenant_id=tenant, mode="incremental",
                                            started_at=(now - timedelta(hours=2)).isoformat()))
    services.runner.interval_minutes = 60
    assert services.runner.due(now) == ["qbo-1", "xero-new"]  # Xero waits 4 hours, a new company never waits
    assert services.runner.due(now + timedelta(hours=2)) == ["qbo-1", "xero-a", "xero-new"]


class NotingConnector:
    provider, account_id, tenant_id = "xero", "a", "xero-a"

    def company_settings(self):
        from yoraito_core.connectors.base import CompanySettings

        return CompanySettings("X", "NZD", False, False, False, 4)

    def pull_all(self, store, start, end, basis="Accrual"):
        return {"general_ledger": {}, "notes": ["Xero did not allow the Journals endpoint"]}

    def pull_recent(self, *a, **k):
        return {}

    def changed_months(self, *a):
        return None


def test_connector_notes_reach_the_sync_log(tmp_path):
    log = SyncLog(tmp_path / "log.jsonl")
    result = run_sync(NotingConnector(), SnapshotStore(tmp_path / "s"), SyncStateStore(tmp_path), log,
                      today=date(2026, 11, 9))
    assert result.ok and result.notes == ["Xero did not allow the Journals endpoint"]
    assert log.entries("xero-a")[0]["notes"] == result.notes
