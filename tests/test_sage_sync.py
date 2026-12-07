"""Sage Accounting in yoraito-sync: connect, register every business of the login, revoke
logins no business uses, build the connector, sync, against a fake Sage (OAuth and API v3.1)
in the shapes yoraito-core's Sage tests use."""

import json
import math
from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from starlette.testclient import TestClient

from conftest import PORT, call_tools
from yoraito_core import installkey
from yoraito_core.connectors.sage.auth import load_app, save_app
from yoraito_core.connectors.sage.connector import SageConnector
from yoraito_core.secretstore import MemorySecretStore
from yoraito_core.storage import SnapshotStore
from yoraito_sync import APP, templates
from yoraito_sync.analysis_tables import analysis_table
from yoraito_sync.daemon import SAGE_APP_ENTRY, Services, create_app
from yoraito_sync.gui.api import MESSAGES
from yoraito_sync.settings import Settings

BUSINESS = "0d40342d0287cd6b13555c54afca6c90"  # ids from Sage's multi-business guide
OTHER = "49c196153fb1524b7d888cece84e8b12"
TENANT = f"sage-{BUSINESS}"
REDIRECT = f"http://localhost:{PORT}/oauth/sage/callback"


def ref(kind, key, name=None):
    return {"id": key, "displayed_as": name or key, "$path": f"/{kind}/{key}"}


def account(key, code, name, group, kind):
    return {"id": key, "displayed_as": f"{name} ({code})", "name": name, "nominal_code": code,
            "included_in_chart": True, "ledger_account_group": {"id": group, "displayed_as": group.title()},
            "ledger_account_type": ref("ledger_account_types", kind), "updated_at": "2025-04-01T09:00:00Z"}


ACCOUNTS = [
    account("la-bank", 1200, "Current", "ASSET", "BANK"),
    account("la-debtors", 1100, "Trade Debtors", "ASSET", "CURRENT_ASSETS"),
    account("la-capital", 3000, "Capital introduced", "EQUITY", "EQUITY"),
    account("la-sales", 4000, "Sales Type A", "INCOME", "SALES"),
    account("la-rent", 7100, "Rent", "EXPENSE", "OVERHEADS"),
]
NAMES = {a["id"]: a["displayed_as"] for a in ACCOUNTS}
# (id, date, type, reference, [(account, debit, credit)])
TRANSACTIONS = [
    ("t-capital", "2025-05-10", "JOURNAL", "JNL-1", [("la-bank", "10000.0", "0.0"), ("la-capital", "0.0", "10000.0")]),
    ("t-inv1", "2026-04-20", "SALES_INVOICE", "SI-1", [("la-debtors", "2400.0", "0.0"), ("la-sales", "0.0", "2400.0")]),
    ("t-rent1", "2026-09-30", "OTHER_PAYMENT", "RENT-1", [("la-rent", "500.0", "0.0"), ("la-bank", "0.0", "500.0")]),
]
UPDATED = "2026-10-01T09:00:00Z"


