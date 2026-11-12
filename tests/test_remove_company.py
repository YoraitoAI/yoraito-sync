"""DELETE /api/v1/connections/{tenant}: stop syncing a company, forget its login, optionally delete its data."""

import json
from types import SimpleNamespace

import httpx

from conftest import REALM
from yoraito_core.connectors.quickbooks.auth import TokenSet
from yoraito_sync import consolidation_api
from yoraito_sync.demo import load_demo
from yoraito_sync.sync_loop import SyncState


def test_the_sample_company_keeps_its_data_unless_asked(api, services):
    load_demo(services.store)
    kept = api.delete("/api/v1/connections/demo")
    assert kept.status_code == 200
    assert kept.json() == {"tenant_id": "demo", "disconnected": False, "login": "none", "data_deleted": False}
    assert "demo" in services.store.tenants()

    services.sheet_targets.put("demo", {"spreadsheet_id": "sheet123"})
    gone = api.delete("/api/v1/connections/demo", params={"delete_data": "true"})
    assert gone.json()["data_deleted"] is True
    assert services.store.tenants() == []
    assert services.sheet_targets.get("demo") == {}
    assert api.delete("/api/v1/connections/demo").status_code == 404


def test_what_cannot_be_removed(api, services, monkeypatch):
    assert api.delete("/api/v1/connections/xero-nothing").status_code == 404
    assert api.delete("/api/v1/connections/group-board").json()["detail"] == "groups_are_removed_in_consolidation"
    load_demo(services.store)
    monkeypatch.setattr(services.runner, "is_running", lambda tenant: True)
    assert api.delete("/api/v1/connections/demo").json()["detail"] == "sync_running"


def connect_quickbooks(services):
    vault = services.vault()
    vault.save(TokenSet("access", "refresh-1", 0, 9e9, REALM), "sandbox", "hosted", "Cobalt Ridge")
    services.registry.add(f"qbo-{REALM}", "quickbooks", REALM, "Cobalt Ridge")
    services.states.save(SyncState(tenant_id=f"qbo-{REALM}", history_start="2025-01-01"))


def test_quickbooks_login_is_revoked_and_forgotten(api, services, cloud):
    revoked = []

    def transport(request):
        if request.url.host == "auth.example" and request.url.path == "/qbo/revoke":
            revoked.append(json.loads(request.content)["token"])
            return httpx.Response(200, json={})
        return cloud(request)

    services.http = httpx.Client(transport=httpx.MockTransport(transport))
    connect_quickbooks(services)
    reply = api.delete(f"/api/v1/connections/qbo-{REALM}").json()
    assert reply == {"tenant_id": f"qbo-{REALM}", "disconnected": True, "login": "revoked", "data_deleted": False}
    assert revoked == ["refresh-1"]
    assert services.registry.get(f"qbo-{REALM}") is None
    assert services.states.load(f"qbo-{REALM}") is None
    assert services.vault().connection(REALM) is None


def test_quickbooks_login_goes_even_when_revoking_fails(api, services):
    connect_quickbooks(services)  # the fake exchange answers /qbo/revoke with 404
    assert api.delete(f"/api/v1/connections/qbo-{REALM}").json()["login"] == "forgotten"
    assert services.vault().connection(REALM) is None


def test_a_shared_login_stays_until_its_last_company_goes(api, services):
    # Two Xero organisations from one login. Xero isn't set up in these settings, so revoking can't
    # reach Xero and the keychain entry is deleted directly.
    services.secrets.set("xero:login-1:login", json.dumps({"refresh_token": "r"}))
    services.registry.add("xero-org-a", "xero", "org-a", "A Ltd", auth_id="login-1")
    services.registry.add("xero-org-b", "xero", "org-b", "B Ltd", auth_id="login-1")

    assert api.delete("/api/v1/connections/xero-org-a").json()["login"] == "shared"
    assert services.secrets.get("xero:login-1:login") is not None
    assert api.delete("/api/v1/connections/xero-org-b").json()["login"] == "forgotten"
    assert services.secrets.get("xero:login-1:login") is None
    assert services.registry.all() == {}


def test_a_group_member_keeps_its_data(api, services, monkeypatch):
    load_demo(services.store)
    group = SimpleNamespace(group_id="group-board", name="Board pack", member_ids=["demo"])
    monkeypatch.setattr(consolidation_api.cons, "list_groups", lambda store: [group])
    refused = api.delete("/api/v1/connections/demo", params={"delete_data": "true"})
    assert refused.status_code == 409 and "Board pack" in refused.json()["detail"]
    assert "demo" in services.store.tenants()
