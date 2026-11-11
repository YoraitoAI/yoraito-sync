import json
from importlib import resources
from urllib.parse import parse_qs

import httpx
import pytest
from starlette.testclient import TestClient

from yoraito_core import installkey
from yoraito_core.secretstore import MemorySecretStore
from yoraito_core.storage import SnapshotStore
from yoraito_sync import APP
from yoraito_sync.daemon import Services, create_app
from yoraito_sync.settings import Settings

PORT = 8765
REALM = "9341453045571234"


def call_tools(services, tmp_path, *calls):
    """Call MCP tools in-process: an MCP client, yoraito-sync's server, the daemon app on ``services``."""
    import asyncio

    from mcp import Client
    from yoraito_core.mcp import DaemonClient, ToolAudit
    from yoraito_sync.mcp_server import build_server

    key = installkey.load_or_create(services.secrets, APP)
    app = TestClient(create_app(services), base_url=f"http://127.0.0.1:{PORT}")
    server = build_server(DaemonClient(f"http://127.0.0.1:{PORT}", key, http=app),
                          ToolAudit(tmp_path / "mcp_tool_calls.jsonl"), tmp_path / "exports", key, PORT)

    async def main():
        async with Client(server) as client:
            return [await client.call_tool(name, args) for name, args in calls]

    return asyncio.run(main())


def demo_json(name):
    return json.loads(resources.files("yoraito_sync.demo_data").joinpath(name).read_text(encoding="utf-8"))


class FakeCloud:
    """Intuit, the hosted exchange and Google, behind one mock transport."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.sheets_writes: list[dict] = []
        self.sheet_meta = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host, path = request.url.host, request.url.path
        tokens = {"token_type": "bearer", "access_token": "qbo-access", "refresh_token": "qbo-refresh",
                  "expires_in": 3600, "x_refresh_token_expires_in": 8640000}
        if host == "oauth.platform.intuit.com":
            return httpx.Response(200, json=tokens)
        if host == "auth.example" and path == "/qbo/refresh":
            return httpx.Response(200, json=tokens)
        if host == "sandbox-quickbooks.api.intuit.com":
            if path.endswith("/companyinfo/" + REALM):
                # QuickBooks sends the month as a name.
                return httpx.Response(200, json={"CompanyInfo": {"CompanyName": "Cobalt <Ridge>", "FiscalYearStartMonth": "January"}})
            if path.endswith("/preferences"):
                return httpx.Response(200, json={"Preferences": {"CurrencyPrefs": {"HomeCurrency": {"value": "USD"}}}})
            if path.endswith("/reports/TrialBalance"):
                return httpx.Response(200, json=demo_json("qbo_trial_balance.json"))
            if path.endswith("/query"):
                return httpx.Response(200, json=demo_json("qbo_accounts.json"))
        if host == "oauth2.googleapis.com":
            form = parse_qs(request.content.decode())
            body = {"access_token": "g-access", "expires_in": 3599, "scope": "https://www.googleapis.com/auth/drive.file"}
            if form["grant_type"] == ["authorization_code"]:
                body["refresh_token"] = "g-refresh"
            return httpx.Response(200, json=body)
        if host == "sheets.googleapis.com":
            body = json.loads(request.content) if request.content else None
            if request.method == "POST" and path == "/v4/spreadsheets":
                self.sheet_meta = {"spreadsheetId": "sheet123", "spreadsheetUrl": "https://docs.google.com/spreadsheets/d/sheet123/edit",
                                   "sheets": [{"properties": {"sheetId": 0, "title": body["sheets"][0]["properties"]["title"]}}]}
                return httpx.Response(200, json=self.sheet_meta)
            if request.method == "GET":
                # An existing spreadsheet, e.g. one picked with Google Picker; "missing..." ones are not shared with the app.
                sheet_id = path.split("/")[3]
                if sheet_id.startswith("missing"):
                    return httpx.Response(404, json={"error": {"message": "Requested entity was not found."}})
                self.sheets_writes.append({"method": "GET", "path": path, "body": None})
                return httpx.Response(200, json={
                    "spreadsheetId": sheet_id, "spreadsheetUrl": f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit",
                    "properties": {"title": "Board pack"}, "sheets": [{"properties": {"sheetId": 7, "title": "Trial Balance"}}]})
            self.sheets_writes.append({"method": request.method, "path": path, "body": body})
            if path.endswith(":batchUpdate") and "/values" not in path:
                return httpx.Response(200, json={"replies": []})
            return httpx.Response(200, json={})
        return httpx.Response(404, json={"error": f"unexpected {host}{path}"})


@pytest.fixture
def cloud():
    return FakeCloud()


@pytest.fixture
def services(tmp_path, cloud, monkeypatch):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    settings = Settings(port=PORT, qbo_hosted_exchange_url="https://auth.example", qbo_hosted_client_id="yoraito-app",
                        qbo_byo_redirect_uri="https://relay.example/qbo.html",
                        google_client_id="g-client", google_client_secret="g-secret",
                        sync_on_connect=False, sync_interval_minutes=0)
    return Services(settings=settings, secrets=MemorySecretStore(), store=SnapshotStore(tmp_path / "storage"),
                    http=httpx.Client(transport=httpx.MockTransport(cloud)))


@pytest.fixture
def key(services):
    return installkey.load_or_create(services.secrets, APP)


@pytest.fixture
def daemon(services):
    return TestClient(create_app(services), base_url=f"http://127.0.0.1:{PORT}", follow_redirects=False)


@pytest.fixture
def api(daemon, key):
    daemon.headers[installkey.KEY_HEADER] = key
    return daemon
