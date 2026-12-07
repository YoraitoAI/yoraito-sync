"""NetSuite in yoraito-sync: connect through the https relay page, register each subsidiary,
build the connector, sync, against a fake NetSuite (OAuth 2.0 token endpoint and SuiteQL over
REST) in the shapes yoraito-core's NetSuite tests use."""

import base64
import json
import re
import shutil
import subprocess
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from starlette.testclient import TestClient

from conftest import PORT, call_tools
from yoraito_core import installkey
from yoraito_core.connectors.netsuite.connector import NetSuiteConnector
from yoraito_core.oauth.state import parse_state
from yoraito_core.secretstore import MemorySecretStore
from yoraito_core.storage import SnapshotStore
from yoraito_sync import APP, templates
from yoraito_sync.analysis_tables import analysis_table
from yoraito_sync.daemon import NETSUITE_APP_ENTRY, Services, create_app
from yoraito_sync.gui.api import MESSAGES
from yoraito_sync.settings import Settings

ACCOUNT = "1234567_SB1"
API_HOST = "1234567-sb1.suitetalk.api.netsuite.com"
RELAY = "https://relay.example.com/netsuite.html"
RELAY_PAGE = Path(__file__).resolve().parents[1] / "relay" / "netsuite.html"


def jwt(claims):
    return "eyJhbGciOiJQUzI1NiJ9." + base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode() + ".s"


ACCOUNTS = [  # as "SELECT * FROM account" returns them
    {"id": "1", "acctnumber": "1000", "accountsearchdisplaynamecopy": "Checking", "accttype": "Bank"},
    {"id": "2", "acctnumber": "1100", "accountsearchdisplaynamecopy": "Accounts Receivable", "accttype": "AcctRec"},
    {"id": "4", "acctnumber": "3000", "accountsearchdisplaynamecopy": "Common Stock", "accttype": "Equity"},
    {"id": "5", "acctnumber": "4000", "accountsearchdisplaynamecopy": "Sales", "accttype": "Income"},
    {"id": "7", "acctnumber": "6000", "accountsearchdisplaynamecopy": "Rent", "accttype": "Expense"},
]
for _a in ACCOUNTS:
    _a.update(isinactive="F", fullname=_a["accountsearchdisplaynamecopy"])
SUBSIDIARIES = [
    {"id": "1", "name": "Parent Co", "currency": "1", "iselimination": "F", "isinactive": "F", "fiscalcalendar": "1"},
    {"id": "2", "name": "UK <Ltd>", "currency": "2", "parent": "1", "iselimination": "F", "isinactive": "F",
     "fiscalcalendar": "1"},
    {"id": "3", "name": "Parent Co (Elim)", "currency": "1", "parent": "1", "iselimination": "T", "isinactive": "F"},
]
CURRENCIES = [
    {"id": "1", "symbol": "USD", "name": "US Dollar", "isbasecurrency": "T", "isinactive": "F"},
    {"id": "2", "symbol": "GBP", "name": "British Pound", "isbasecurrency": "T", "isinactive": "F"},
]
NAMES = {"201": "Acme"}


