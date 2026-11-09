from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from starlette.testclient import TestClient

from fake_company import REALM, FakeCompany
from yoraito_core import installkey
from yoraito_core.connectors.quickbooks.auth import DirectExchanger, TokenSet, TokenVault
from yoraito_core.connectors.quickbooks.client import QboClient
from yoraito_core.connectors.quickbooks.connector import QuickBooksConnector
from yoraito_core.ratelimit import RateLimiter
from yoraito_core.secretstore import MemorySecretStore
from yoraito_core.storage import SnapshotStore
from yoraito_sync import APP
from yoraito_sync.daemon import Services, create_app
from yoraito_sync.settings import Settings
from yoraito_sync.sync_loop import (
    SyncLog,
    SyncState,
    SyncStateStore,
    default_history_start,
    run_sync,
    wait_until_idle,
)

NOW = datetime(2026, 11, 7, 12, 0, tzinfo=timezone.utc)
TENANT = f"qbo-{REALM}"


@pytest.fixture
def company():
    return FakeCompany()


@pytest.fixture
def http(company):
    return httpx.Client(transport=httpx.MockTransport(company))


class FakeClock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def fast_limiter():
    clock = FakeClock()
    return RateLimiter(clock=clock, sleep=clock.sleep)


@pytest.fixture
def client(http):
    vault = TokenVault(MemorySecretStore(), {"byo": DirectExchanger("id", "secret", http)})
    now = datetime.now().timestamp()
    vault.save(TokenSet("acc", "ref", now + 3600, now + 8_640_000, REALM), "sandbox", "byo")
    return QboClient(REALM, vault, http, environment="sandbox", limiter=fast_limiter(), sleep=lambda s: None)


@pytest.fixture
def parts(tmp_path):
    return SnapshotStore(tmp_path / "storage"), SyncStateStore(tmp_path / "sync"), SyncLog(tmp_path / "sync" / "log.jsonl")


def sync(client, parts, **kw):
    store, states, log = parts
    return run_sync(QuickBooksConnector(client), store, states, log, today=kw.pop("now", NOW).date(),
                    now=kw.pop("at", NOW), **kw)


def test_default_history_starts_at_previous_fiscal_year():
    assert default_history_start(date(2026, 11, 7), 4) == date(2025, 4, 1)
    assert default_history_start(date(2026, 2, 7), 4) == date(2024, 4, 1)
    assert default_history_start(date(2026, 11, 7), 1) == date(2025, 1, 1)


def test_first_sync_is_full(company, client, parts):
    store, states, log = parts
    result = sync(client, parts)
    assert result.ok, result.error
    assert (result.mode, result.reason) == ("full", "first sync")
    # April 2025 (start of the previous fiscal year) to November 2026, month by month.
    requests = company.gl_requests()
    assert requests[0] == ("2025-04-01", "2025-04-30")
    assert requests[-1] == ("2026-11-01", "2026-11-30")
    assert len(requests) == 20
    state = states.load(TENANT)
    assert (state.history_start, state.cdc_since, state.last_full_at) == ("2025-04-01", NOW.isoformat(), NOW.isoformat())
    _, ledger = store.read_current(TENANT, "general_ledger")
    assert sorted(set(ledger.column("transaction_id").to_pylist())) == ["120", "130"]
    assert log.entries(TENANT)[0]["mode"] == "full"


def test_incremental_pulls_only_changed_and_recent_months(company, client, parts):
    sync(client, parts)
    company.requests.clear()
    # Since the last sync: a new bill dated June 2025, and the October invoice deleted.
    company.transactions = [t for t in company.transactions if t["id"] != "130"]
    company.transactions.append({"id": "300", "type": "Bill", "date": "2025-06-30",
                                 "lines": [("7", "40.00", ""), ("33", "", "40.00")]})
    company.cdc_response = {"CDCResponse": [{"QueryResponse": [
        {"Bill": [{"Id": "300", "TxnDate": "2025-06-30"}]},
        {"Invoice": [{"Id": "130", "status": "Deleted"}]},
    ]}], "time": "2026-11-08T09:00:00Z"}
    later = NOW + timedelta(days=1)
    result = sync(client, parts, now=later, at=later)
    assert result.ok, result.error
    assert result.mode == "incremental"
    # June 2025 (the new bill), October 2026 (where the deleted invoice was stored),
    # and October/November 2026 as the recent months.
    assert company.gl_requests() == [("2025-06-01", "2025-06-30"), ("2026-10-01", "2026-10-31"),
                                     ("2026-11-01", "2026-11-30")]
    cdc = next(r for r in company.requests if r.url.path.endswith("/cdc"))
    assert cdc.url.params["changedSince"] == NOW.isoformat()
    assert "JournalEntry" in cdc.url.params["entities"]

    store, states, _ = parts
    _, ledger = store.read_current(TENANT, "general_ledger")
    assert sorted(set(ledger.column("transaction_id").to_pylist())) == ["120", "300"]
    assert states.load(TENANT).cdc_since == later.isoformat()


