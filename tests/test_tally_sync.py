"""TallyPrime in yoraito-sync: connect, the host rule, build the connector, sync, against a
fake TallyPrime answering XML in the shapes yoraito-core's Tally tests use (Tally's XML
interface: collections as ENVELOPE/BODY/DATA/COLLECTION, vouchers from a Voucher
collection narrowed by a $Date filter, UTF-16 answers to UTF-16 requests, errors as
STATUS 0 with LINEERROR)."""

import re
import socket
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal
from xml.sax.saxutils import escape, quoteattr

import httpx
import pytest
from starlette.testclient import TestClient

from conftest import PORT, call_tools
from yoraito_core import installkey
from yoraito_core.connectors.tally.connector import TallyConnector
from yoraito_core.secretstore import MemorySecretStore
from yoraito_core.storage import SnapshotStore
from yoraito_sync import APP, tally_host
from yoraito_sync.daemon import Services, create_app
from yoraito_sync.gui.api import MESSAGES
from yoraito_sync.settings import Settings
from yoraito_sync.sync_loop import wait_until_idle

COMPANY = "Kumar Traders"
GUID = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
TENANT = f"tally-{GUID}"

GROUPS = [  # (name, parent, reserved name)
    ("Capital Account", "", "Capital Account"),
    ("Current Assets", "", "Current Assets"),
    ("Sales Accounts", "", "Sales Accounts"),
    ("Indirect Expenses", "", "Indirect Expenses"),
    ("Cash-in-Hand", "Current Assets", "Cash-in-Hand"),
    ("Sundry Debtors", "Current Assets", "Sundry Debtors"),
]
LEDGERS = [  # (name, parent, opening balance as Tally writes it: credit positive)
    ("Cash", "Cash-in-Hand", "-50000.00"),
    ("Capital", "Capital Account", "50000.00"),
    ("Acme Retail", "Sundry Debtors", ""),
    ("Sales", "Sales Accounts", ""),
    ("Rent", "Indirect Expenses", ""),
]
# (date, number, type, party, entries: (ledger, AMOUNT as Tally writes it, ISDEEMEDPOSITIVE))
VOUCHERS = [
    ("20260610", "S-1", "Sales", "Acme Retail", [("Acme Retail", "-11800.00", "Yes"), ("Sales", "11800.00", "No")]),
    ("20260915", "P-1", "Payment", "", [("Rent", "-2000.00", "Yes"), ("Cash", "2000.00", "No")]),
    ("20261001", "R-1", "Receipt", "Acme Retail", [("Cash", "-5000.00", "Yes"), ("Acme Retail", "5000.00", "No")]),
]


def envelope(data, status="1"):
    return (f"<ENVELOPE><HEADER><VERSION>1</VERSION><STATUS>{status}</STATUS></HEADER><BODY><DESC></DESC>"
            f"<DATA>{data}</DATA></BODY></ENVELOPE>")


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
FILTER = re.compile(r'\$Date >= \$\$Date:"(\d+)-(\w+)-(\d{4})" AND \$Date < \$\$Date:"(\d+)-(\w+)-(\d{4})"')


def filter_bounds(formula):
    """(lower, upper) as YYYYMMDD from the voucher filter yoraito-core sends."""
    d1, m1, y1, d2, m2, y2 = FILTER.fullmatch(formula).groups()
    return (f"{y1}{MONTHS.index(m1) + 1:02d}{int(d1):02d}", f"{y2}{MONTHS.index(m2) + 1:02d}{int(d2):02d}")


def voucher_xml(i, day, number, kind, party, entries):
    lines = "".join(f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{escape(n)}</LEDGERNAME><ISDEEMEDPOSITIVE>{d}"
                    f"</ISDEEMEDPOSITIVE><AMOUNT>{a}</AMOUNT></ALLLEDGERENTRIES.LIST>" for n, a, d in entries)
    return (f'<VOUCHER VCHTYPE={quoteattr(kind)} ACTION="Create"><DATE>{day}</DATE><GUID>{GUID}-v{i:04d}</GUID>'
            f"<VOUCHERTYPENAME>{escape(kind)}</VOUCHERTYPENAME><VOUCHERNUMBER>{number}</VOUCHERNUMBER>"
            f"<PARTYLEDGERNAME>{escape(party)}</PARTYLEDGERNAME>{lines}</VOUCHER>")