class FakeSage:
    page_cap = 2  # smaller than items_per_page, so lists page

    def __init__(self):
        self.user = "user-1"  # who signs in: Sage's requested_by_id
        self.businesses = [ref("businesses", BUSINESS, "Brightwater <Trading>"), ref("businesses", OTHER, "Client Two")]
        self.accounting_type = "accrual"
        self.token_posts = []
        self.revoked = []
        self.issued = 0
        self.calls = []  # (path, X-Business)

    def __call__(self, request):
        if request.url.host == "oauth.accounting.sage.com":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            if request.url.path == "/revoke":
                self.revoked.append(form)
                return httpx.Response(200, json={"success": "ok"})
            self.token_posts.append(form)
            if form.get("client_secret") != "sage-secret":
                return httpx.Response(400, json={"error": "invalid_client", "error_description": "bad client"})
            self.issued += 1
            return httpx.Response(200, json={
                "access_token": f"at-{self.issued}", "token_type": "bearer", "expires_in": 300, "scope": "readonly",
                "refresh_token": f"rt-{self.issued}", "refresh_token_expires_in": 2678400,
                "requested_by_id": self.user})
        assert request.url.host == "api.accounting.sage.com" and request.url.path.startswith("/v3.1/")
        name = request.url.path.removeprefix("/v3.1/")
        params = dict(request.url.params)
        business = request.headers.get("X-Business")
        self.calls.append((name, business))
        if name == "businesses":
            assert business is None
            return httpx.Response(200, json={**self.page(name, self.businesses, params), "$items_per_page": 2147483647})
        served = {"X-Business": business}
        mine = business == BUSINESS
        if name == f"businesses/{business}":
            return httpx.Response(200, json={"id": business, "name": "Brightwater Trading Ltd" if mine else "Client Two"})
        if name == "financial_settings":
            return httpx.Response(200, headers=served, json={
                "year_end_date": "2027-03-31", "accounting_type": self.accounting_type,
                "base_currency": ref("currencies", "GBP"), "multi_currency_enabled": False})
        if name == "services":
            return httpx.Response(403, headers=served, json=[{"$severity": "error", "$dataCode": "MultiUserAccessDenied",
                                                              "$message": "Access denied"}])
        if name == "trial_balance":  # documented for the UK, Ireland and Canada only
            return httpx.Response(404, headers=served, json=[{"$dataCode": "PathNotFound", "$message": "not found"}])
        lists = {
            "ledger_accounts": ACCOUNTS,
            "ledger_account_types": [ref("ledger_account_types", k) for k in ("BANK", "SALES", "OVERHEADS")],
            "contacts": [{"id": "cust-1", "displayed_as": "Acme Ltd", "name": "Acme Ltd", "is_active": True}],
            "products": [],
            "ledger_entries": self.window(self.entries(), params) if mine else [],
            "transactions": self.window(self.transaction_records(), params) if mine else [],
            "sales_invoices": [], "purchase_invoices": [],
        }
        if name in lists:
            return httpx.Response(200, headers=served, json=self.page(name, lists[name], params))
        return httpx.Response(404, json=[{"$dataCode": "PathNotFound", "$message": "The requested path is not found."}])

    def entries(self):
        return [{"id": f"{tid}-{i}", "displayed_as": number, "date": day, "debit": debit, "credit": credit,
                 "ledger_account": ref("ledger_accounts", acc, NAMES[acc]), "transaction": ref("transactions", tid, number),
                 "contact": None, "deleted": False, "description": number, "created_at": UPDATED, "updated_at": UPDATED}
                for tid, day, _, number, lines in TRANSACTIONS for i, (acc, debit, credit) in enumerate(lines)]

    def transaction_records(self):
        return [{"id": tid, "displayed_as": number, "date": day, "reference": number, "deleted": False,
                 "updated_at": UPDATED, "transaction_type": ref("transaction_types", kind), "contact": None, "total": 0.0}
                for tid, day, kind, number, _ in TRANSACTIONS]

    @staticmethod
    def window(records, params):
        return [r for r in records if (not params.get("from_date") or r["date"] >= params["from_date"])
                and (not params.get("to_date") or r["date"] <= params["to_date"])]

    def page(self, name, items, params):
        per = min(int(params.get("items_per_page", 20)), self.page_cap)
        pages = max(1, math.ceil(len(items) / per))
        number = min(int(params.get("page", 1)), pages)
        return {"$total": len(items), "$page": number, "$next": f"/{name}?page={number + 1}" if number < pages else None,
                "$back": None, "$itemsPerPage": per, "$items": items[(number - 1) * per:number * per]}


@pytest.fixture
def fake():
    return FakeSage()


@pytest.fixture
def services(tmp_path, monkeypatch, fake):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    services = Services(settings=Settings(port=PORT, sync_on_connect=False, sync_interval_minutes=0),
                        secrets=MemorySecretStore(), store=SnapshotStore(tmp_path / "storage"),
                        http=httpx.Client(transport=httpx.MockTransport(fake)))
    save_app(services.secrets, "sage-app", "sage-secret")
    return services


@pytest.fixture
def api(services):
    client = TestClient(create_app(services), base_url=f"http://127.0.0.1:{PORT}")
    client.headers[installkey.KEY_HEADER] = installkey.load_or_create(services.secrets, APP)
    return client


