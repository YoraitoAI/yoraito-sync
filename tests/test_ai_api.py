import json

import pytest

from yoraito_core.paths import app_dir
from yoraito_sync import APP
from yoraito_sync.demo import load_demo


def test_query_returns_exact_amounts_and_sources(api, services):
    load_demo(services.store)
    body = api.post("/api/v1/tenants/demo/query", json={
        "sql": "SELECT account_id, debit FROM trial_balance WHERE account_id IN (?, ?) ORDER BY 1",
        "params": ["35", "7"]}).json()
    assert body["columns"] == ["account_id", "debit"]
    assert body["rows"] == [["35", "48150.2500"], ["7", "24000.0000"]]
    assert body["truncated"] is False
    assert body["datasets"]["trial_balance"]["snapshots"] == 1
    assert body["datasets"]["trial_balance"]["latest_snapshot_id"]


def test_query_limit(api, services):
    load_demo(services.store)
    body = api.post("/api/v1/tenants/demo/query", json={"sql": "SELECT * FROM general_ledger", "limit": 3}).json()
    assert len(body["rows"]) == 3 and body["truncated"] is True


@pytest.mark.parametrize("sql, reason", [
    ("COPY (SELECT 1) TO 'x.csv'", "single read-only SELECT"),
    ("DELETE FROM trial_balance", "single read-only SELECT"),
    ("SELECT * FROM read_csv('C:/Windows/win.ini')", "query_refused"),
    ("SELECT nope FROM trial_balance", "query_refused"),
])
def test_query_refuses_unsafe_or_broken_sql(api, services, sql, reason):
    load_demo(services.store)
    response = api.post("/api/v1/tenants/demo/query", json={"sql": sql})
    assert response.status_code == 400 and reason in response.json()["detail"]


def test_query_unknown_tenant_and_key(api, daemon, services):
    assert api.post("/api/v1/tenants/nobody/query", json={"sql": "SELECT 1"}).status_code == 404
    assert api.post("/api/v1/tenants/../x/query", json={"sql": "SELECT 1"}).status_code in (404, 405)
    assert daemon.post("/api/v1/tenants/demo/query", json={"sql": "SELECT 1"},
                       headers={"X-Yoraito-Key": "wrong"}).status_code == 401


def test_lineage_of_an_income_account(api, services):
    load_demo(services.store)
    body = api.get("/api/v1/tenants/demo/lineage/trial-balance/1").json()
    assert body["account"]["account_name"] == "Services"
    tb = body["trial_balance"]
    assert (tb["as_of"], tb["credit"], tb["net"]) == ("2026-10-31", "61230.1500", "-61230.1500")
    assert tb["source_ref"].startswith("qbo:reports/TrialBalance")
    ledger = body["ledger"]
    assert ledger["period"] == {"from": "2026-01-01", "to": "2026-10-31"}
    assert ledger["difference_from_trial_balance"] == "0.0000"  # the ledger explains the whole balance
    assert [m["month"] for m in ledger["months"]][:2] == ["2026-01", "2026-02"]
    assert len(ledger["largest_lines"]) <= 20 and ledger["largest_lines"][0]["source_ref"]


def test_lineage_of_a_balance_sheet_account(api, services):
    load_demo(services.store)
    body = api.get("/api/v1/tenants/demo/lineage/trial-balance/35").json()
    assert body["ledger"]["period"]["from"] is None
    assert "difference_from_trial_balance" not in body["ledger"]
    assert "balance-sheet account" in body["note"]


def test_lineage_errors(api, services):
    assert api.get("/api/v1/tenants/demo/lineage/trial-balance/35").status_code == 404
    load_demo(services.store)
    assert api.get("/api/v1/tenants/demo/lineage/trial-balance/999").json()["detail"] == "unknown_account"


def test_schedule_read_and_change(api, services):
    assert api.get("/api/v1/sync/schedule").json() == {"interval_minutes": 0, "on": False}
    assert api.put("/api/v1/sync/schedule", json={"interval_minutes": 120}).json() == {"interval_minutes": 120, "on": True}
    assert services.runner.interval_minutes == 120
    saved = json.loads((app_dir(APP) / "settings.json").read_text(encoding="utf-8"))
    assert saved["sync_interval_minutes"] == 120
    assert api.put("/api/v1/sync/schedule", json={"interval_minutes": -5}).status_code == 422
    assert api.put("/api/v1/sync/schedule", json={"interval_minutes": 0}).json()["on"] is False
    services.runner.stop()


def test_schedule_off_does_not_spin(services, monkeypatch):
    """Interval 0 at runtime used to make the loop wait(0) and start syncs back to back."""
    waits = []
    runs = []

    class Event:
        def wait(self, seconds):
            waits.append(seconds)
            # Turned off while the loop runs. Doing it here, not after start_schedule(), fixes the order:
            # set from the test thread, a fast runner could loop several times at 5 minutes first.
            runner.interval_minutes = 0
            return len(waits) > 3

        def set(self):
            pass

    runner = services.runner
    runner._stop = Event()
    runner.interval_minutes = 5
    services.registry.add("qbo-1", "quickbooks", "1", "Co")
    monkeypatch.setattr(runner, "run_now", lambda tenant, mode="auto": runs.append(tenant))
    runner.start_schedule()
    runner._thread.join(timeout=5)
    assert all(w >= 60 for w in waits)
    assert runs.count("qbo-1") <= 1