class FakeTally:
    """TallyPrime's XML interface for one open company; records the address and kind of each request."""

    def __init__(self):
        self.requests = []  # (host, port, kind, what)
        self.open_companies = [COMPANY, "Sharma & Sons"]
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        self.utf16 = request.headers.get("content-type", "").endswith("charset=utf-16")
        root = ET.fromstring(request.content.decode("utf-16-le" if self.utf16 else "utf-8"))
        kind = root.findtext("HEADER/TYPE").lower()
        static = {c.tag.upper(): (c.text or "").strip() for c in root.find("BODY/DESC/STATICVARIABLES")}
        what = (root.findtext("BODY/DESC/TDL/TDLMESSAGE/COLLECTION/TYPE") if kind == "collection"
                else root.findtext("HEADER/ID"))
        self.requests.append((request.url.host, request.url.port, kind, what))
        if what != "Company" and static.get("SVCURRENTCOMPANY") != COMPANY:
            return self.xml(envelope("<LINEERROR>Could not set 'SVCurrentCompany'</LINEERROR>", status="0"))
        if what == "Voucher":
            lower, upper = filter_bounds(root.findtext("BODY/DESC/TDL/TDLMESSAGE/SYSTEM"))
            chosen = "".join(voucher_xml(i, *v) for i, v in enumerate(VOUCHERS) if lower <= v[0] < upper)
            return self.xml(envelope(f"<COLLECTION>{chosen}</COLLECTION>"))
        if kind == "collection":
            return self.xml(envelope("<COLLECTION>" + getattr(self, f"objects_{what.lower()}")(static) + "</COLLECTION>"))
        return self.xml(envelope("<LINEERROR>Unknown Request, cannot be processed</LINEERROR>", status="0"))

    def xml(self, body):
        # As TallyPrime 7.2 answers a UTF-16 request: in UTF-16 without a byte-order mark.
        return httpx.Response(200, content=body.encode("utf-16-le" if self.utf16 else "utf-8"))

    def objects_company(self, static):
        return "".join(
            f'<COMPANY NAME={quoteattr(name)} RESERVEDNAME="">'
            + (f'<GUID TYPE="String">{GUID}</GUID>' if name == COMPANY else "")
            + '<BOOKSFROM TYPE="Date">20250401</BOOKSFROM><STARTINGFROM TYPE="Date">20250401</STARTINGFROM>'
              '<CURRENCYNAME TYPE="String">₹</CURRENCYNAME></COMPANY>' for name in self.open_companies)

    def objects_currency(self, static):
        return '<CURRENCY NAME="₹" RESERVEDNAME=""></CURRENCY>'

    def objects_group(self, static):
        return "".join(f"<GROUP NAME={quoteattr(n)} RESERVEDNAME={quoteattr(r)}><PARENT>{escape(p)}</PARENT>"
                       f"<GUID>{GUID}-g{i:04d}</GUID></GROUP>" for i, (n, p, r) in enumerate(GROUPS, start=1))

    def objects_ledger(self, static):
        to = static.get("SVTODATE", "99991231")
        out = []
        for i, (name, parent, opening) in enumerate(LEDGERS, start=1):
            closing = Decimal(opening or 0) + sum((Decimal(a) for day, *_, entries in VOUCHERS if day <= to
                                                   for n, a, _ in entries if n == name), Decimal(0))
            out.append(f'<LEDGER NAME={quoteattr(name)} RESERVEDNAME=""><PARENT>{escape(parent)}</PARENT>'
                       f"<GUID>{GUID}-l{i:04d}</GUID><OPENINGBALANCE>{opening}</OPENINGBALANCE>"
                       f"<CLOSINGBALANCE>{closing:.2f}</CLOSINGBALANCE></LEDGER>")
        return "".join(out)

    def objects_vouchertype(self, static):
        return "".join(f"<VOUCHERTYPE NAME={quoteattr(n)} RESERVEDNAME={quoteattr(n)}><PARENT>{n}</PARENT>"
                       "</VOUCHERTYPE>" for n in ("Sales", "Receipt", "Payment", "Journal"))

    def objects_stockitem(self, static):
        return f'<STOCKITEM NAME="Widget" RESERVEDNAME=""><PARENT/><GUID>{GUID}-s0001</GUID></STOCKITEM>'


@pytest.fixture
def fake():
    return FakeTally()


@pytest.fixture
def services(tmp_path, monkeypatch, fake):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path / "home"))
    return Services(settings=Settings(port=PORT, sync_on_connect=False, sync_interval_minutes=0),
                    secrets=MemorySecretStore(), store=SnapshotStore(tmp_path / "storage"),
                    http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404))),
                    tally_http=httpx.Client(transport=httpx.MockTransport(fake)))