def periods():
    out = []
    for start in (2025, 2026):
        out.append({"id": str(start), "periodname": f"FY {start}", "startdate": f"{start}-04-01",
                    "enddate": f"{start + 1}-03-31", "isyear": "T", "isquarter": "F", "isadjust": "F",
                    "fiscalcalendar": "1"})
    for year, month in [(2025, m) for m in range(4, 13)] + [(y, m) for y in (2026, 2027) for m in range(1, 13)]:
        end = date.fromordinal(date(year + month // 12, month % 12 + 1, 1).toordinal() - 1)
        out.append({"id": f"{year}{month:02d}", "periodname": f"{date(year, month, 1):%b %Y}",
                    "startdate": f"{year}-{month:02d}-01", "enddate": end.isoformat(), "isyear": "F",
                    "isquarter": "F", "isadjust": "F", "parent": str(year if month >= 4 else year - 1)})
    return [{k.upper(): v for k, v in p.items()} for p in out]  # SuiteQL's result casing can change


def line(lid, account, debit=0, credit=0, sub="1", mainline=False):
    return {"lid": lid, "account": account, "debit": debit, "credit": credit, "sub": sub, "mainline": mainline}


def tran(tid, kind, number, day, lines, **extra):
    return {"id": tid, "type": kind, "tranid": number, "trandate": day, "period": day[:7].replace("-", ""),
            "lines": lines, "posting": "T", "currency": "1", "exchangerate": 1.0, **extra}


TRANSACTIONS = [
    tran(101, "Journal", "JE-1", "2026-06-10", [line(0, "1", 3000), line(1, "4", credit=3000)]),
    tran(102, "CustInvc", "INV-1", "2026-07-15", [line(0, "2", 1000, mainline=True), line(1, "5", credit=1000)],
         entity="201", duedate="2026-08-14", unpaid=1000),
    tran(103, "Check", "CHK-1", "2026-10-20", [line(0, "1", credit=500, mainline=True), line(1, "7", 500)]),
    tran(201, "Journal", "JE-UK", "2026-10-15", [line(0, "1", 800, sub="2"), line(1, "5", credit=800, sub="2")],
         currency="2"),
]
TYPE_NAMES = {"Journal": ("Journal", "journalentry"), "CustInvc": ("Invoice", "invoice"), "Check": ("Check", "check")}
BUDGETS = [  # "FROM budgets b, budgetsmachine bm, accountingperiod p"
    {"header_id": "501", "year_id": "2026", "year_name": "FY 2026", "category_id": "1",
     "category_name": "Budget", "account_id": "5", "account_name": "Sales", "subsidiary_id": "1",
     "class_id": None, "department_id": None, "location_id": None, "customer_id": None, "book_id": "1",
     "period_id": "202606", "period_start": "2026-06-01", "amount": 1200.0},
    {"header_id": "502", "year_id": "2026", "year_name": "FY 2026", "category_id": "1",
     "category_name": "Budget", "account_id": "7", "account_name": "Rent", "subsidiary_id": "1",
     "class_id": None, "department_id": None, "location_id": None, "customer_id": None, "book_id": "1",
     "period_id": "202606", "period_start": "2026-06-01", "amount": 300.0},
]


class FakeNetSuite:
    def __init__(self, oneworld=True):
        self.oneworld = oneworld
        self.transactions = [t for t in TRANSACTIONS if oneworld or all(ln["sub"] == "1" for ln in t["lines"])]
        self.token_posts = []  # (path, form, headers)
        self.queries = []
        self.issued = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == API_HOST, request.url.host
        if "/auth/oauth2/" in request.url.path:
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            self.token_posts.append((request.url.path, form, dict(request.headers)))
            if request.url.path.endswith("/revoke"):
                return httpx.Response(200)
            self.issued += 1
            return httpx.Response(200, json={
                "access_token": jwt({"sub": "3;7", "exp": int(time.time()) + 3600, "n": self.issued}),
                "refresh_token": jwt({"exp": int(time.time()) + 48 * 3600, "n": self.issued}),
                "expires_in": 3600, "token_type": "bearer"})
        assert request.url.path == "/services/rest/query/v1/suiteql"
        assert request.headers["Prefer"] == "transient" and request.headers["Authorization"].startswith("Bearer ")
        limit, offset = int(request.url.params["limit"]), int(request.url.params["offset"])
        sql = json.loads(request.content)["q"]
        self.queries.append(sql)
        try:
            rows = self.answer(sql)
        except LookupError as exc:
            return httpx.Response(400, json={"title": "Bad Request", "status": 400, "o:errorDetails": [
                {"detail": str(exc), "o:errorCode": "INVALID_PARAMETER"}]})
        page = rows[offset:offset + limit]
        return httpx.Response(200, json={
            "links": [], "count": len(page), "hasMore": offset + limit < len(rows), "offset": offset,
            "totalResults": len(rows), "items": [{"links": [], **{k: v for k, v in r.items() if v is not None}}
                                                 for r in page]})

    def answer(self, sql):
        if "FROM subsidiary" in sql:
            if not self.oneworld:
                raise LookupError("Invalid search query. Search type 'subsidiary' is not available.")
            return SUBSIDIARIES
        if "FROM currency" in sql:
            return CURRENCIES if self.oneworld else CURRENCIES[:1]
        if "FROM account ORDER BY id" in sql:
            return ACCOUNTS
        if "FROM budgets b, budgetsmachine bm, accountingperiod p" in sql:
            sub = re.search(r"b\.subsidiary = (\d+)", sql)
            return [r for r in BUDGETS if not sub or r["subsidiary_id"] in (None, sub.group(1))]
        if "FROM accountingperiod" in sql:
            return periods()
        if "FROM accountingbook" in sql:
            return [{"id": "1", "isprimary": "T"}]
        if "FROM classification" in sql or "FROM location" in sql:
            return []
        if "FROM customer" in sql:
            return [{"id": "201", "entityid": "CUST-1", "companyname": "Acme", "isinactive": "F"}]
        if "FROM vendor" in sql or "FROM item" in sql:
            return []
        if "amountunpaid <> 0" in sql:
            return self.aging(sql)
        if "AS ym" in sql:
            return self.totals(sql)
        if "AS line_id" in sql:
            return self.ledger(sql)
        raise LookupError(f"unexpected query: {sql[:80]}")

    def lines(self, sql):
        sub = re.search(r"tl\.subsidiary = (\d+)", sql)
        for t in self.transactions:
            for ln in t["lines"]:
                if not sub or ln["sub"] == sub.group(1):
                    yield t, ln

    def totals(self, sql):
        dates = re.findall(r"TO_DATE\('(\d{4}-\d{2}-\d{2})'", sql)
        start, end = (dates[0], dates[1]) if len(dates) == 2 else ("0000", dates[0])
        groups = {}
        for t, ln in self.lines(sql):
            if start <= t["trandate"] <= end:
                n, gross = groups.get(t["trandate"][:7], (0, 0))
                groups[t["trandate"][:7]] = (n + 1, gross + abs(ln["debit"] - ln["credit"]))
        return [{"ym": m, "lines": str(n), "gross": float(g)} for m, (n, g) in sorted(groups.items())]

    def ledger(self, sql):
        first, last = re.findall(r"TO_DATE\('(\d{4}-\d{2}-\d{2})'", sql)
        rows = []
        for t, ln in self.lines(sql):
            if first <= t["trandate"] <= last:
                rows.append({
                    "tran_id": str(t["id"]), "tranid": t["tranid"], "tran_type": t["type"],
                    "tran_type_name": TYPE_NAMES[t["type"]][0], "record_type": TYPE_NAMES[t["type"]][1],
                    "trandate": t["trandate"], "period": t["period"], "currency": t["currency"],
                    "exchangerate": t["exchangerate"], "tran_entity": t.get("entity"),
                    "tran_entity_name": NAMES.get(t.get("entity")), "line_id": str(ln["lid"]),
                    "account": ln["account"], "debit": float(ln["debit"]) if ln["debit"] else None,
                    "credit": float(ln["credit"]) if ln["credit"] else None})
        return rows

    def aging(self, sql):
        kind = re.search(r"t\.type = '(\w+)'", sql).group(1)
        sub = re.search(r"tl\.subsidiary = (\d+)", sql)
        rows = []
        for t in self.transactions:
            main = [ln for ln in t["lines"] if ln["mainline"]]
            if t["type"] == kind and t.get("unpaid") and main and (not sub or main[0]["sub"] == sub.group(1)):
                rows.append({"tran_id": str(t["id"]), "tranid": t["tranid"], "trandate": t["trandate"],
                             "duedate": t["duedate"], "entity": t["entity"], "entity_name": NAMES[t["entity"]],
                             "amount": float(main[0]["debit"] - main[0]["credit"]), "amountunpaid": float(t["unpaid"])})
        return rows


def make_services(tmp_path, fake, **settings):
    return Services(settings=Settings(port=PORT, sync_on_connect=False, sync_interval_minutes=0, **settings),
                    secrets=MemorySecretStore(), store=SnapshotStore(tmp_path / "storage"),
                    http=httpx.Client(transport=httpx.MockTransport(fake)))


@pytest.fixture
def fake():
    return FakeNetSuite()


@pytest.fixture
def services(tmp_path, monkeypatch, fake):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    services = make_services(tmp_path, fake, netsuite_redirect_uri=RELAY)
    services.secrets.set(NETSUITE_APP_ENTRY, json.dumps({"client_id": "ns-client", "client_secret": ""}))
    return services


def api_for(services):
    client = TestClient(create_app(services), base_url=f"http://127.0.0.1:{PORT}")
    client.headers[installkey.KEY_HEADER] = installkey.load_or_create(services.secrets, APP)
    return client


@pytest.fixture
def api(services):
    return api_for(services)


def start(api, account="1234567_sb1"):
    response = api.post("/api/v1/netsuite/connect", json={"account_id": account})
    assert response.status_code == 200, response.text
    return response.json()["authorize_url"]


def come_back(api, url, **params):
    """What the relay page does: send NetSuite's reply to the daemon on 127.0.0.1."""
    state = parse_qs(urlsplit(url).query)["state"][0]
    return api.get("/oauth/netsuite/callback", params={"code": "code-1", "state": state, "company": ACCOUNT,
                                                       "role": "3", "entity": "7", **params})


def test_connect_logs_in_at_the_accounts_domain_through_the_relay(api):
    url = start(api)
    parts = urlsplit(url)
    query = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert (parts.scheme, parts.netloc, parts.path) == ("https", "1234567-sb1.app.netsuite.com",
                                                       "/app/login/oauth2/authorize.nl")
    assert query["redirect_uri"] == RELAY and query["client_id"] == "ns-client"
    assert query["scope"] == "rest_webservices" and query["code_challenge_method"] == "S256"
    assert parse_state(query["state"]).port == PORT and 22 <= len(query["state"]) <= 1024


def test_callback_registers_each_subsidiary_but_not_eliminations(api, services, fake):
    page = come_back(api, start(api))
    assert page.status_code == 200, page.text
    assert "Parent Co" in page.text and "UK &lt;Ltd&gt;" in page.text and "Elim" not in page.text
    registry = services.registry.all()
    assert registry == {
        f"netsuite-{ACCOUNT}-1": {"provider": "netsuite", "account_id": ACCOUNT, "company_name": "Parent Co",
                                  "auth_id": ACCOUNT, "subsidiary_id": "1"},
        f"netsuite-{ACCOUNT}-2": {"provider": "netsuite", "account_id": ACCOUNT, "company_name": "UK <Ltd>",
                                  "auth_id": ACCOUNT, "subsidiary_id": "2"},
    }
    # A public client: the PKCE verifier and the relay's address, the client id in the body, no secret.
    path, form, headers = fake.token_posts[0]
    assert path.endswith("/oauth2/v1/token") and form["grant_type"] == "authorization_code"
    assert form["redirect_uri"] == RELAY and form["client_id"] == "ns-client" and len(form["code_verifier"]) >= 43
    assert "authorization" not in headers
    assert services.netsuite().login(ACCOUNT).role == "3"


def test_a_confidential_record_uses_its_secret(api, services, fake):
    services.secrets.set(NETSUITE_APP_ENTRY, json.dumps({"client_id": "ns-client", "client_secret": "ns-secret"}))
    assert come_back(api, start(api)).status_code == 200
    _, form, headers = fake.token_posts[0]
    assert headers["authorization"] == "Basic " + base64.b64encode(b"ns-client:ns-secret").decode()
    assert "client_id" not in form
    assert "ns-secret" not in json.dumps(services.registry.all())


def test_without_oneworld_the_account_is_one_company(tmp_path, monkeypatch):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    services = make_services(tmp_path, FakeNetSuite(oneworld=False), netsuite_redirect_uri=RELAY)
    services.secrets.set(NETSUITE_APP_ENTRY, json.dumps({"client_id": "ns-client"}))
    api = api_for(services)
    assert come_back(api, start(api)).status_code == 200
    assert services.registry.all() == {f"netsuite-{ACCOUNT}": {
        "provider": "netsuite", "account_id": ACCOUNT, "company_name": f"NetSuite {ACCOUNT}", "auth_id": ACCOUNT}}


def test_a_login_to_another_account_is_refused(api, services, fake):
    page = come_back(api, start(api), company="7654321")
    assert page.status_code == 502 and "7654321" in page.text
    assert fake.token_posts == [] and services.registry.all() == {}


def test_a_used_or_forged_state_is_refused(api, services, fake):
    url = start(api)
    assert come_back(api, url).status_code == 200
    again = come_back(api, url)
    assert again.status_code == 400 and "expired" in again.text
    assert len(fake.token_posts) == 1
    cancelled = come_back(api, start(api), error="access_denied", code="")
    assert cancelled.status_code == 400 and "cancelled" in cancelled.text


def test_the_connector_and_a_full_sync_of_each_subsidiary(api, services, fake):
    come_back(api, start(api))
    uk = services.connector(f"netsuite-{ACCOUNT}-2")
    assert isinstance(uk, NetSuiteConnector) and (uk.account_id, uk.subsidiary_id) == (ACCOUNT, "2")
    assert uk.client.auth is services.netsuite() and uk.client.limiter is services.netsuite_limiter
    for tenant, checking, currency in ((f"netsuite-{ACCOUNT}-1", Decimal(2500), "USD"),
                                       (f"netsuite-{ACCOUNT}-2", Decimal(800), "GBP")):
        assert services.runner.run_now(tenant, "full", wait=True)
        entry = services.sync_log.entries(tenant, limit=1)[0]
        assert entry["ok"] and not entry["error"], entry
        tb = services.store.sql(tenant, "SELECT account_name, debit, credit, currency FROM trial_balance").to_pylist()
        assert sum(r["debit"] for r in tb) == sum(r["credit"] for r in tb) > 0
        assert {r["account_name"]: r["debit"] for r in tb}["Checking"] == checking
        assert {r["currency"] for r in tb} == {currency}
    # Every ledger query of the UK tenant was filtered to its subsidiary.
    assert all("tl.subsidiary" in q for q in fake.queries if "AS line_id" in q)
    # Budgets are read from Budgets/BudgetsMachine, and the budget templates see them.
    assert services.store.sql(f"netsuite-{ACCOUNT}-1", "SELECT sum(amount) AS total FROM budget").to_pylist() == \
        [{"total": Decimal("1500")}]
    print("DEBUG NS DOCS", services.store.current(f"netsuite-{ACCOUNT}-1", "documents"))
    found = templates.availability(services.store, f"netsuite-{ACCOUNT}-1", date.today(), 4)
    print("DEBUG NS TL", found["transaction-list"])
    assert found["budget-vs-actual"] == (True, None)
    assert found["budget-vs-actual-monthly"] == (True, None)
    assert found["cash-flow"] == (False, "NetSuite does not provide a statement of cash flows")
    assert found["transaction-list"] == (False, "no transactions have been synced yet")
    assert sum(ok for ok, _ in found.values()) == 21
    # NetSuite's account types give the balance-sheet analyses: checking 2,500 + receivables 1,000.
    capital = analysis_table(services.store, f"netsuite-{ACCOUNT}-1", "working-capital", date(2026, 10, 31), 4)
    assert {r["Key"]: r["Value"] for r in capital["rows"]}["working_capital"] == 3500.0


def test_not_set_up_errors(api, services):
    services.settings.netsuite_redirect_uri = "http://127.0.0.1:8765/oauth/netsuite/callback"
    assert api.post("/api/v1/netsuite/connect", json={"account_id": ACCOUNT}).json()["detail"] == \
        "bad_netsuite_redirect_uri"
    services.settings.netsuite_redirect_uri = RELAY
    bad = api.post("/api/v1/netsuite/connect", json={"account_id": "evil.example.com/x"})
    assert bad.status_code == 400 and bad.json()["detail"] == "bad_netsuite_account"
    services.settings.netsuite_redirect_uri = ""
    missing = api.post("/api/v1/netsuite/connect", json={"account_id": ACCOUNT})
    assert missing.status_code == 409 and missing.json()["detail"] == "netsuite_redirect_not_configured"
    services.secrets.delete(NETSUITE_APP_ENTRY)
    response = api.post("/api/v1/netsuite/connect", json={"account_id": ACCOUNT})
    assert response.status_code == 409 and response.json()["detail"] == "netsuite_app_not_configured"
    for code in ("netsuite_app_not_configured", "netsuite_redirect_not_configured", "bad_netsuite_redirect_uri",
                 "bad_netsuite_account"):
        assert code in MESSAGES


def test_mcp_connects_netsuite_with_an_account_id(services, tmp_path):
    services.secrets.delete(NETSUITE_APP_ENTRY)
    not_set_up, no_account = call_tools(services, tmp_path,
                                        ("sync_connect", {"provider": "netsuite", "account_id": ACCOUNT}),
                                        ("sync_connect", {"provider": "netsuite"}))
    assert not_set_up.is_error and "netsuite_app_not_configured" in not_set_up.content[0].text
    assert "yoraito-sync netsuite set-app" in not_set_up.content[0].text
    assert no_account.is_error and "account_id" in no_account.content[0].text
    services.secrets.set(NETSUITE_APP_ENTRY, json.dumps({"client_id": "ns-client"}))
    (link,) = call_tools(services, tmp_path, ("sync_connect", {"provider": "netsuite", "account_id": ACCOUNT}))
    assert not link.is_error
    assert link.structured_content["authorize_url"].startswith("https://1234567-sb1.app.netsuite.com/app/login/")


def test_netsuite_syncs_every_two_hours_by_default(services):
    assert Settings().netsuite_sync_interval_minutes == 120
    assert services.runner.provider_intervals["netsuite"] == 120


# -- the relay page ----------------------------------------------------------------------------


def run_relay(query: str) -> dict:
    """Run the relay page's script in Node with a stand-in browser: where it sends the browser."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not installed")
    script = re.search(r"<script>(.*?)</script>", RELAY_PAGE.read_text(encoding="utf-8"), re.S).group(1)
    harness = ("var sent = null, shown = '';\n"
               f"var window = {{location: {{search: {json.dumps(query)}, "
               "replace: function (url) { sent = url; }}};\n"
               "var document = {getElementById: function () { return {set textContent(v) { shown = v; }}; }};\n"
               + script + "\nconsole.log(JSON.stringify({sent: sent, shown: shown}));\n")
    done = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_relay_page_forwards_netsuites_reply_to_the_daemons_port(api, services):
    url = start(api)
    state = parse_qs(urlsplit(url).query)["state"][0]
    reply = (f"?code=code-1&state={state}&role=3&entity=7&company={ACCOUNT}&extra=%3Cscript%3E")
    sent = run_relay(reply)["sent"]
    target = urlsplit(sent)
    assert (target.scheme, target.netloc, target.path) == ("http", f"127.0.0.1:{PORT}", "/oauth/netsuite/callback")
    assert parse_qs(target.query) == {"code": ["code-1"], "state": [state], "company": [ACCOUNT]}
    # Following the relay completes the login.
    page = api.get(f"{target.path}?{target.query}")
    assert page.status_code == 200 and f"netsuite-{ACCOUNT}-1" in services.registry.all()


def test_the_relay_page_uses_the_port_in_the_state_and_nothing_else():
    assert urlsplit(run_relay("?code=c&state=v1.abc.9123")["sent"]).netloc == "127.0.0.1:9123"
    for state in ("v1.abc.80", "v1.abc.8765@evil.example", "v2.abc.8765", "v1..8765", "v1.abc.0x2000", ""):
        outcome = run_relay(f"?code=c&state={state}")
        assert outcome["sent"] is None and "did not come from yoraito-sync" in outcome["shown"], state


def test_the_hosted_relay_is_the_default_redirect():
    from yoraito_sync.settings import Settings

    assert Settings().netsuite_redirect_uri == "https://yoraitoai.github.io/netsuite-relay/"