def connect(api, **params):
    url = api.post("/api/v1/sage/connect").json()["authorize_url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    # Sage sends the browser back to localhost with the country the user picked.
    return api.get("/oauth/sage/callback", params={"code": "GB/12abc", "state": state, "country": "GB", **params},
                   headers={"Host": f"localhost:{PORT}"})


def test_connect_sends_the_browser_to_sage_with_a_localhost_callback(api):
    url = api.post("/api/v1/sage/connect").json()["authorize_url"]
    parts = urlsplit(url)
    query = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == "https://www.sageone.com/oauth2/auth/central"
    assert query["filter"] == "apiv3.1" and query["client_id"] == "sage-app" and query["scope"] == "readonly"
    assert query["redirect_uri"] == REDIRECT and query["code_challenge_method"] == "S256"
    assert "sage-secret" not in url


def test_callback_registers_every_business_of_the_login(api, services, fake):
    page = connect(api)
    assert page.status_code == 200, page.text
    assert "Brightwater &lt;Trading&gt;" in page.text and "Client Two" in page.text
    assert services.registry.all() == {
        TENANT: {"provider": "sage", "account_id": BUSINESS, "company_name": "Brightwater <Trading>",
                 "auth_id": "user-1"},
        f"sage-{OTHER}": {"provider": "sage", "account_id": OTHER, "company_name": "Client Two", "auth_id": "user-1"},
    }
    form = fake.token_posts[0]
    assert form["grant_type"] == "authorization_code" and form["redirect_uri"] == REDIRECT
    assert form["client_secret"] == "sage-secret" and len(form["code_verifier"]) >= 43
    assert services.sage().login("user-1").country == "gb"
    assert "sage-secret" not in json.dumps(services.registry.all())


def test_another_user_taking_over_revokes_the_login_no_business_uses(api, services, fake):
    connect(api)
    connect(api)  # the same user again: the login is replaced, nothing to revoke
    assert fake.revoked == []
    fake.user = "user-2"
    connect(api)
    assert {e["auth_id"] for e in services.registry.all().values()} == {"user-2"}
    assert [form["token"] for form in fake.revoked] == ["rt-2"]
    assert services.sage().login("user-1") is None and services.sage().login("user-2") is not None


def test_a_login_with_no_business_is_revoked_unless_a_business_uses_it(api, services, fake):
    fake.businesses = []
    page = connect(api)
    assert page.status_code == 400 and "no active business" in page.text
    assert [form["token"] for form in fake.revoked] == ["rt-1"] and services.registry.all() == {}
    fake.businesses = [ref("businesses", BUSINESS, "Brightwater")]
    connect(api)
    fake.businesses = []
    connect(api)  # the same user, who still has Brightwater connected: keep the login
    assert len(fake.revoked) == 1 and services.sage().login("user-1") is not None


def test_the_connector_and_a_full_sync(api, services, fake):
    connect(api)
    connector = services.connector(TENANT)
    assert isinstance(connector, SageConnector) and connector.tenant_id == TENANT
    assert (connector.client.business_id, connector.client.auth_id) == (BUSINESS, "user-1")
    assert connector.client.auth is services.sage() and connector.client.limiter is services.sage_limiter
    assert services.runner.run_now(TENANT, "full", wait=True)
    entry = services.sync_log.entries(TENANT, limit=1)[0]
    assert entry["ok"] and not entry["error"], entry
    assert any("budgets" in note for note in entry["notes"])
    tb = services.store.sql(TENANT, "SELECT account_id, debit, credit FROM trial_balance").to_pylist()
    assert sum(r["debit"] for r in tb) == sum(r["credit"] for r in tb) > 0
    assert {r["account_id"]: r["debit"] for r in tb}["la-bank"] == Decimal("9500")
    # Every call for this business named it; no call fell back to Sage's "lead" business.
    assert all(business == BUSINESS for name, business in fake.calls if name != "businesses")
    # Sage's ledger_account_type ids give the balance-sheet analyses: bank 9,500 + debtors 2,400.
    capital = analysis_table(services.store, TENANT, "working-capital", date(2026, 10, 31), 4)
    assert {r["Key"]: r["Value"] for r in capital["rows"]}["working_capital"] == 11900.0
    found = templates.availability(services.store, TENANT, date.today(), 4)
    assert found["working-capital"] == (True, None)
    assert found["budget-vs-actual"] == (False, "Sage Accounting does not provide budgets")
    assert found["transaction-list"] == (False, "no transactions in the fiscal year to date")
    assert sum(ok for ok, _ in found.values()) == 19


def test_a_cash_basis_business_syncs_on_its_own_basis(api, services, fake):
    fake.accounting_type = "cash"
    connect(api)
    assert services.runner.run_now(TENANT, "full", wait=True)
    entry = services.sync_log.entries(TENANT, limit=1)[0]
    assert entry["ok"] and not entry["error"], entry
    assert services.states.load(TENANT).basis == "Cash"
    assert all(month.startswith("Cash.") for month in entry["months"])


def test_not_set_up(api, services, tmp_path):
    services.secrets.delete(SAGE_APP_ENTRY)
    response = api.post("/api/v1/sage/connect")
    assert response.status_code == 409 and response.json()["detail"] == "sage_app_not_configured"
    assert "in Settings, on the Sage tab" in MESSAGES["sage_app_not_configured"]  # the window's own dialog
    (missing,) = call_tools(services, tmp_path, ("sync_connect", {"provider": "sage"}))
    assert missing.is_error and "sage_app_not_configured" in missing.content[0].text
    assert "yoraito-sync sage set-app" in missing.content[0].text
    save_app(services.secrets, "sage-app", "sage-secret")
    (link,) = call_tools(services, tmp_path, ("sync_connect", {"provider": "sage"}))
    assert not link.is_error
    assert link.structured_content["authorize_url"].startswith("https://www.sageone.com/oauth2/auth/central?")
    assert "sage-secret" not in link.content[0].text


def test_saving_new_app_keys_takes_effect_without_a_restart(api, services):
    first = services.sage()
    save_app(services.secrets, "sage-app-2", "sage-secret-2")
    assert services.sage() is not first and services.sage().client_id == "sage-app-2"
    assert load_app(services.secrets) == ("sage-app-2", "sage-secret-2")


def test_sage_syncs_hourly_by_default(services):
    assert Settings().sage_sync_interval_minutes == 60
    assert services.runner.provider_intervals["sage"] == 60