@pytest.mark.parametrize("prepare, reason", [
    (lambda state, company: setattr(state, "cdc_since", (NOW - timedelta(days=31)).isoformat()), "30 days"),
    (lambda state, company: setattr(state, "last_full_at", (NOW - timedelta(days=8)).isoformat()), "weekly"),
    (lambda state, company: company.cdc_response.update({"CDCResponse": [{"QueryResponse": [
        {"Invoice": [{"Id": str(i), "TxnDate": "2026-10-01"} for i in range(1000)]}]}]}), "1,000"),
])
def test_falls_back_to_full_sync(company, client, parts, prepare, reason):
    store, states, _ = parts
    states.save(SyncState(tenant_id=TENANT, history_start="2026-09-01", cdc_since=(NOW - timedelta(hours=1)).isoformat(),
                          last_full_at=(NOW - timedelta(days=1)).isoformat()))
    state = states.load(TENANT)
    prepare(state, company)
    states.save(state)
    result = sync(client, parts)
    assert result.ok, result.error
    assert result.mode == "full" and reason in result.reason


def test_failed_sync_keeps_the_old_checkpoint(company, client, parts):
    store, states, log = parts
    states.save(SyncState(tenant_id=TENANT, history_start="2026-09-01", cdc_since="2026-11-07T11:00:00+00:00",
                          last_full_at="2026-11-06T00:00:00+00:00"))
    company.unbalanced = True
    result = sync(client, parts, mode="full")
    assert not result.ok and "does not balance" in result.error
    assert states.load(TENANT).cdc_since == "2026-11-07T11:00:00+00:00"
    assert log.entries(TENANT)[0]["ok"] is False


def test_daemon_sync_endpoints(company, http, tmp_path, monkeypatch):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    secrets = MemorySecretStore()
    services = Services(settings=Settings(port=8765, sync_on_connect=False, sync_interval_minutes=0),
                        secrets=secrets, store=SnapshotStore(tmp_path / "storage"), http=http,
                        limiter=fast_limiter())
    secrets.set("qbo:byo-app", '{"client_id": "id", "client_secret": "secret"}')
    now = datetime.now().timestamp()
    services.vault().save(TokenSet("acc", "ref", now + 3600, now + 8_640_000, REALM), "sandbox", "byo")
    services.registry.add(TENANT, "quickbooks", REALM, "Cobalt Ridge", environment="sandbox")
    api = TestClient(create_app(services), base_url="http://127.0.0.1:8765")
    api.headers[installkey.KEY_HEADER] = installkey.load_or_create(secrets, APP)

    assert api.post("/api/v1/qbo/999/sync", json={}).status_code == 404
    assert api.post(f"/api/v1/qbo/{REALM}/sync", json={"mode": "sometimes"}).status_code == 400
    started = api.post(f"/api/v1/qbo/{REALM}/sync", json={"mode": "full"})
    assert started.status_code == 202
    wait_until_idle(services.runner, TENANT)
    status = api.get("/api/v1/sync/status").json()
    company_status = status["companies"][0]
    assert (company_status["tenant_id"], company_status["provider"], company_status["account_id"]) == (
        TENANT, "quickbooks", REALM)
    assert company_status["running"] is False
    assert company_status["last_sync"]["ok"] is True, company_status["last_sync"]["error"]
    assert api.get("/api/v1/sync/log", params={"realm_id": REALM}).json()["entries"][0]["mode"] == "full"
    assert api.get("/api/v1/sync/log", params={"tenant_id": TENANT}).json()["entries"][0]["provider"] == "quickbooks"
    assert [c["tenant_id"] for c in api.get("/api/v1/connections").json()["connections"]] == [TENANT]
    again = api.post(f"/api/v1/connections/{TENANT}/sync", json={})
    assert again.status_code == 202
    wait_until_idle(services.runner, TENANT)
    assert api.post("/api/v1/connections/xero-nobody/sync", json={}).status_code == 404
    # The trial balance pull reads the April fiscal year start from the month name.
    pulled = api.post(f"/api/v1/qbo/{REALM}/pull/trial-balance", json={"as_of": "2026-10-31"})
    assert pulled.status_code == 200, pulled.text
    tb_request = [r for r in company.requests if r.url.path.endswith("/reports/TrialBalance")][-1]
    assert tb_request.url.params["start_date"] == "2026-04-01"


