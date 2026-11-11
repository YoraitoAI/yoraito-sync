"""Choosing an existing Google Sheet with Google Picker: the page, its token route, the chosen target."""

import json
from urllib.parse import urlparse

import pytest
from starlette.testclient import TestClient

from conftest import PORT
from yoraito_core import installkey
from yoraito_sync import cli, sheets
from yoraito_sync.demo import load_demo

ORIGIN = f"http://127.0.0.1:{PORT}"
API_KEY = "AIzaSyFAKE-browser-key-0123456789"
APP_ID = "123456789012"
PICKED = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789-_abcd"


@pytest.fixture
def picker_ready(services):
    services.settings.google_api_key, services.settings.google_app_id = API_KEY, APP_ID
    services.secrets.set("google:connection", json.dumps({"refresh_token": "g-refresh"}))
    return services


def browser_for(daemon, api, next_path: str) -> tuple[TestClient, object]:
    """A browser signed in with a one-time session link that lands on ``next_path``."""
    link = urlparse(api.post("/api/v1/session-code", json={"next": next_path}).json()["url"])
    browser = TestClient(daemon.app, base_url=ORIGIN, follow_redirects=False)
    landing = browser.get(link.path + "?" + link.query)
    return browser, landing


def test_the_page_needs_a_session_and_sends_a_strict_csp(daemon, api, picker_ready, key):
    assert daemon.get("/sheets/pick", params={"tenant": "demo"}, headers={"X-Yoraito-Key": ""}).status_code == 401
    assert daemon.get("/sheets/pick.js", headers={"X-Yoraito-Key": ""}).status_code == 401
    browser, landing = browser_for(daemon, api, "/sheets/pick?tenant=demo")
    assert landing.status_code == 303 and landing.headers["location"] == "/sheets/pick?tenant=demo"
    page = browser.get(landing.headers["location"])
    assert page.status_code == 200
    csp = page.headers["content-security-policy"]
    assert csp == sheets.PICKER_CSP
    directives = dict(d.split(" ", 1) for d in csp.split("; "))
    assert directives["default-src"] == "'none'"
    assert directives["script-src"] == "'self' https://apis.google.com"
    assert directives["frame-src"] == "https://docs.google.com"
    assert directives["connect-src"] == "'self'"
    assert directives["frame-ancestors"] == "'none'"
    assert "unsafe-eval" not in csp and "*" not in csp and "'unsafe-inline'" not in directives["script-src"]
    assert page.headers["referrer-policy"] == "strict-origin"
    assert page.headers["x-frame-options"] == "DENY" and page.headers["x-content-type-options"] == "nosniff"
    # No key or token in the HTML: not the install key, the browser key, the app id or Google's token.
    text = page.text
    for secret in (key, installkey.browser_session_token(key), API_KEY, APP_ID, "g-access", "g-refresh"):
        assert secret not in text
    assert '<script src="https://apis.google.com/js/api.js"></script>' in text
    assert '<script src="/sheets/pick.js"></script>' in text and 'data-tenant="demo"' in text
    assert "<script>" not in text  # no inline script: the CSP would block it anyway
    script = browser.get("/sheets/pick.js")
    assert script.status_code == 200 and script.headers["content-type"].startswith("text/javascript")
    assert API_KEY not in script.text


def test_the_page_script_uses_the_documented_picker_calls():
    js = sheets.PICKER_JS
    for call in ("gapi.load(\"picker\"", "new google.picker.DocsView(google.picker.ViewId.SPREADSHEETS)",
                 ".setOAuthToken(config.access_token)", ".setDeveloperKey(config.developer_key)",
                 ".setAppId(config.app_id)", ".setOrigin(window.location.protocol + \"//\" + window.location.host)",
                 "google.picker.Action.PICKED", "google.picker.Document.ID", "/api/v1/google/picker-token",
                 "credentials: \"same-origin\""):
        assert call in js, call
    assert "innerHTML" not in js and "eval(" not in js  # titles from Drive go in as text


def test_the_token_route_is_behind_the_guard(daemon, api, picker_ready):
    assert daemon.post("/api/v1/google/picker-token", headers={"X-Yoraito-Key": ""}).status_code == 401
    browser, _ = browser_for(daemon, api, "/sheets/pick?tenant=demo")
    assert browser.post("/api/v1/google/picker-token", headers={"Origin": "https://evil.example"}).status_code == 403
    reply = browser.post("/api/v1/google/picker-token", headers={"Origin": ORIGIN})
    assert reply.status_code == 200
    assert reply.json() == {"access_token": "g-access", "developer_key": API_KEY, "app_id": APP_ID}
    assert reply.headers["cache-control"] == "no-store"