@pytest.fixture
def api(services):
    client = TestClient(create_app(services), base_url=f"http://127.0.0.1:{PORT}")
    client.headers[installkey.KEY_HEADER] = installkey.load_or_create(services.secrets, APP)
    return client


@pytest.fixture
def resolver(monkeypatch):
    """Host names the fake network knows, as getaddrinfo answers them."""
    names = {}

    def getaddrinfo(host, port, *args, **kwargs):
        if host not in names:
            raise socket.gaierror(11001, "getaddrinfo failed")
        return [(socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 0))
                for a in names[host]]

    monkeypatch.setattr(tally_host.socket, "getaddrinfo", getaddrinfo)
    return names


def connect(api, **body):
    return api.post("/api/v1/tally/connect", json={"company": COMPANY, **body})


def test_connect_registers_the_open_company_without_secrets(api, services, fake):
    response = connect(api, company="kumar  traders")  # Tally's names compare without case or spacing
    assert response.status_code == 200, response.text
    assert response.json() == {"tenant_id": TENANT, "company_name": COMPANY, "sync_started": False, "notes": []}
    assert services.registry.get(TENANT) == {"provider": "tally", "account_id": GUID, "company_name": COMPANY,
                                             "host": "localhost", "port": 9000}
    assert fake.requests == [("localhost", 9000, "collection", "Company")]
    assert services.secrets.get(f"tally:{GUID}") is None


def test_connect_starts_the_first_sync(api, services, fake):
    services.settings.sync_on_connect = True
    response = connect(api)
    assert response.json()["sync_started"] is True
    wait_until_idle(services.runner, TENANT)
    assert services.sync_log.entries(TENANT, limit=1)[0]["ok"]


def test_companies_lists_what_is_open_in_tally(api, fake):
    connect(api)
    response = api.get("/api/v1/tally/companies", params={"host": "127.0.0.1", "port": 9001})
    assert response.status_code == 200, response.text
    companies = response.json()["companies"]
    assert [(c["name"], c["connected"]) for c in companies] == [(COMPANY, True), ("Sharma & Sons", False)]
    assert companies[0]["tenant_id"] == TENANT and companies[1]["tenant_id"] == "tally-sharma-sons"
    assert fake.requests[-1][:2] == ("127.0.0.1", 9001)


def test_a_company_that_is_not_open_is_not_registered(api, services, fake):
    response = connect(api, company="Gupta Steel")
    assert response.status_code == 409
    body = response.json()
    assert body["error"] == "tally_company_not_open"
    assert "Kumar Traders" in body["detail"] and "Sharma & Sons" in body["detail"]
    assert services.registry.all() == {}


def test_tally_not_running(api, services, fake):
    fake.down = True
    response = connect(api, port=9001)
    assert response.status_code == 502
    assert response.json()["error"] == "tally_unavailable" and "localhost:9001" in response.json()["detail"]
    assert services.registry.all() == {}


@pytest.mark.parametrize("host, sent_to", [
    ("localhost", "localhost"), ("127.0.0.1", "127.0.0.1"), ("192.168.1.20", "192.168.1.20"),
    ("10.4.0.9", "10.4.0.9"), ("172.20.1.1", "172.20.1.1"), ("::1", "::1"), ("[fd00::5]", "fd00::5"),
])
def test_this_computer_and_the_private_network_are_allowed(api, fake, host, sent_to):
    assert connect(api, host=host).status_code == 200
    assert fake.requests[-1][0] == sent_to


@pytest.mark.parametrize("host", ["8.8.8.8", "203.0.113.7", "169.254.169.254", "2001:db8::1", "::ffff:8.8.8.8"])
def test_other_addresses_are_refused_before_any_request(api, services, fake, host):
    response = connect(api, host=host)
    assert response.status_code == 400
    assert response.json()["error"] == "tally_host_not_allowed"
    assert "tally_allowed_hosts" in response.json()["detail"]
    assert fake.requests == [] and services.registry.all() == {}


