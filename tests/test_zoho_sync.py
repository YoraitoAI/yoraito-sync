"""Zoho Books in yoraito-sync: connect, build the connector, sync, against a
fake Zoho in the shapes Zoho's API reference documents."""

import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from starlette.testclient import TestClient

from yoraito_core import installkey
from yoraito_core.connectors.zoho.connector import ZohoConnector
from yoraito_core.secretstore import MemorySecretStore
from yoraito_core.storage import SnapshotStore
from yoraito_sync import APP
from yoraito_sync.daemon import ZOHO_APP_ENTRY, Services, create_app
from yoraito_sync.settings import Settings

ORG_A, ORG_B = "60001", "60002"
OK = {"code": 0, "message": "success"}


class FakeZoho:
    def __init__(self):
        self.token_posts = []  # (host, path, form)
        self.refresh_tokens = iter(["rt-1", "rt-2", "rt-3"])

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.path.startswith("/oauth/v2/token"):
            self.token_posts.append((url.host, url.path, {k: v[0] for k, v in parse_qs(request.content.decode()).items()}))
            if url.path.endswith("/revoke"):
                return httpx.Response(200, json={"status": "success"})
            return httpx.Response(200, json={"access_token": "at", "refresh_token": next(self.refresh_tokens),
                                             "expires_in": 3600, "api_domain": "https://www.zohoapis.eu"})
        assert url.host == "www.zohoapis.eu"
        path = url.path.removeprefix("/books/v3/")
        params = dict(url.params)
        if path == "organizations":
            return httpx.Response(200, json={**OK, "organizations": [
                {"organization_id": ORG_A, "name": "Brandt <GmbH>"}, {"organization_id": ORG_B, "name": "Brandt Ltd"}]})
        if path == f"organizations/{params.get('organization_id')}":
            return httpx.Response(200, json={**OK, "organization": {"organization_id": params["organization_id"],
                                                                    "name": "Brandt GmbH", "currency_code": "EUR",
                                                                    "fiscal_year_start_month": 0}})
        if path == "settings/currencies":
            return httpx.Response(200, json={**OK, "currencies": [{"currency_code": "EUR"}]})
        if path == "chartofaccounts":
            return httpx.Response(200, json={**OK, "chartofaccounts": [
                {"account_id": "bank", "account_name": "Bank", "account_type": "bank"},
                {"account_id": "sales", "account_name": "Sales", "account_type": "income"}]})
        if path == "chartofaccounts/accounttransactions":
            line = {"transaction_id": "inv1", "transaction_type": "invoice", "transaction_date": "2026-10-15",
                    "entry_number": "INV-1"}
            debit = params["account_id"] == "bank"
            return httpx.Response(200, json={**OK, "transactions": [
                {**line, "debit_amount": 750 if debit else "", "credit_amount": "" if debit else 750}]})
        if path in ("contacts", "items", "invoices", "bills"):
            return httpx.Response(200, json={**OK, path: []})
        return httpx.Response(404, json={"code": 5, "message": "Invalid URL Passed"})


@pytest.fixture
def fake():
    return FakeZoho()


@pytest.fixture
def services(tmp_path, monkeypatch, fake):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    secrets = MemorySecretStore()
    secrets.set(ZOHO_APP_ENTRY, json.dumps({"client_id": "zoho-app", "client_secret": "zoho-secret"}))
    return Services(settings=Settings(port=8765, sync_on_connect=False, sync_interval_minutes=0),
                    secrets=secrets, store=SnapshotStore(tmp_path / "storage"),
                    http=httpx.Client(transport=httpx.MockTransport(fake)))


@pytest.fixture
def api(services):
    client = TestClient(create_app(services), base_url="http://127.0.0.1:8765")
    client.headers[installkey.KEY_HEADER] = installkey.load_or_create(services.secrets, APP)
    return client


def connect(api, **extra):
    url = api.post("/api/v1/zoho/connect").json()["authorize_url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    # Zoho sends the browser back to localhost with the user's data centre.
    return api.get("/oauth/zoho/callback", params={"code": "c", "state": state, **extra},
                   headers={"Host": "localhost:8765"})


def test_connect_signs_in_at_the_users_data_centre_and_adds_every_organisation(api, services, fake):
    url = api.post("/api/v1/zoho/connect").json()["authorize_url"]
    query = parse_qs(urlparse(url).query)
    assert url.startswith("https://accounts.zoho.com/oauth/v2/auth?") and query["client_id"] == ["zoho-app"]
    assert query["redirect_uri"] == ["http://localhost:8765/oauth/zoho/callback"]
    page = connect(api, location="eu", **{"accounts-server": "https://accounts.zoho.eu"})
    assert page.status_code == 200, page.text
    assert "Brandt &lt;GmbH&gt;" in page.text and "Brandt Ltd" in page.text
    host, path, form = fake.token_posts[0]
    assert (host, path, form["grant_type"]) == ("accounts.zoho.eu", "/oauth/v2/token", "authorization_code")
    registry = services.registry.all()
    a, b = registry[f"zoho-{ORG_A}"], registry[f"zoho-{ORG_B}"]
    assert a["provider"] == "zoho" and a["account_id"] == ORG_A and a["api_domain"] == "https://www.zohoapis.eu"
    assert a["auth_id"] == b["auth_id"]
    assert "zoho-secret" not in json.dumps(registry)


def test_an_unknown_accounts_server_is_refused(api, services, fake):
    page = connect(api, **{"accounts-server": "https://accounts.zoho.evil.example"})
    assert page.status_code == 502 and "accounts server" in page.text
    assert fake.token_posts == [] and services.registry.all() == {}


def test_connect_needs_the_app_keys(api, services):
    services.secrets.delete(ZOHO_APP_ENTRY)
    response = api.post("/api/v1/zoho/connect")
    assert response.status_code == 409 and response.json()["detail"] == "zoho_app_not_configured"


def test_reconnecting_revokes_the_login_no_company_uses(api, services, fake):
    connect(api, **{"accounts-server": "https://accounts.zoho.eu"})
    first = services.registry.get(f"zoho-{ORG_A}")["auth_id"]
    connect(api, **{"accounts-server": "https://accounts.zoho.eu"})
    assert services.registry.get(f"zoho-{ORG_A}")["auth_id"] != first
    revokes = [(h, form) for h, p, form in fake.token_posts if p.endswith("/revoke")]
    assert revokes == [("accounts.zoho.eu", {"token": "rt-1"})]
    assert services.zoho().login(first) is None


def test_a_connected_organisation_syncs(api, services):
    connect(api, **{"accounts-server": "https://accounts.zoho.eu"})
    tenant = f"zoho-{ORG_A}"
    connector = services.connector(tenant)
    assert isinstance(connector, ZohoConnector) and connector.client.base_url == "https://www.zohoapis.eu/books/v3"
    assert services.runner.run_now(tenant, "full", wait=True)
    entry = services.sync_log.entries(tenant, limit=1)[0]
    assert not entry["error"], entry
    assert any("budgets" in note for note in entry["notes"])
    tb = services.store.sql(tenant, "SELECT account_id, debit, credit FROM trial_balance ORDER BY account_id").to_pylist()
    assert [(r["account_id"], float(r["debit"]), float(r["credit"])) for r in tb] == [("bank", 750.0, 0.0),
                                                                                      ("sales", 0.0, 750.0)]


def test_zoho_syncs_every_six_hours_by_default():
    settings = Settings()
    assert settings.zoho_sync_interval_minutes == 360
    assert not hasattr(settings, "zoho_client_secret")