def test_the_page_explains_what_is_missing(daemon, api, services):
    browser, _ = browser_for(daemon, api, "/")
    page = browser.get("/sheets/pick", params={"tenant": "demo"})
    assert page.status_code == 409 and "google_api_key" in page.text
    assert api.post("/api/v1/google/picker-token").json()["detail"] == "google_picker_not_configured"
    services.settings.google_api_key, services.settings.google_app_id = API_KEY, APP_ID
    page = browser.get("/sheets/pick", params={"tenant": "demo"})
    assert page.status_code == 409 and "yoraito-sync google connect" in page.text
    assert api.post("/api/v1/google/picker-token").json()["detail"] == "google_not_connected"
    assert browser.get("/sheets/pick", params={"tenant": "../x"}).status_code == 404
    services.settings.google_client_id = ""
    assert api.post("/api/v1/google/picker-token").json()["detail"] == "google_client_not_configured"


def test_the_chosen_sheet_is_stored_and_the_push_writes_into_it(daemon, api, picker_ready, cloud):
    load_demo(picker_ready.store)
    assert daemon.post("/api/v1/tenants/demo/sheets/target", json={"spreadsheet_id": PICKED},
                       headers={"X-Yoraito-Key": ""}).status_code == 401
    assert api.get("/api/v1/tenants/demo/sheets/target").json() == {"tenant_id": "demo", "spreadsheet_id": None}
    # The page posts the picked id from the browser session.
    browser, _ = browser_for(daemon, api, "/sheets/pick?tenant=demo")
    saved = browser.post("/api/v1/tenants/demo/sheets/target", json={"spreadsheet_id": PICKED},
                         headers={"Origin": ORIGIN})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["spreadsheet_id"] == PICKED and body["title"] == "Board pack"
    assert body["url"] == f"https://docs.google.com/spreadsheets/d/{PICKED}/edit"
    assert api.get("/api/v1/tenants/demo/sheets/target").json()["spreadsheet_id"] == PICKED

    result = api.post("/api/v1/tenants/demo/sheets/push", json={}).json()
    assert result["spreadsheet_id"] == PICKED and result["rows"] == 8
    assert not any(w["method"] == "POST" and w["path"] == "/v4/spreadsheets" for w in cloud.sheets_writes)
    writes = [w for w in cloud.sheets_writes if w["path"].endswith("/values:batchUpdate")]
    assert writes and all(w["path"].startswith(f"/v4/spreadsheets/{PICKED}/") for w in writes)

    # An id in the request still wins; clearing the choice goes back to a new spreadsheet.
    other = "2ZzYyXxWwVvUuTtSsRrQqPpOoNnMm9876543210_-xyz"
    assert api.post("/api/v1/tenants/demo/sheets/push", json={"spreadsheet_id": other}).json()["spreadsheet_id"] == other
    assert api.delete("/api/v1/tenants/demo/sheets/target").json()["spreadsheet_id"] is None
    assert api.post("/api/v1/tenants/demo/sheets/push", json={}).json()["spreadsheet_id"] == "sheet123"


def test_bad_or_unreachable_sheets_are_refused(api, picker_ready):
    load_demo(picker_ready.store)
    for bad in ("../../drive/v3/files", "short", "a" * 300, "x?fields=*"):
        reply = api.post("/api/v1/tenants/demo/sheets/target", json={"spreadsheet_id": bad})
        assert (reply.status_code, reply.json()["detail"]) == (400, "bad_spreadsheet_id")
        assert api.post("/api/v1/tenants/demo/sheets/push", json={"spreadsheet_id": bad}).status_code == 400
    missing = api.post("/api/v1/tenants/demo/sheets/target", json={"spreadsheet_id": "missing-0123456789abcdef"})
    assert missing.status_code == 502 and "cannot open that spreadsheet" in missing.json()["detail"]
    assert api.get("/api/v1/tenants/demo/sheets/target").json()["spreadsheet_id"] is None
    assert api.post("/api/v1/tenants/..%2Fx/sheets/target", json={"spreadsheet_id": PICKED}).status_code in (400, 404)


def test_a_session_link_only_goes_to_this_daemon(daemon, api):
    for target in ("//evil.example/x", "https://evil.example", "/\\evil.example", "javascript:alert(1)",
                   "/sheets/pick?tenant=<x>"):
        assert api.post("/api/v1/session-code", json={"next": target}).status_code == 400, target
    _, landing = browser_for(daemon, api, "/")
    assert landing.headers["location"] == "/"
    link = urlparse(api.post("/api/v1/session-code").json()["url"])  # no body: the home page, as before
    landing = TestClient(daemon.app, base_url=ORIGIN, follow_redirects=False).get(link.path + "?" + link.query)
    assert landing.status_code == 303 and landing.headers["location"] == "/"


def test_cli_sheets_pick_opens_the_page_through_a_session_link(api, daemon, services, monkeypatch, capsys):
    opened: list[str] = []
    monkeypatch.setattr(cli, "_api", lambda settings, store: api)
    monkeypatch.setattr(cli, "_secrets", lambda args: services.secrets)
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    cli.main(["sheets", "pick", "--tenant", "qbo-123"])
    assert "Choose the spreadsheet" in capsys.readouterr().out
    link = urlparse(opened[0])
    assert (link.netloc, link.path) == (f"127.0.0.1:{PORT}", "/session")
    landing = TestClient(daemon.app, base_url=ORIGIN, follow_redirects=False).get(link.path + "?" + link.query)
    assert landing.headers["location"] == "/sheets/pick?tenant=qbo-123"