def test_a_host_name_must_resolve_to_the_private_network_and_is_pinned(api, services, fake, resolver):
    resolver["ACCOUNTS-PC"] = ["fd00::7", "192.168.1.20"]
    resolver["tally.example.com"] = ["192.168.1.21", "93.184.216.34"]  # one public address is enough to refuse
    assert connect(api, host="ACCOUNTS-PC").status_code == 200
    # The request went to the address that was checked, not to a second lookup (IPv4 first).
    assert fake.requests[-1][0] == "192.168.1.20"
    assert services.registry.get(TENANT)["host"] == "ACCOUNTS-PC"
    refused = connect(api, host="tally.example.com")
    assert refused.status_code == 400 and refused.json()["error"] == "tally_host_not_allowed"
    unknown = connect(api, host="no-such-pc")
    assert unknown.status_code == 502 and unknown.json()["error"] == "tally_unavailable"
    assert "no-such-pc" in unknown.json()["detail"]


def test_tally_allowed_hosts_widens_the_rule(api, services, fake, resolver):
    resolver["tally.vpn.example.com"] = ["93.184.216.34"]
    services.settings.tally_allowed_hosts = ["203.0.113.7", "TALLY.vpn.example.com"]
    assert connect(api, host="203.0.113.7").status_code == 200
    assert connect(api, host="tally.vpn.example.com").status_code == 200
    assert [r[0] for r in fake.requests] == ["203.0.113.7", "tally.vpn.example.com"]


def test_allowed_hosts_come_from_settings_or_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path))
    assert Settings.load().tally_allowed_hosts == []
    monkeypatch.setenv("YORAITO_SYNC_TALLY_ALLOWED_HOSTS", "203.0.113.7, tally.vpn.example.com")
    assert Settings.load().tally_allowed_hosts == ["203.0.113.7", "tally.vpn.example.com"]


def test_the_rule_is_checked_again_before_every_sync(api, services, resolver):
    resolver["ACCOUNTS-PC"] = ["192.168.1.20"]
    connect(api, host="ACCOUNTS-PC")
    resolver["ACCOUNTS-PC"] = ["93.184.216.34"]  # the name now points outside the office
    with pytest.raises(tally_host.TallyHostRefused):
        services.connector(TENANT)
    assert services.runner.run_now(TENANT, "full", wait=True)
    assert "TallyHostRefused" in services.sync_log.entries(TENANT, limit=1)[0]["error"]


def test_the_connector_and_a_full_sync(api, services, fake):
    connect(api, host="192.168.1.20", port=9001)
    connector = services.connector(TENANT)
    assert isinstance(connector, TallyConnector) and connector.tenant_id == TENANT
    assert (connector.client.company, connector.client.host, connector.client.port) == (COMPANY, "192.168.1.20", 9001)
    assert connector.client.http is services.tally_http
    assert services.runner.run_now(TENANT, "full", wait=True)
    entry = services.sync_log.entries(TENANT, limit=1)[0]
    assert entry["ok"] and not entry["error"], entry
    assert entry["provider"] == "tally"
    tb = services.store.sql(TENANT, "SELECT account_name, debit, credit FROM trial_balance").to_pylist()
    assert sum(r["debit"] for r in tb) == sum(r["credit"] for r in tb) > 0
    debits = {r["account_name"]: r["debit"] for r in tb}
    assert (debits["Cash"], debits["Acme Retail"]) == (Decimal("53000"), Decimal("6800"))
    # Every voucher request went to the registered address, one month at a time.
    months = [r for r in fake.requests if r[3] == "Voucher"]
    assert months and all(r[:2] == ("192.168.1.20", 9001) for r in months)
    assert len(months) >= (date.today().year - 2025) * 12 + date.today().month - 3


def test_tally_syncs_every_two_hours_by_default(services):
    assert Settings().tally_sync_interval_minutes == 120
    assert services.runner.provider_intervals["tally"] == 120


def test_mcp_connects_tally_by_company_name(services, tmp_path, fake):
    missing, refused, connected = call_tools(
        services, tmp_path,
        ("sync_connect", {"provider": "tally"}),
        ("sync_connect", {"provider": "tally", "company": COMPANY, "host": "8.8.8.8"}),
        ("sync_connect", {"provider": "tally", "company": COMPANY}),
    )
    # Without a company name the tool lists the companies open in TallyPrime.
    assert missing.is_error and "Kumar Traders" in missing.content[0].text and "Sharma & Sons" in missing.content[0].text
    assert refused.is_error and "tally_host_not_allowed" in refused.content[0].text
    assert "tally_allowed_hosts" in refused.content[0].text
    assert not connected.is_error
    assert connected.structured_content["tenant_id"] == TENANT
    assert "sync_pull" in connected.structured_content["next_step"]


def test_the_window_explains_the_host_rule():
    assert "tally_allowed_hosts" in MESSAGES["tally_host_not_allowed"]