def test_daemon_reuses_access_tokens(company, http, tmp_path, monkeypatch):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    secrets = MemorySecretStore()
    secrets.set("qbo:byo-app", '{"client_id": "id", "client_secret": "secret"}')
    services = Services(settings=Settings(port=8765, sync_interval_minutes=0), secrets=secrets,
                        store=SnapshotStore(tmp_path / "storage"), http=http, limiter=fast_limiter())
    # Stored login only (as after a restart): the first call refreshes, later ones reuse.
    services.vault().save(TokenSet("old", "ref", 0, datetime.now().timestamp() + 8_640_000, REALM), "sandbox", "byo")
    services.vault().invalidate_access(REALM)
    for _ in range(3):
        services.qbo_client(REALM).company_info()
    refreshes = [r for r in company.requests if r.url.host == "oauth.platform.intuit.com"]
    assert len(refreshes) == 1


def test_daemon_shares_one_rate_limiter(http, tmp_path, monkeypatch):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    secrets = MemorySecretStore()
    secrets.set("qbo:byo-app", '{"client_id": "id", "client_secret": "secret"}')
    services = Services(settings=Settings(port=8765, sync_interval_minutes=0), secrets=secrets,
                        store=SnapshotStore(tmp_path / "storage"), http=http)
    now = datetime.now().timestamp()
    services.vault().save(TokenSet("acc", "ref", now + 3600, now + 8_640_000, REALM), "sandbox", "byo")
    assert services.qbo_client(REALM).limiter is services.qbo_client(REALM).limiter is services.limiter


def test_connecting_a_company_starts_its_first_sync(company, http, tmp_path, monkeypatch):
    from urllib.parse import parse_qs, urlparse

    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    secrets = MemorySecretStore()
    secrets.set("qbo:byo-app", '{"client_id": "id", "client_secret": "secret"}')
    services = Services(settings=Settings(port=8765, sync_interval_minutes=0,
                                          qbo_byo_redirect_uri="http://localhost:8765/oauth/qbo/callback"),
                        secrets=secrets, store=SnapshotStore(tmp_path / "storage"), http=http, limiter=fast_limiter())
    api = TestClient(create_app(services), base_url="http://127.0.0.1:8765")
    api.headers[installkey.KEY_HEADER] = installkey.load_or_create(secrets, APP)
    url = api.post("/api/v1/qbo/connect", json={"mode": "byo", "environment": "sandbox"}).json()["authorize_url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    page = api.get("/oauth/qbo/callback", params={"code": "c", "state": state, "realmId": REALM})
    assert page.status_code == 200 and "first sync has started" in page.text
    assert services.registry.get(TENANT) == {"provider": "quickbooks", "account_id": REALM,
                                             "company_name": "Cobalt Ridge", "environment": "sandbox"}
    wait_until_idle(services.runner, TENANT)
    entry = services.sync_log.entries(TENANT)[0]
    assert (entry["mode"], entry["reason"], entry["ok"]) == ("full", "requested", True)


class NoChangeTracking:
    """A connector for a system that cannot list changes, as Tally cannot."""

    provider = "fake"
    account_id = "1"
    tenant_id = "fake-1"

    def __init__(self):
        self.recent_calls = []

    def company_settings(self):
        from yoraito_core.connectors.base import CompanySettings

        return CompanySettings("Fake", "USD", False, False, False, 1)

    def pull_all(self, store, start, end, basis="Accrual"):
        return {"general_ledger": {}}

    def pull_recent(self, store, months, history_start, end, today, basis="Accrual"):
        self.recent_calls.append(list(months))
        return {"general_ledger": {f"{basis}.{m}": None for m in months}}

    def changed_months(self, store, since, now):
        return None


def test_system_without_change_tracking_repulls_recent_months(parts):
    from yoraito_core.connectors.base import Connector

    store, states, log = parts
    fake = NoChangeTracking()
    assert isinstance(fake, Connector)
    states.save(SyncState(tenant_id="fake-1", history_start="2025-01-01", cdc_since=NOW.isoformat(),
                          last_full_at=NOW.isoformat()))
    result = run_sync(fake, store, states, log, today=NOW.date(), now=NOW, recent_months=3)
    assert result.ok and result.mode == "incremental"
    assert fake.recent_calls == [["2026-09", "2026-10", "2026-11"]]
    assert "cannot list changes" in result.reason


def test_months_back():
    from yoraito_sync.sync_loop import months_back

    assert months_back(date(2026, 1, 15), 3) == {"2026-01", "2025-12", "2025-11"}


def test_registry_reads_the_old_realm_keyed_file(tmp_path):
    import json as _json

    from yoraito_sync.sync_loop import ConnectionRegistry

    path = tmp_path / "connections.json"
    path.write_text(_json.dumps({REALM: {"environment": "sandbox", "company_name": "Old"}}), encoding="utf-8")
    registry = ConnectionRegistry(path)
    assert registry.get(TENANT) == {"provider": "quickbooks", "account_id": REALM, "environment": "sandbox",
                                    "company_name": "Old"}
    registry.add("xero-abc", "xero", "abc", "New")
    assert set(registry.all()) == {TENANT, "xero-abc"}
