"""The yoraito-sync daemon: a FastAPI app on 127.0.0.1.

Every route except the health probe, the OAuth callbacks and the session
hand-off needs the per-install key (``X-Yoraito-Key``) or the browser session
cookie; see :mod:`yoraito_core.localapi`.
"""

from __future__ import annotations

import getpass
import html
import json
import re
import secrets
import shutil
import threading
import time
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from yoraito_core import installkey

from . import keyfile
from yoraito_core.connectors.quickbooks import auth as qbo_auth
from yoraito_core.connectors.base import Connector
from yoraito_core.connectors.netsuite import auth as netsuite_auth
from yoraito_core.connectors.netsuite.client import NetSuiteClient, NetSuiteError
from yoraito_core.connectors.netsuite.connector import NetSuiteConnector
from yoraito_core.connectors.netsuite.connector import connections as netsuite_connections
from yoraito_core.connectors.quickbooks.client import QboClient
from yoraito_core.connectors.quickbooks.connector import QuickBooksConnector
from yoraito_core.connectors.sage import auth as sage_auth
from yoraito_core.connectors.sage.client import SageClient, SageError
from yoraito_core.connectors.sage.client import businesses as sage_businesses
from yoraito_core.connectors.sage.connector import SageConnector
from yoraito_core.connectors.sage.connector import tenant_id_for as sage_tenant_id_for
from yoraito_core.connectors.tally.client import TallyClient, TallyCompanyNotOpen, TallyError, TallyUnavailable
from yoraito_core.connectors.tally.connector import TallyConnector
from yoraito_core.connectors.tally.connector import tenant_id_for as tally_tenant_id_for
from yoraito_core.connectors.tally.masters import company_key, name_of, parse_date, text
from yoraito_core.connectors.xero import auth as xero_auth
from yoraito_core.connectors.xero.client import XeroClient
from yoraito_core.connectors.xero.connector import XeroConnector
from yoraito_core.connectors.zoho import auth as zoho_auth
from yoraito_core.connectors.zoho.client import ZohoClient, ZohoError
from yoraito_core.connectors.zoho.connector import ZohoConnector
from yoraito_core.connectors.quickbooks.pull import company_settings, pull_trial_balance, tenant_id_for
from yoraito_core.localapi import LocalGuard
from yoraito_core.oauth.sealed import new_keypair, open_sealed
from yoraito_core.oauth.state import PendingLogins, make_state, parse_state, pkce_pair
from yoraito_core.paths import app_dir, storage_root
from yoraito_core.ratelimit import RateLimiter
from yoraito_core.secretstore import SecretStore
from yoraito_core.storage import SnapshotStore

from . import (APP, __version__, ai_api, analysis_tables, consolidation_api, excel, graph, hosted, report_tables,
               sheets, tally_host, templates)
from .consolidation_api import is_group
from .settings import Settings, SettingsError
from .sync_loop import ConnectionRegistry, SyncLog, SyncRunner, SyncStateStore, TenantRecords

BYO_APP_ENTRY = "qbo:byo-app"
# The app keys in the keychain, set by the window's Settings dialog or the `set-app` commands.
ZOHO_APP_ENTRY = "zoho:app"  # {"client_id", "client_secret"}, `yoraito-sync zoho set-app`
# {"client_id", "client_secret" (empty for a public client)}, `yoraito-sync netsuite set-app`
NETSUITE_APP_ENTRY = "netsuite:app"
SAGE_APP_ENTRY = sage_auth.APP_ENTRY  # {"client_id", "client_secret"}, `yoraito-sync sage set-app`
SESSION_PATH = "/session"
SESSION_CODE_SECONDS = 120
# Where a session link may send the browser: a path on this daemon, never another site.
_NEXT_PATH = re.compile(r"^/(?![/\\])[A-Za-z0-9/_.?=&%-]{0,500}$")
_TENANT = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


def os_user() -> str:
    """Who changes a consolidation group's setup: the OS user running the daemon."""
    try:
        return getpass.getuser() or "local user"
    except Exception:  # no user name in the environment or the password database
        return "local user"


@dataclass
class Services:
    settings: Settings
    secrets: SecretStore
    store: SnapshotStore
    http: httpx.Client
    pending: PendingLogins = field(default_factory=PendingLogins)
    session_codes: dict[str, tuple[float, str]] = field(default_factory=dict)  # code: (issued, where to go)
    lock: threading.Lock = field(default_factory=threading.Lock)
    registry: ConnectionRegistry | None = None
    states: SyncStateStore | None = None
    sync_log: SyncLog | None = None
    runner: SyncRunner | None = None
    # Excel for the web: each company's workbook and last push, and the pushes running now.
    excel_online: TenantRecords | None = None
    excel_pushes: graph.PushRunner = field(default_factory=graph.PushRunner)
    # The Google Sheet chosen for each company with Google Picker.
    sheet_targets: TenantRecords | None = None
    # Recorded as created_by / confirmed_by on consolidation groups, rules, rates and eliminations.
    user_name: str = field(default_factory=os_user)
    # One limiter for every QuickBooks call the daemon makes, so a background
    # sync and an API request together stay under Intuit's per-company limits.
    limiter: RateLimiter = field(default_factory=RateLimiter)
    # Xero allows 60 calls a minute per organisation.
    xero_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(per_minute=55, per_second=5))
    # Zoho allows 100 calls a minute per organisation.
    zoho_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(per_minute=90, per_second=5))
    # NetSuite documents no per-minute limit, only an account-wide concurrency pool shared with the
    # customer's other integrations; the client also keeps at most two requests in flight per account.
    # Keyed by account, so every subsidiary of an account shares it.
    netsuite_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(per_minute=300, per_second=5))
    # Sage: 1,296,000 calls a day per app and user (900 a minute on average). Keyed by login, so the
    # businesses one Sage user reaches share it.
    sage_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(per_minute=600, per_second=10))
    # TallyPrime on this computer or the office network: a proxy set in the environment must not
    # carry those requests, so Tally gets its own HTTP client.
    tally_http: httpx.Client = field(default_factory=lambda: httpx.Client(trust_env=False))
    _vault: qbo_auth.TokenVault | None = None
    _hosted: hosted.HostedService | None = None
    _xero: xero_auth.XeroAuth | None = None
    _zoho: zoho_auth.ZohoAuth | None = None
    _netsuite: netsuite_auth.NetSuiteAuth | None = None
    _netsuite_app: tuple[str, str | None] | None = None
    _sage: sage_auth.SageAuth | None = None
    _sage_app: tuple[str, str] | None = None
    _google: sheets.GoogleAuth | None = None
    _microsoft: graph.MicrosoftAuth | None = None

    def __post_init__(self) -> None:
        home = app_dir(APP)
        self.registry = self.registry or ConnectionRegistry(home / "connections.json")
        self.states = self.states or SyncStateStore(home)
        self.sync_log = self.sync_log or SyncLog(home / "sync_log.jsonl")
        self.excel_online = self.excel_online or TenantRecords(home / "excel_online.json")
        self.sheet_targets = self.sheet_targets or TenantRecords(home / "sheet_targets.json")
        self.runner = self.runner or SyncRunner(self.connector, self.store, self.states, self.sync_log,
                                                self.registry, self.settings.sync_interval_minutes,
                                                self.provider_intervals())

    def provider_intervals(self) -> dict[str, int]:
        """Minutes between syncs for the systems with their own interval; QuickBooks uses sync_interval_minutes."""
        return {"xero": self.settings.xero_sync_interval_minutes,
                "zoho": self.settings.zoho_sync_interval_minutes,
                "tally": self.settings.tally_sync_interval_minutes,
                "netsuite": self.settings.netsuite_sync_interval_minutes,
                "sage": self.settings.sage_sync_interval_minutes}

    def reload_settings(self) -> bool:
        """Read settings.json again into the settings every route reads. The port stays until a restart;
        True when the file names another port, so a restart is needed for it."""
        fresh = Settings.load()
        for f in fields(Settings):
            if f.name != "port":
                setattr(self.settings, f.name, getattr(fresh, f.name))
        self.runner.interval_minutes = self.settings.sync_interval_minutes
        self.runner.provider_intervals = self.provider_intervals()
        if self.settings.sync_interval_minutes > 0:
            self.runner.start_schedule()  # no-op when it runs already; it reads the interval on every wait
        return fresh.port != self.settings.port

    def install_key(self) -> str:
        # The file is written by the app for the Claude Desktop extension. Prefer it when it
        # exists, so a separate process and the daemon always agree without a Keychain prompt.
        key = keyfile.read()
        if not key:
            key = installkey.load_or_create(self.secrets, APP)
        keyfile.write(key)
        return key

    def byo_app(self) -> dict | None:
        raw = self.secrets.get(BYO_APP_ENTRY)
        return json.loads(raw) if raw else None

    def exchangers(self) -> dict[str, qbo_auth.TokenExchanger]:
        out: dict[str, qbo_auth.TokenExchanger] = {}
        if self.settings.qbo_hosted_exchange_url:
            out["hosted"] = qbo_auth.HostedExchanger(self.settings.qbo_hosted_exchange_url,
                                                     self.settings.qbo_hosted_client_id, self.http)
        app = self.byo_app()
        if app:
            out["byo"] = qbo_auth.DirectExchanger(app["client_id"], app["client_secret"], self.http)
        return out

    def hosted_service(self) -> hosted.HostedService | None:
        if not self.settings.auth_service_url:
            return None
        with self.lock:
            if self._hosted is None:
                self._hosted = hosted.HostedService(self.settings.auth_service_url, self.http)
            return self._hosted

    def vault(self) -> qbo_auth.TokenVault:
        """One vault for the daemon's life, so access tokens are reused for their
        hour and two requests never refresh (and rotate) the same token at once."""
        with self.lock:
            if self._vault is None:
                self._vault = qbo_auth.TokenVault(self.secrets, {})
            self._vault.exchangers = self.exchangers()  # picks up a bring-your-own app saved later
            return self._vault

    def qbo_client(self, realm_id: str) -> QboClient:
        vault = self.vault()
        connection = vault.connection(realm_id)
        if connection is None:
            raise qbo_auth.QboAuthError(f"QuickBooks company {realm_id} is not connected")
        return QboClient(realm_id, vault, self.http, environment=connection.environment, limiter=self.limiter)

    def connector(self, tenant_id: str) -> Connector:
        """The connector for a connected company, whatever system it is in."""
        entry = self.registry.get(tenant_id)
        if entry is None:
            raise KeyError(f"{tenant_id} is not connected")
        if entry["provider"] == "quickbooks":
            return QuickBooksConnector(self.qbo_client(entry["account_id"]))
        if entry["provider"] == "xero":
            client = XeroClient(entry["account_id"], entry["auth_id"], self.xero(), self.http,
                                limiter=self.xero_limiter)
            return XeroConnector(client)
        if entry["provider"] == "zoho":
            client = ZohoClient(entry["account_id"], entry["auth_id"], self.zoho(), self.http,
                                entry.get("api_domain") or zoho_auth.DEFAULT_API_DOMAIN, limiter=self.zoho_limiter)
            return ZohoConnector(client)
        if entry["provider"] == "tally":
            client = self.tally_client(entry["company_name"], entry.get("host") or "localhost",
                                       int(entry.get("port") or 9000))
            return TallyConnector(client, company_id=entry["account_id"])
        if entry["provider"] == "netsuite":
            client = NetSuiteClient(entry["account_id"], self.netsuite(), self.http, limiter=self.netsuite_limiter)
            return NetSuiteConnector(client, subsidiary_id=entry.get("subsidiary_id"))
        if entry["provider"] == "sage":
            client = SageClient(entry["account_id"], entry["auth_id"], self.sage(), self.http,
                                limiter=self.sage_limiter)
            return SageConnector(client, business_name=entry.get("company_name") or None)
        raise KeyError(f"no connector for {entry['provider']}")

    def tally_client(self, company: str, host: str, port: int) -> TallyClient:
        """A client for one TallyPrime company, at an address the host rule allows (see
        :mod:`.tally_host`). Built for every sync, so the rule is checked again each time."""
        return TallyClient(company, host=tally_host.address(host, self.settings.tally_allowed_hosts), port=port,
                           http=self.tally_http)

    def xero(self) -> xero_auth.XeroAuth:
        """One Xero token store for the daemon's life, like the QuickBooks vault."""
        service = self.hosted_service()
        if service is not None:
            try:
                client_id = service.client_id("xero")
            except hosted.HostedServiceError as exc:
                raise HTTPException(502, str(exc)) from None
            with self.lock:
                if self._xero is None or self._xero.client_id != client_id:
                    self._xero = hosted.HostedXeroAuth(client_id, service, self.secrets, self.http)
                return self._xero
        if not self.settings.xero_client_id:
            raise HTTPException(409, "xero_client_not_configured")
        with self.lock:
            if self._xero is None or self._xero.client_id != self.settings.xero_client_id:
                self._xero = xero_auth.XeroAuth(self.settings.xero_client_id, self.secrets, self.http)
            return self._xero

    def zoho_app(self) -> dict | None:
        raw = self.secrets.get(ZOHO_APP_ENTRY)
        return json.loads(raw) if raw else None

    def zoho(self) -> zoho_auth.ZohoAuth:
        """One Zoho token store for the daemon's life. The client secret stays in the auth service."""
        service = self.hosted_service()
        if service is not None:
            try:
                client_id = service.client_id("zoho")
            except hosted.HostedServiceError as exc:
                raise HTTPException(502, str(exc)) from None
            with self.lock:
                if self._zoho is None or self._zoho.client_id != client_id:
                    self._zoho = hosted.HostedZohoAuth(client_id, service, self.secrets, self.http)
                return self._zoho
        app = self.zoho_app()
        if not app:
            raise HTTPException(409, "zoho_app_not_configured")
        with self.lock:
            if self._zoho is None or self._zoho.client_id != app["client_id"]:
                self._zoho = zoho_auth.ZohoAuth(app["client_id"], app["client_secret"], self.secrets, self.http)
            return self._zoho

    def netsuite_app(self) -> dict | None:
        raw = self.secrets.get(NETSUITE_APP_ENTRY)
        return json.loads(raw) if raw else None

    def netsuite(self) -> netsuite_auth.NetSuiteAuth:
        """One NetSuite token store for the daemon's life: a public client's refresh token rotates on
        every refresh, so two refreshes of one account must never run at once."""
        app = self.netsuite_app()
        if not app or not app.get("client_id"):
            raise HTTPException(409, "netsuite_app_not_configured")
        key = (app["client_id"], app.get("client_secret") or None)
        service = self.hosted_service()
        with self.lock:
            if self._netsuite is None or self._netsuite_app != key:
                if service is not None:
                    self._netsuite = hosted.HostedNetSuiteAuth(key[0], service, self.secrets, self.http,
                                                               client_secret=key[1])
                else:
                    self._netsuite = netsuite_auth.NetSuiteAuth(key[0], self.secrets, self.http, client_secret=key[1])
                self._netsuite_app = key
            return self._netsuite

    def sage(self) -> sage_auth.SageAuth:
        """One Sage token store for the daemon's life (Sage rotates the refresh token on every
        refresh). The client secret stays in the auth service or the keychain."""
        service = self.hosted_service()
        if service is not None:
            try:
                client_id = service.client_id("sage")
            except hosted.HostedServiceError as exc:
                raise HTTPException(502, str(exc)) from None
            key = (client_id, "hosted")
            with self.lock:
                if self._sage is None or self._sage_app != key:
                    self._sage = sage_auth.SageAuth(hosted.HostedSageExchanger(client_id, service),
                                                    self.secrets, self.http)
                    self._sage_app = key
                return self._sage
        app = sage_auth.load_app(self.secrets)
        if app is None:
            raise HTTPException(409, "sage_app_not_configured")
        with self.lock:
            if self._sage is None or self._sage_app != app:
                self._sage = sage_auth.SageAuth(sage_auth.DirectExchanger(app[0], app[1], self.http), self.secrets,
                                                self.http)
                self._sage_app = app
            return self._sage

    def google(self) -> sheets.GoogleAuth:
        """One Google token store for the daemon's life, so an access token is reused for its hour."""
        service = self.hosted_service()
        if not self.settings.google_client_id and service is not None:
            try:
                client_id = service.client_id("google")
            except hosted.HostedServiceError as exc:
                raise HTTPException(502, str(exc)) from None
            with self.lock:
                if self._google is None or not isinstance(self._google, hosted.HostedGoogleAuth) or self._google.client_id != client_id:
                    self._google = hosted.HostedGoogleAuth(client_id, service, self.secrets, self.http)
                return self._google
        if not self.settings.google_client_id:
            raise HTTPException(409, "google_client_not_configured")
        with self.lock:
            client = (self.settings.google_client_id, self.settings.google_client_secret)
            if self._google is None or not isinstance(self._google, sheets.GoogleAuth) or isinstance(self._google, hosted.HostedGoogleAuth) or (self._google.client_id, self._google.client_secret) != client:
                self._google = sheets.GoogleAuth(*client, self.secrets, self.http)
            return self._google

    def microsoft(self) -> graph.MicrosoftAuth:
        """One Microsoft token store for the daemon's life, like the Google one."""
        service = self.hosted_service()
        if not self.settings.ms_client_id and service is not None:
            try:
                client_id = service.client_id("microsoft")
                tenant = graph.check_tenant(service.config().get("microsoft", {}).get("tenant") or self.settings.ms_tenant)
            except hosted.HostedServiceError as exc:
                raise HTTPException(502, str(exc)) from None
            except graph.MicrosoftError:
                raise HTTPException(409, "bad_ms_tenant") from None
            with self.lock:
                if self._microsoft is None or not isinstance(self._microsoft, hosted.HostedMicrosoftAuth) or (
                        self._microsoft.client_id, self._microsoft.tenant) != (client_id, tenant):
                    self._microsoft = hosted.HostedMicrosoftAuth(client_id, tenant, service, self.secrets, self.http)
                return self._microsoft
        if not self.settings.ms_client_id:
            raise HTTPException(409, "microsoft_client_not_configured")
        try:
            tenant = graph.check_tenant(self.settings.ms_tenant)
        except graph.MicrosoftError:
            raise HTTPException(409, "bad_ms_tenant") from None
        with self.lock:
            if self._microsoft is None or not isinstance(self._microsoft, graph.MicrosoftAuth) or isinstance(self._microsoft, hosted.HostedMicrosoftAuth) or (self._microsoft.client_id, self._microsoft.tenant) != (
                    self.settings.ms_client_id, tenant):
                self._microsoft = graph.MicrosoftAuth(self.settings.ms_client_id, tenant, self.secrets, self.http)
            return self._microsoft

    def fiscal_start_month(self, tenant_id: str) -> int:
        """The month the company's fiscal year starts: its sync's history starts on that month's first day."""
        state = self.states.load(tenant_id)
        return date.fromisoformat(state.history_start).month if state else 1

    def company_name(self, tenant_id: str) -> str:
        return (self.registry.get(tenant_id) or {}).get("company_name") or ""


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title>"
        f"<body style='font-family:system-ui;max-width:40rem;margin:3rem auto;padding:0 1rem'>"
        f"<h1 style='font-size:1.3rem'>{html.escape(title)}</h1>{body}</body>",
        status_code=status,
    )


def _problem(status: int, code: str, message: str) -> JSONResponse:
    """An error with a code for programs and a sentence for people: the window and the command line
    read ``detail``, MCP clients ``message``."""
    return JSONResponse({"error": code, "detail": message, "message": message}, status_code=status)


def _last_complete_month() -> date:
    """Tables default to the end of the last complete month: comparing a few days of this month
    with all of the same month last year (or a full month of budget) misleads."""
    return date.today().replace(day=1) - timedelta(days=1)


def _json_rows(table) -> list[dict]:
    rows = []
    for r in table.to_pylist():
        out = {}
        for k, v in r.items():
            if isinstance(v, Decimal):
                out[k] = float(v)
            elif isinstance(v, date):
                out[k] = v.isoformat()
            else:
                out[k] = v
        out["net"] = float((r["debit"] or 0) - (r["credit"] or 0))
        rows.append(out)
    return rows


class ConnectQbo(BaseModel):
    mode: str = "hosted"
    environment: str = "production"


class ConnectTally(BaseModel):
    company: str = Field(min_length=1, max_length=200)  # its name as TallyPrime shows it
    host: str = Field(default="localhost", max_length=255)
    port: int = Field(default=9000, ge=1, le=65535)


class ConnectNetSuite(BaseModel):
    account_id: str = Field(min_length=1, max_length=64)  # e.g. 1234567, or 1234567_SB1 for a sandbox


class PullBody(BaseModel):
    as_of: date
    accounting_method: str = "Accrual"


class SyncBody(BaseModel):
    mode: str = "auto"


class PushBody(BaseModel):
    spreadsheet_id: str | None = None


class SheetTargetBody(BaseModel):
    spreadsheet_id: str


class ExcelOnlinePushBody(BaseModel):
    # Template ids (``yoraito-sync excel templates``) or "all"; the trial balance always goes first.
    tables: list[str] = []
    # True: push now and answer with the result. False: start it and answer 202; poll /status.
    wait: bool = False


class SessionCodeBody(BaseModel):
    next: str = "/"


def create_app(services: Services) -> LocalGuard:
    s = services
    port = s.settings.port
    api = FastAPI(title="yoraito-sync", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)

    # -- status ----------------------------------------------------------------

    @api.get("/api/health")
    def health():
        return {"ok": True, "version": __version__}

    @api.get("/api/v1/tenants")
    def tenants():
        """Companies with data, and apart from them the consolidation groups (``group-...``), so
        nothing that lists companies shows a group as one."""
        companies, groups = [], []
        for tenant in s.store.tenants():
            latest = s.store.latest(tenant, "trial_balance")
            entry = {"tenant_id": tenant, "trial_balance": latest.to_dict() if latest else None}
            if is_group(tenant):
                groups.append({**entry, "kind": "group", "name": consolidation_api.group_name(s.store, tenant)})
            else:
                companies.append({**entry, "kind": "company"})
        return {"tenants": companies, "groups": groups}

    # -- data for spreadsheets ---------------------------------------------------

    @api.get("/api/v1/tenants/{tenant_id}/trial-balance")
    def trial_balance(tenant_id: str, snapshot: str | None = None):
        try:
            info, table = s.store.read(tenant_id, "trial_balance", snapshot)
        except (KeyError, ValueError):
            raise HTTPException(404, "no_trial_balance") from None
        rows = _json_rows(table)
        return {
            "tenant_id": tenant_id,
            "snapshot_id": info.snapshot_id,
            "created_at": info.created_at,
            "as_of": info.params.get("as_of"),
            "currency": rows[0]["currency"] if rows else None,
            "rows": rows,
        }

    @api.get("/api/v1/tenants/{tenant_id}/snapshots")
    def snapshots(tenant_id: str, dataset: str | None = None):
        try:
            return {"snapshots": [i.to_dict() for i in s.store.snapshots(tenant_id, dataset)]}
        except ValueError:
            raise HTTPException(404, "unknown_tenant") from None

    @api.get("/api/v1/tenants/{tenant_id}/trial-balance/diff")
    def diff(tenant_id: str, from_snapshot: str, to_snapshot: str):
        try:
            changes = s.store.diff_trial_balance(tenant_id, from_snapshot, to_snapshot)
        except (KeyError, ValueError):
            raise HTTPException(404, "unknown_snapshot") from None
        return {"changes": [{k: float(v) if isinstance(v, Decimal) else v for k, v in c.items()} for c in changes]}

    @api.get("/api/v1/tenants/{tenant_id}/reports")
    def reports(tenant_id: str):
        try:
            runs = report_tables.report_partitions(s.store, tenant_id)
        except ValueError:
            raise HTTPException(404, "unknown_tenant") from None
        return {"reports": [{"report": i.params.get("report"), "report_key": i.partition, "snapshot_id": i.snapshot_id,
                             "created_at": i.created_at, "params": i.params} for i in runs]}

    @api.get("/api/v1/tenants/{tenant_id}/reports/{report_name}/table")
    def report_table(tenant_id: str, report_name: str):
        try:
            table = report_tables.report_table(s.store, tenant_id, report_name)
        except (KeyError, ValueError):
            table = None
        if table is None:
            raise HTTPException(404, "no_report")
        return table

    @api.get("/api/v1/tenants/{tenant_id}/tables/{table_name}")
    def analysis(tenant_id: str, table_name: str, as_of: date | None = None, fiscal_start_month: int | None = None):
        if table_name not in analysis_tables.ANALYSES:
            raise HTTPException(404, "unknown_table")
        month = fiscal_start_month
        if is_group(tenant_id):
            raise HTTPException(404, "tables_are_for_companies")  # a group has no ledger of its own
        if month is None:
            try:
                month = s.fiscal_start_month(tenant_id)
            except ValueError:
                raise HTTPException(404, "unknown_tenant") from None
        if not 1 <= month <= 12:
            raise HTTPException(400, "bad_fiscal_start_month")
        try:
            through = as_of or _last_complete_month()
            table = analysis_tables.analysis_table(s.store, tenant_id, table_name, through, month)
        except ValueError:
            table = None
        if table is None:
            raise HTTPException(404, "no_data")
        return table

    @api.get("/api/v1/excel/templates")
    def excel_templates(tenant: str | None = None):
        """The template catalog. With ``tenant``, also whether that company or group has data for each
        template (``available``) and why not (``reason``), so a workbook of all templates is built from
        the ones that will refresh, and a single one without data is refused before Excel starts."""
        listed = [{"id": t.id, "title": t.title, "sheet": t.sheet, "description": t.description,
                   "first_batch": t.id in templates.FIRST_BATCH} for t in templates.TEMPLATES.values()]
        if tenant is None:
            return {"templates": listed}
        if not _TENANT.match(tenant) or tenant in (".", ".."):
            raise HTTPException(400, "invalid_tenant")
        if tenant not in s.store.tenants() and s.registry.get(tenant) is None:
            return _problem(404, "unknown_tenant", f"{tenant} is not a company or consolidation group on this computer")
        provider = (s.registry.get(tenant) or {}).get("provider") or None
        month = 1 if is_group(tenant) else s.fiscal_start_month(tenant)
        found = templates.availability(s.store, tenant, _last_complete_month(), month, provider)
        for t in listed:
            t["available"], t["reason"] = found[t["id"]]
        return {"tenant_id": tenant, "templates": listed}

    @api.get("/api/v1/excel/powerquery")
    def powerquery(tenant_id: str):
        try:
            return {"key_query": excel.key_parameter_m(s.install_key()),
                    "trial_balance_query": excel.trial_balance_m(tenant_id, port)}
        except ValueError:
            raise HTTPException(400, "invalid_tenant") from None

    # -- QuickBooks login ---------------------------------------------------------

    @api.post("/api/v1/qbo/connect")
    def qbo_connect(body: ConnectQbo):
        if body.environment not in ("production", "sandbox"):
            raise HTTPException(400, "bad_environment")
        if body.mode == "hosted":
            if not (s.settings.qbo_hosted_exchange_url and s.settings.qbo_hosted_client_id):
                raise HTTPException(409, "hosted_exchange_not_configured")
            private, public = new_keypair()
            nonce = s.pending.start("qbo-hosted", private_key=private, environment=body.environment)
            state = make_state(nonce, port, public)
            redirect = qbo_auth.HostedExchanger(s.settings.qbo_hosted_exchange_url,
                                                s.settings.qbo_hosted_client_id, s.http).redirect_uri
            return {"authorize_url": qbo_auth.authorize_url(s.settings.qbo_hosted_client_id, redirect, state)}
        if body.mode == "byo":
            app = s.byo_app()
            redirect = s.settings.qbo_byo_redirect_uri
            if not app or not redirect:
                raise HTTPException(409, "byo_app_not_configured")
            nonce = s.pending.start("qbo-byo", environment=body.environment, redirect_uri=redirect)
            return {"authorize_url": qbo_auth.authorize_url(app["client_id"], redirect, make_state(nonce, port))}
        raise HTTPException(400, "bad_mode")

    def _connected(tokens: qbo_auth.TokenSet, environment: str, mode: str):
        vault = s.vault()
        vault.save(tokens, environment, mode)
        name = ""
        try:
            client = QboClient(tokens.realm_id, vault, s.http, environment=environment, limiter=s.limiter)
            name = client.company_info().get("CompanyName", "")
            vault.save(tokens, environment, mode, name)
        except Exception:  # the login worked; the name is only a label
            pass
        tenant_id = tenant_id_for(tokens.realm_id)
        s.registry.add(tenant_id, "quickbooks", tokens.realm_id, name, environment=environment)
        if s.settings.sync_on_connect:
            s.runner.run_now(tenant_id, "full")
        label = html.escape(name or tokens.realm_id)
        return _page("QuickBooks connected",
                     f"<p>{label} is connected to yoraito-sync. The first sync has started; "
                     f"you can close this tab.</p>")

    @api.get("/oauth/qbo/callback")
    def qbo_byo_callback(state: str = "", code: str = "", realmId: str = "", error: str = ""):
        try:
            pending = s.pending.finish(parse_state(state).nonce, "qbo-byo")
        except (KeyError, ValueError):
            return _page("Login link expired", "<p>Start the connection again from yoraito-sync.</p>", 400)
        if error or not code or not realmId.isdigit():
            return _page("QuickBooks login cancelled", "<p>Nothing was connected.</p>", 400)
        app = s.byo_app()
        if app is None:  # the app's keys were removed after the login started
            return _page("QuickBooks login failed", "<p>No Intuit app keys are saved. An administrator enters "
                         "them in Yoraito Sync's Settings, on the QuickBooks tab (from a source install: "
                         "<code>yoraito-sync qbo set-app</code>); then connect again.</p>", 409)
        exchanger = qbo_auth.DirectExchanger(app["client_id"], app["client_secret"], s.http)
        try:
            tokens = exchanger.exchange_code(code, pending.data["redirect_uri"], realmId)
        except qbo_auth.QboAuthError:
            return _page("QuickBooks login failed", "<p>Intuit refused the login. Check the app's keys and redirect URI.</p>", 502)
        return _connected(tokens, pending.data["environment"], "byo")

    @api.get("/oauth/qbo/hosted")
    def qbo_hosted_return(state: str = "", sealed: str = "", error: str = ""):
        try:
            parsed = parse_state(state)
            pending = s.pending.finish(parsed.nonce, "qbo-hosted")
        except (KeyError, ValueError):
            return _page("Login link expired", "<p>Start the connection again from yoraito-sync.</p>", 400)
        if error or not sealed:
            return _page("QuickBooks login cancelled", "<p>Nothing was connected.</p>", 400)
        try:
            payload = open_sealed(sealed, pending.data["private_key"], aad=parsed.nonce)
        except Exception:
            return _page("QuickBooks login failed", "<p>The login reply could not be read.</p>", 400)
        realm = str(payload.get("realmId", ""))
        if not realm.isdigit():
            return _page("QuickBooks login failed", "<p>No company in the reply.</p>", 400)
        tokens = qbo_auth.TokenSet.from_intuit(payload, realm, time.time())
        return _connected(tokens, pending.data["environment"], "hosted")

    @api.post("/api/v1/qbo/{realm_id}/pull/trial-balance")
    def qbo_pull(realm_id: str, body: PullBody):
        if s.vault().connection(realm_id) is None:
            raise HTTPException(404, "not_connected")
        client = s.qbo_client(realm_id)
        # QuickBooks sends FiscalYearStartMonth as a month name ("April").
        fy_month = company_settings(client).fiscal_year_start_month
        info, created = pull_trial_balance(client, s.store, body.as_of, body.accounting_method, fy_month)
        return {"tenant_id": tenant_id_for(realm_id), "snapshot": info.to_dict(), "created": created}

    # -- sync ----------------------------------------------------------------------

    @api.get("/api/v1/connections")
    def connections():
        return {"connections": [{"tenant_id": t, **{k: v for k, v in info.items()}}
                                for t, info in s.registry.all().items()]}

    def _forget_login(tenant_id: str, entry: dict) -> str:
        """Revoke and delete a removed company's login, unless another connected company shares it.

        "revoked": the provider revoked it and the keychain entry is gone. "forgotten": revoking
        failed (offline, an app no longer set up), but the keychain entry is gone. "shared": another
        company uses the same login, so it stays. "none": nothing to forget (TallyPrime)."""
        provider = entry.get("provider")
        if provider == "tally":
            return "none"
        if provider == "quickbooks":
            vault = s.vault()
            realm_id = entry.get("account_id") or ""
            connection = vault.connection(realm_id)
            if connection is None:
                return "none"
            revoked = False
            try:
                exchanger = vault.exchangers.get(connection.mode)
                if exchanger is not None:
                    exchanger.revoke(connection.refresh_token)
                    revoked = True
            except Exception:  # noqa: BLE001  the keychain entry goes anyway
                revoked = False
            vault.forget(realm_id)
            return "revoked" if revoked else "forgotten"
        auth_id = entry.get("auth_id")
        if not auth_id:
            return "none"
        if any(e.get("provider") == provider and e.get("auth_id") == auth_id
               for t, e in s.registry.all().items() if t != tenant_id):
            return "shared"
        try:
            auth = {"xero": s.xero, "zoho": s.zoho, "sage": s.sage, "netsuite": s.netsuite}[provider]()
        except (KeyError, HTTPException):
            return "forgotten" if _drop_secret(provider, auth_id) else "none"
        try:
            auth.revoke(auth_id)
            return "revoked"
        except Exception:  # noqa: BLE001
            return "forgotten" if _drop_secret(provider, auth_id, auth) else "none"

    def _drop_secret(provider: str, auth_id: str, auth=None) -> bool:
        """Delete a login's keychain entry without the provider (used when revoking failed)."""
        # The auth classes name the entry "<provider>:<auth id>:login"; ask them when they can be built.
        name = auth._entry(auth_id) if auth is not None and hasattr(auth, "_entry") else f"{provider}:{auth_id}:login"
        try:
            if s.secrets.get(name) is None:
                return False
            s.secrets.delete(name)
            return True
        except Exception:  # noqa: BLE001
            return False

    @api.delete("/api/v1/connections/{tenant_id}")
    def remove_company(tenant_id: str, delete_data: bool = False):
        """Remove a company: stop syncing it and forget its login (see ``_forget_login``). Its stored
        books stay on this computer for workbooks and AI clients unless ``delete_data`` is true."""
        if is_group(tenant_id):
            raise HTTPException(400, "groups_are_removed_in_consolidation")
        entry = s.registry.get(tenant_id)
        stored = tenant_id in s.store.tenants()
        if entry is None and not stored:
            raise HTTPException(404, "unknown_company")
        if s.runner.is_running(tenant_id):
            raise HTTPException(409, "sync_running")
        if delete_data and stored:
            in_groups = [g.name or g.group_id for g in consolidation_api.cons.list_groups(s.store)
                         if tenant_id in g.member_ids]
            if in_groups:
                raise HTTPException(409, f"{tenant_id}'s data is used by the consolidation group "
                                         f"{', '.join(in_groups)}. Remove it from the group first, or keep its data.")
        login = "none"
        if entry is not None:
            s.registry.remove(tenant_id)
            s.states.remove(tenant_id)
            login = _forget_login(tenant_id, entry)
        deleted = False
        if delete_data and stored:
            folder = s.store.root / "tenants" / tenant_id  # tenant ids are checked by is_group/registry/store
            if folder.parent == s.store.root / "tenants" and folder.is_dir():
                shutil.rmtree(folder)
                deleted = True
            s.excel_online.remove(tenant_id)
            s.sheet_targets.remove(tenant_id)
        return {"tenant_id": tenant_id, "disconnected": entry is not None, "login": login,
                "data_deleted": deleted}

    def _start_sync(tenant_id: str, mode: str):
        if mode not in ("auto", "full"):
            raise HTTPException(400, "bad_mode")
        if is_group(tenant_id):
            raise HTTPException(400, "groups_are_not_synced")  # consolidate the group instead
        if s.registry.get(tenant_id) is None:
            raise HTTPException(404, "not_connected")
        if not s.runner.run_now(tenant_id, mode):
            raise HTTPException(409, "sync_already_running")
        return JSONResponse({"started": True, "tenant_id": tenant_id, "mode": mode}, status_code=202)

    @api.post("/api/v1/connections/{tenant_id}/sync")
    def connection_sync(tenant_id: str, body: SyncBody):
        return _start_sync(tenant_id, body.mode)

    @api.post("/api/v1/qbo/{realm_id}/sync")
    def qbo_sync(realm_id: str, body: SyncBody):
        return _start_sync(tenant_id_for(realm_id), body.mode)

    @api.get("/api/v1/sync/status")
    def sync_status():
        companies = []
        for tenant_id, info in s.registry.all().items():
            state = s.states.load(tenant_id)
            last = s.sync_log.entries(tenant_id, limit=1)
            companies.append({
                "tenant_id": tenant_id,
                "provider": info.get("provider", ""),
                "account_id": info.get("account_id", ""),
                "company_name": info.get("company_name", ""),
                "running": s.runner.is_running(tenant_id),
                "history_start": state.history_start if state else None,
                "last_sync": last[0] if last else None,
            })
        return {"interval_minutes": s.settings.sync_interval_minutes, "companies": companies}

    @api.get("/api/v1/sync/log")
    def sync_log(tenant_id: str | None = None, realm_id: str | None = None, limit: int = 50):
        tenant = tenant_id or (tenant_id_for(realm_id) if realm_id else None)
        return {"entries": s.sync_log.entries(tenant, max(1, min(limit, 500)))}

    # -- settings ---------------------------------------------------------------------

    @api.post("/api/v1/settings/reload")
    def settings_reload():
        """Read settings.json again, after the window's Settings dialog saved it. Nothing in the request
        sets a value: settings.json is the only way in, so widening tally_allowed_hosts still takes an
        edit on this computer (see tally_host.py)."""
        try:
            restart = s.reload_settings()
        except SettingsError as exc:
            return _problem(409, "bad_settings", str(exc))
        return {"reloaded": True, "restart_needed": restart}

    # -- Xero ----------------------------------------------------------------------

    # Xero allows http redirects to localhost (and nothing else that is not https).
    xero_redirect = f"http://localhost:{port}/oauth/xero/callback"

    @api.post("/api/v1/xero/connect")
    def xero_connect():
        auth = s.xero()
        if s.hosted_service() is not None:
            nonce = s.pending.start("xero", verifier="")
            return {"authorize_url": hosted.xero_authorize_url(auth.client_id, xero_redirect,
                                                                make_state(nonce, port), xero_auth.SCOPES)}
        verifier, challenge = pkce_pair()
        nonce = s.pending.start("xero", verifier=verifier)
        return {"authorize_url": xero_auth.authorize_url(s.settings.xero_client_id, xero_redirect,
                                                          make_state(nonce, port), challenge)}

    @api.get("/oauth/xero/callback")
    def xero_callback(state: str = "", code: str = "", error: str = ""):
        try:
            pending = s.pending.finish(parse_state(state).nonce, "xero")
        except (KeyError, ValueError):
            return _page("Login link expired", "<p>Start the connection again from yoraito-sync.</p>", 400)
        if error or not code:
            return _page("Xero login cancelled", "<p>Nothing was connected.</p>", 400)
        try:
            login = s.xero().exchange_code(code, pending.data["verifier"], xero_redirect)
            # Only the organisations ticked in this login (core: authEventId), not every one the
            # Xero user ever connected, which a reconnect would otherwise add and fully re-sync again.
            organisations = s.xero().connections(login.auth_id, login.auth_event_id or None)
        except xero_auth.XeroAuthError as exc:
            return _page("Xero login failed", f"<p>{html.escape(str(exc))}</p>", 502)
        if not organisations:
            return _page("No organisation chosen", "<p>Xero did not share any organisation. Connect again and "
                         "tick at least one.</p>", 400)
        names = []
        for org in organisations:
            tenant_id = f"xero-{org['tenantId']}"
            s.registry.add(tenant_id, "xero", org["tenantId"], org.get("tenantName") or "",
                           auth_id=login.auth_id)
            names.append(html.escape(org.get("tenantName") or org["tenantId"]))
            if s.settings.sync_on_connect:
                s.runner.run_now(tenant_id, "full")
        listed = "".join(f"<li>{n}</li>" for n in names)
        return _page("Xero connected", f"<p>Connected to yoraito-sync:</p><ul>{listed}</ul>"
                     "<p>The first sync has started; you can close this tab.</p>")

    # -- Zoho Books --------------------------------------------------------------

    # Zoho takes a localhost redirect. Turn on "Multi DC" for the client in Zoho's
    # API console so users in other data centres (EU, India, ...) can sign in.
    zoho_redirect = f"http://localhost:{port}/oauth/zoho/callback"

    def zoho_organizations(login: zoho_auth.ZohoLogin) -> list[dict]:
        """Every Zoho Books organisation this login reaches."""
        response = s.http.get(f"{login.api_domain}/books/v3/organizations", timeout=60.0, headers={
            "Authorization": f"Zoho-oauthtoken {s.zoho().access_token(login.auth_id)}", "Accept": "application/json"})
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status_code != 200 or body.get("code", 0) != 0:
            raise ZohoError(response.status_code, str(body.get("message") or "")[:200], body.get("code"))
        return [o for o in body.get("organizations") or [] if o.get("organization_id")]

    @api.post("/api/v1/zoho/connect")
    def zoho_connect():
        auth = s.zoho()
        nonce = s.pending.start("zoho")
        return {"authorize_url": zoho_auth.authorize_url(auth.client_id, zoho_redirect, make_state(nonce, port))}

    @api.get("/oauth/zoho/callback")
    def zoho_callback(state: str = "", code: str = "", error: str = "",
                      accounts_server: str = Query("", alias="accounts-server")):
        try:
            s.pending.finish(parse_state(state).nonce, "zoho")
        except (KeyError, ValueError):
            return _page("Login link expired", "<p>Start the connection again from yoraito-sync.</p>", 400)
        if error or not code:
            return _page("Zoho login cancelled", "<p>Nothing was connected.</p>", 400)
        try:
            login = s.zoho().exchange_code(code, zoho_redirect, accounts_server or None)
            organizations = zoho_organizations(login)
        except (zoho_auth.ZohoAuthError, ZohoError) as exc:
            return _page("Zoho login failed", f"<p>{html.escape(str(exc))}</p>", 502)
        if not organizations:
            s.zoho().revoke(login.auth_id)
            return _page("No organisation found", "<p>This Zoho login has no Zoho Books organisation.</p>", 400)
        replaced, names = set(), []
        for org in organizations:
            org_id = str(org["organization_id"])
            tenant_id = f"zoho-{org_id}"
            earlier = (s.registry.get(tenant_id) or {}).get("auth_id")
            if earlier and earlier != login.auth_id:
                replaced.add(earlier)
            s.registry.add(tenant_id, "zoho", org_id, org.get("name") or "", auth_id=login.auth_id,
                           api_domain=login.api_domain)
            names.append(html.escape(org.get("name") or org_id))
            if s.settings.sync_on_connect:
                s.runner.run_now(tenant_id, "full")
        # Revoke logins no company uses any more: Zoho keeps 20 refresh tokens per user.
        in_use = {e.get("auth_id") for e in s.registry.all().values() if e.get("provider") == "zoho"}
        for earlier in replaced - in_use:
            s.zoho().revoke(earlier)
        listed = "".join(f"<li>{n}</li>" for n in names)
        return _page("Zoho Books connected", f"<p>Connected to yoraito-sync:</p><ul>{listed}</ul>"
                     "<p>The first sync has started; you can close this tab.</p>")

    # -- TallyPrime ---------------------------------------------------------------

    # No login: TallyPrime answers XML over HTTP on the PC it runs on. The host must pass the
    # rule in tally_host.py (this computer or the private network, or tally_allowed_hosts).

    def _tally_failure(exc: Exception) -> JSONResponse:
        if isinstance(exc, tally_host.TallyHostError):
            return _problem(exc.status, exc.code, str(exc))
        if isinstance(exc, TallyCompanyNotOpen):
            return _problem(409, "tally_company_not_open", str(exc))
        if isinstance(exc, TallyUnavailable):
            return _problem(502, "tally_unavailable", str(exc))
        if isinstance(exc, TallyError):
            return _problem(502, "tally_bad_response", str(exc))
        return _problem(400, "bad_tally_settings", str(exc))  # TallyClient's checks on name, host and port

    @api.get("/api/v1/tally/companies")
    def tally_companies(host: str = "localhost", port: int = Query(9000, ge=1, le=65535)):
        """The companies open in TallyPrime at ``host``:``port``, and which are connected already."""
        try:
            # Listing companies names none, but the client wants one; this is never sent.
            found = s.tally_client("(list)", host, port).companies()
        except (tally_host.TallyHostError, TallyError, ValueError) as exc:
            return _tally_failure(exc)
        companies = []
        for company in found:
            name, guid = name_of(company), text(company, "GUID") or None
            if not name:
                continue
            tenant_id = tally_tenant_id_for(company_key(name, guid))
            books_from = parse_date(text(company, "BOOKSFROM"))
            companies.append({"name": name, "tenant_id": tenant_id, "connected": s.registry.get(tenant_id) is not None,
                              "books_from": books_from.isoformat() if books_from else None})
        return {"host": host, "port": port, "companies": companies}

    @api.post("/api/v1/tally/connect")
    def tally_connect(body: ConnectTally):
        try:
            connector = TallyConnector(s.tally_client(body.company, body.host, body.port))
            company = connector.company()  # stops here unless TallyPrime answers with the company open
            tenant_id = connector.tenant_id
        except (tally_host.TallyHostError, TallyError, ValueError) as exc:
            return _tally_failure(exc)
        s.registry.add(tenant_id, "tally", connector.account_id, company["name"], host=body.host.strip(),
                       port=body.port)
        started = bool(s.settings.sync_on_connect and s.runner.run_now(tenant_id, "full"))
        return {"tenant_id": tenant_id, "company_name": company["name"], "sync_started": started,
                "notes": list(connector.notes)}

    # -- NetSuite ----------------------------------------------------------------

    # NetSuite refuses http:// redirect URIs, so the login comes back through an https relay page
    # (relay/netsuite.html, at netsuite_redirect_uri) that forwards it here. PKCE keeps a
    # forwarded code useless without the verifier, which never leaves this daemon.

    @api.post("/api/v1/netsuite/connect")
    def netsuite_connect(body: ConnectNetSuite):
        auth = s.netsuite()
        redirect = s.settings.netsuite_redirect_uri
        if not redirect:
            raise HTTPException(409, "netsuite_redirect_not_configured")
        try:
            netsuite_auth.check_redirect_uri(redirect)
        except netsuite_auth.NetSuiteAuthError:
            raise HTTPException(409, "bad_netsuite_redirect_uri") from None
        try:
            account = netsuite_auth.normalize_account_id(body.account_id)
        except netsuite_auth.NetSuiteAuthError:
            raise HTTPException(400, "bad_netsuite_account") from None
        verifier, challenge = pkce_pair()
        nonce = s.pending.start("netsuite", verifier=verifier, account_id=account, redirect_uri=redirect)
        return {"authorize_url": netsuite_auth.authorize_url(account, auth.client_id, redirect,
                                                             make_state(nonce, port), challenge)}

    @api.get("/oauth/netsuite/callback")
    def netsuite_callback(state: str = "", code: str = "", company: str = "", error: str = ""):
        try:
            pending = s.pending.finish(parse_state(state).nonce, "netsuite")
        except (KeyError, ValueError):
            return _page("Login link expired", "<p>Start the connection again from yoraito-sync.</p>", 400)
        if error or not code:
            return _page("NetSuite login cancelled", "<p>Nothing was connected.</p>", 400)
        account = pending.data["account_id"]
        try:
            auth = s.netsuite()
        except HTTPException:  # the integration record's keys were removed after the login started
            return _page("NetSuite login failed", "<p>No NetSuite integration record is saved. An administrator "
                         "enters its client ID in Yoraito Sync's Settings, on the NetSuite tab (from a source install: "
                         "<code>yoraito-sync netsuite set-app</code>); then connect again.</p>", 409)
        try:
            auth.exchange_code(account, code, pending.data["verifier"], pending.data["redirect_uri"],
                               company=company or None)
            # One tenant per active subsidiary with OneWorld, else one for the whole account.
            tenants = netsuite_connections(NetSuiteClient(account, auth, s.http, limiter=s.netsuite_limiter))
        except (netsuite_auth.NetSuiteAuthError, NetSuiteError) as exc:
            return _page("NetSuite login failed", f"<p>{html.escape(str(exc))}</p>", 502)
        names = []
        for tenant in tenants:
            label = tenant.get("name") or f"NetSuite {account}"
            extra = {"subsidiary_id": tenant["subsidiary_id"]} if tenant.get("subsidiary_id") else {}
            # Tokens are kept per account, so the account is the login every subsidiary uses.
            s.registry.add(tenant["tenant_id"], "netsuite", account, label, auth_id=account, **extra)
            names.append(html.escape(label))
            if s.settings.sync_on_connect:
                s.runner.run_now(tenant["tenant_id"], "full")
        listed = "".join(f"<li>{n}</li>" for n in names)
        return _page("NetSuite connected", f"<p>Connected to yoraito-sync:</p><ul>{listed}</ul>"
                     "<p>The first sync has started; you can close this tab.</p>")

    # -- Sage Accounting ------------------------------------------------------------

    # Sage's own sample apps register http://localhost callbacks in Sage Developer Self Service,
    # so the login comes straight back here, like Xero's and Zoho's.
    sage_redirect = f"http://localhost:{port}/oauth/sage/callback"

    @api.post("/api/v1/sage/connect")
    def sage_connect():
        auth = s.sage()
        verifier, challenge = pkce_pair()  # extra protection; Sage still wants the client secret
        nonce = s.pending.start("sage", verifier=verifier)
        return {"authorize_url": sage_auth.authorize_url(auth.client_id, sage_redirect, make_state(nonce, port),
                                                         code_challenge=challenge)}

    @api.get("/oauth/sage/callback")
    def sage_callback(state: str = "", code: str = "", country: str = "", error: str = ""):
        try:
            pending = s.pending.finish(parse_state(state).nonce, "sage")
        except (KeyError, ValueError):
            return _page("Login link expired", "<p>Start the connection again from yoraito-sync.</p>", 400)
        if error or not code:
            return _page("Sage login cancelled", "<p>Nothing was connected.</p>", 400)
        try:
            auth = s.sage()
        except HTTPException:
            return _page("Sage login failed", "<p>No Sage app is saved. An administrator enters its client ID and "
                         "secret in Yoraito Sync's Settings, on the Sage tab (from a source install: "
                         "<code>yoraito-sync sage set-app</code>); then connect again.</p>", 409)
        try:
            # Sage's code is good for 60 seconds: swap it first.
            login = auth.exchange_code(code, sage_redirect, verifier=pending.data["verifier"], country=country or None)
            found = sage_businesses(auth, login.auth_id, s.http, limiter=s.sage_limiter)
        except (sage_auth.SageAuthError, SageError) as exc:
            return _page("Sage login failed", f"<p>{html.escape(str(exc))}</p>", 502)
        found = [b for b in found if b.get("id")]
        in_use = {e.get("auth_id") for e in s.registry.all().values() if e.get("provider") == "sage"}
        if not found:
            # The login is kept per Sage user: revoke it only if no business connected earlier uses it.
            if login.auth_id not in in_use:
                auth.revoke(login.auth_id)
            return _page("No business found", "<p>This Sage login reaches no active business.</p>", 400)
        replaced, names = set(), []
        for business in found:
            business_id = str(business["id"])
            tenant_id = sage_tenant_id_for(business_id)
            earlier = (s.registry.get(tenant_id) or {}).get("auth_id")
            if earlier and earlier != login.auth_id:
                replaced.add(earlier)
            s.registry.add(tenant_id, "sage", business_id, business.get("displayed_as") or "", auth_id=login.auth_id)
            names.append(html.escape(business.get("displayed_as") or business_id))
            if s.settings.sync_on_connect:
                s.runner.run_now(tenant_id, "full")
        # Revoke logins no business uses any more.
        in_use = {e.get("auth_id") for e in s.registry.all().values() if e.get("provider") == "sage"}
        for earlier in replaced - in_use:
            auth.revoke(earlier)
        listed = "".join(f"<li>{n}</li>" for n in names)
        return _page("Sage Accounting connected", f"<p>Connected to yoraito-sync:</p><ul>{listed}</ul>"
                     "<p>The first sync has started; you can close this tab.</p>")

    # -- Google Sheets ------------------------------------------------------------

    google_redirect = f"http://127.0.0.1:{port}/oauth/google/callback"

    @api.post("/api/v1/google/connect")
    def google_connect():
        auth = s.google()
        if isinstance(auth, hosted.HostedGoogleAuth):
            private, public = new_keypair()
            nonce = s.pending.start("google-hosted", private_key=private)
            state = make_state(nonce, port, public)
            redirect = f"{auth.service.base_url}/oauth/callback/google"
            return {"authorize_url": sheets.authorize_url(auth.client_id, redirect, state)}
        verifier, challenge = pkce_pair()
        nonce = s.pending.start("google", verifier=verifier)
        return {"authorize_url": sheets.authorize_url(s.settings.google_client_id, google_redirect,
                                                      make_state(nonce, port), challenge)}

    @api.get("/oauth/google/callback")
    def google_callback(state: str = "", code: str = "", error: str = ""):
        try:
            pending = s.pending.finish(parse_state(state).nonce, "google")
        except (KeyError, ValueError):
            return _page("Login link expired", "<p>Start the connection again from yoraito-sync.</p>", 400)
        if error or not code:
            return _page("Google login cancelled", "<p>Nothing was connected.</p>", 400)
        try:
            s.google().exchange_code(code, pending.data["verifier"], google_redirect)
        except sheets.GoogleError as exc:
            return _page("Google login failed", f"<p>{html.escape(str(exc))}</p>", 502)
        return _page("Google connected", "<p>yoraito-sync can now create and update its own sheets. You can close this tab.</p>")

    @api.post("/api/v1/tenants/{tenant_id}/sheets/push")
    def sheets_push(tenant_id: str, body: PushBody):
        try:
            info, table = s.store.read(tenant_id, "trial_balance")
        except (KeyError, ValueError):
            raise HTTPException(404, "no_trial_balance") from None
        # The sheet named in the request, else the one chosen with Google Picker, else a new one.
        chosen = s.sheet_targets.get(tenant_id).get("spreadsheet_id")
        target = body.spreadsheet_id or chosen
        if target and not sheets.SPREADSHEET_ID.match(target):
            raise HTTPException(400, "bad_spreadsheet_id")
        client = sheets.SheetsClient(s.http, s.google().access_token)
        rows = table.to_pylist()
        # The system the rows came from ("consolidation" for a group), else the connection's.
        source = (rows[0].get("source_system") if rows else "") or (s.registry.get(tenant_id) or {}).get("provider", "")
        try:
            return sheets.push_trial_balance(
                client, rows, tenant_id=tenant_id, snapshot_id=info.snapshot_id,
                as_of=info.params.get("as_of", ""), currency=rows[0]["currency"] if rows else "",
                drill_base=s.settings.base_url, spreadsheet_id=target, company_name=s.company_name(tenant_id),
                source_system=source,
            )
        except sheets.GoogleError as exc:
            if target and target == chosen and not body.spreadsheet_id:
                raise HTTPException(502, f"{exc}. This is the spreadsheet chosen for the company; choose "
                                         "another with Choose spreadsheet... in the Yoraito Sync window (from a "
                                         "source install: `yoraito-sync sheets pick`).") from None
            raise HTTPException(502, str(exc)) from None

    # -- Google Picker: choose an existing sheet ------------------------------------------

    def _picker_problem() -> tuple[str, str] | None:
        """What stops the Picker page from working: (error code, what to do), or None."""
        if not s.settings.google_client_id:
            return "google_client_not_configured", ("Google is not set up. An administrator enters the Google "
                                                    "client ID and secret in Yoraito Sync's Settings, on the Google "
                                                    "tab (google_client_id and google_client_secret in settings.json).")
        if not (s.settings.google_api_key and s.settings.google_app_id):
            return "google_picker_not_configured", ("An administrator enters the Google API key and app ID (the "
                                                    "Cloud project number) in Yoraito Sync's Settings, on the Google "
                                                    "tab (google_api_key and google_app_id in settings.json); the "
                                                    "setup guide shows where they come from.")
        if not s.google().connected():
            return "google_not_connected", ("Connect Google first: click Connect Google in the Yoraito Sync window "
                                            "(from a source install: yoraito-sync google connect).")
        return None

    @api.get("/sheets/pick")
    def sheets_pick(tenant: str = ""):
        if not _TENANT.match(tenant) or tenant in (".", ".."):
            return _page("Unknown company", "<p>Open this page with <b>Choose spreadsheet...</b> in the Yoraito "
                         "Sync window (from a source install: <code>yoraito-sync sheets pick --tenant ID</code>)."
                         "</p>", 404)
        problem = _picker_problem()
        if problem:
            return _page("Google Picker is not ready", f"<p>{html.escape(problem[1])}</p>", 409)
        return HTMLResponse(sheets.picker_page(tenant, s.company_name(tenant)), headers={
            "Content-Security-Policy": sheets.PICKER_CSP,
            # Google checks an API key's website restriction against the Referer: send the origin, no path.
            "Referrer-Policy": "strict-origin",
        })

    @api.get("/sheets/pick.js")
    def sheets_pick_js():
        return Response(sheets.PICKER_JS, media_type="text/javascript")

    @api.post("/api/v1/google/picker-token")
    def google_picker_token():
        """The page's way to the Picker's settings and a current access token, on this origin only."""
        problem = _picker_problem()
        if problem:
            raise HTTPException(409, problem[0])
        try:
            token = s.google().access_token()
        except sheets.GoogleError as exc:
            raise HTTPException(502, str(exc)) from None
        return {"access_token": token, "developer_key": s.settings.google_api_key, "app_id": s.settings.google_app_id}

    @api.get("/api/v1/tenants/{tenant_id}/sheets/target")
    def sheets_target(tenant_id: str):
        return {"tenant_id": tenant_id, "spreadsheet_id": None, **s.sheet_targets.get(tenant_id)}

    @api.post("/api/v1/tenants/{tenant_id}/sheets/target")
    def sheets_target_set(tenant_id: str, body: SheetTargetBody):
        if not _TENANT.match(tenant_id) or tenant_id in (".", ".."):
            raise HTTPException(400, "invalid_tenant")
        if not sheets.SPREADSHEET_ID.match(body.spreadsheet_id):
            raise HTTPException(400, "bad_spreadsheet_id")
        # Open it now: if picking did not give this app access, say so here, not at the next push.
        try:
            meta = sheets.SheetsClient(s.http, s.google().access_token).get(body.spreadsheet_id)
        except sheets.GoogleError as exc:
            raise HTTPException(502, f"yoraito-sync cannot open that spreadsheet ({exc})") from None
        record = {
            "spreadsheet_id": body.spreadsheet_id,
            "title": (meta.get("properties") or {}).get("title", ""),
            "url": meta.get("spreadsheetUrl") or f"https://docs.google.com/spreadsheets/d/{body.spreadsheet_id}/edit",
            "chosen_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        s.sheet_targets.put(tenant_id, record)
        return {"tenant_id": tenant_id, **record}

    @api.delete("/api/v1/tenants/{tenant_id}/sheets/target")
    def sheets_target_clear(tenant_id: str):
        s.sheet_targets.remove(tenant_id)
        return {"tenant_id": tenant_id, "spreadsheet_id": None}

    # -- Microsoft: Excel for the web ------------------------------------------------------

    # Microsoft ignores the port of a localhost redirect URI when matching it, so the app
    # registration lists http://localhost/oauth/microsoft/callback once for every port.
    microsoft_redirect = f"http://localhost:{port}/oauth/microsoft/callback"

    @api.post("/api/v1/microsoft/connect")
    def microsoft_connect():
        auth = s.microsoft()
        if isinstance(auth, hosted.HostedMicrosoftAuth):
            private, public = new_keypair()
            nonce = s.pending.start("microsoft-hosted", private_key=private)
            state = make_state(nonce, port, public)
            redirect = f"{auth.service.base_url}/oauth/callback/microsoft"
            return {"authorize_url": graph.authorize_url(auth.client_id, auth.tenant, redirect, state)}
        verifier, challenge = pkce_pair()
        nonce = s.pending.start("microsoft", verifier=verifier)
        return {"authorize_url": graph.authorize_url(auth.client_id, auth.tenant, microsoft_redirect,
                                                     make_state(nonce, port), challenge)}

    @api.get("/oauth/microsoft/callback")
    def microsoft_callback(state: str = "", code: str = "", error: str = "", error_description: str = ""):
        try:
            pending = s.pending.finish(parse_state(state).nonce, "microsoft")
        except (KeyError, ValueError):
            return _page("Login link expired", "<p>Start the connection again from yoraito-sync.</p>", 400)
        if error == "access_denied" or (not error and not code):
            return _page("Microsoft login cancelled", "<p>Nothing was connected.</p>", 400)
        if error:
            reason = (error_description.splitlines() or [""])[0][:300]
            return _page("Microsoft login failed", f"<p>{html.escape(error)}: {html.escape(reason)}</p>", 400)
        try:
            account = s.microsoft().exchange_code(code, pending.data["verifier"], microsoft_redirect)
        except graph.MicrosoftError as exc:
            return _page("Microsoft login failed", f"<p>{html.escape(str(exc))}</p>", 502)
        who = f" as {html.escape(account)}" if account else ""
        return _page("Microsoft connected", f"<p>Signed in{who}. yoraito-sync can now write its workbooks to "
                     "OneDrive for Excel for the web. You can close this tab.</p>")

    @api.get("/oauth/hosted")
    def hosted_return(provider: str = "", state: str = "", sealed: str = "", error: str = ""):
        """Return from the Yoraito auth service after a hosted Google or Microsoft sign-in."""
        try:
            parsed = parse_state(state)
            pending = s.pending.finish(parsed.nonce, f"{provider}-hosted")
        except (KeyError, ValueError):
            return _page("Login link expired", "<p>Start the connection again from yoraito-sync.</p>", 400)
        if error or not sealed:
            return _page("Login cancelled", "<p>Nothing was connected.</p>", 400)
        try:
            payload = open_sealed(sealed, pending.data["private_key"], aad=parsed.nonce)
        except Exception:
            return _page("Login failed", "<p>The login reply could not be read.</p>", 400)
        try:
            if provider == "google":
                s.google().store_token_payload(payload)
                return _page("Google connected", "<p>yoraito-sync can now create and update its own sheets. You can close this tab.</p>")
            if provider == "microsoft":
                account = s.microsoft().store_token_payload(payload)
                who = f" as {html.escape(account)}" if account else ""
                return _page("Microsoft connected", f"<p>Signed in{who}. yoraito-sync can now write its workbooks to OneDrive for Excel for the web. You can close this tab.</p>")
        except (sheets.GoogleError, graph.MicrosoftError) as exc:
            return _page("Login failed", f"<p>{html.escape(str(exc))}</p>", 502)
        return _page("Login failed", "<p>Unknown provider.</p>", 400)

    def _excel_online_push(tenant_id: str, template_ids: list[str]) -> dict:
        record = s.excel_online.get(tenant_id)
        result = {"started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tables": template_ids}
        try:
            client = graph.GraphClient(s.http, s.microsoft().access_token)
            sheet_data = graph.template_sheets(s.store, tenant_id, template_ids, through=_last_complete_month(),
                                               fiscal_start_month=s.fiscal_start_month(tenant_id))
            name = graph.workbook_name(tenant_id, s.company_name(tenant_id))
            result.update(ok=True, **graph.push_workbook(client, sheet_data, workbook=name, state=record,
                                                         pushed_at=graph.utc_stamp()))
        except (graph.MicrosoftError, httpx.HTTPError) as exc:
            result.update(ok=False, error=str(exc) or type(exc).__name__)
        except Exception as exc:  # recorded for the status route; the thread has nobody else to tell
            result.update(ok=False, error=f"{type(exc).__name__}: {exc}")
        result["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        record["last_push"] = result
        s.excel_online.put(tenant_id, record)
        return result

    @api.post("/api/v1/tenants/{tenant_id}/excel-online/push")
    def excel_online_push(tenant_id: str, body: ExcelOnlinePushBody):
        try:
            template_ids = graph.pick_templates(body.tables, tenant_id)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        try:
            s.store.read(tenant_id, "trial_balance")
        except (KeyError, ValueError):
            raise HTTPException(404, "no_trial_balance") from None
        if not s.microsoft().connected():
            raise HTTPException(409, "microsoft_not_connected")
        outcome: dict = {}
        started = s.excel_pushes.run(tenant_id, lambda: outcome.update(_excel_online_push(tenant_id, template_ids)),
                                     wait=body.wait)
        if not started:
            raise HTTPException(409, "push_already_running")
        if not body.wait:
            return JSONResponse({"started": True, "tenant_id": tenant_id, "tables": template_ids}, status_code=202)
        if not outcome.get("ok"):
            raise HTTPException(502, outcome.get("error") or "push_failed")
        return outcome

    @api.get("/api/v1/tenants/{tenant_id}/excel-online/status")
    def excel_online_status(tenant_id: str):
        try:
            auth = s.microsoft()
            configured = True
        except HTTPException:
            configured, auth = False, None
        record = s.excel_online.get(tenant_id)
        return {
            "tenant_id": tenant_id,
            "running": s.excel_pushes.is_running(tenant_id),
            "microsoft": {"configured": configured, "connected": bool(auth and auth.connected()),
                          "account": auth.account() if auth else ""},
            "workbook": {"name": record.get("name"), "url": record.get("url")} if record.get("item_id") else None,
            "last_push": record.get("last_push"),
        }

    # -- browser pages --------------------------------------------------------------

    @api.post("/api/v1/session-code")
    def session_code(body: SessionCodeBody | None = None):
        """A one-time link that signs the browser in to the daemon's pages, then opens ``next``."""
        target = body.next if body else "/"
        if not _NEXT_PATH.match(target):
            raise HTTPException(400, "bad_next")
        code = secrets.token_urlsafe(24)
        with s.lock:
            now = time.monotonic()
            for c in [c for c, (t, _) in s.session_codes.items() if now - t > SESSION_CODE_SECONDS]:
                del s.session_codes[c]
            s.session_codes[code] = (now, target)
        return {"url": f"{s.settings.base_url}{SESSION_PATH}?code={code}"}

    @api.get(SESSION_PATH)
    def session(code: str = ""):
        with s.lock:
            issued, target = s.session_codes.pop(code, (None, "/"))
        if issued is None or time.monotonic() - issued > SESSION_CODE_SECONDS:
            return _page("Link expired", "<p>This link works once and for two minutes. To get a new one, choose "
                         "<b>Open dashboard</b> in the menu of the Yoraito Sync tray icon, or click <b>Choose "
                         "spreadsheet...</b> in the window again (from a source install: <code>yoraito-sync open"
                         "</code>).</p>", 400)
        response = RedirectResponse(target, status_code=303)
        response.set_cookie(installkey.SESSION_COOKIE, installkey.browser_session_token(s.install_key()),
                            httponly=True, samesite="lax", path="/")
        return response

    @api.get("/")
    def home():
        tenants = s.store.tenants()
        items = "".join(
            f"<li>{html.escape(t)}</li>" for t in tenants if not is_group(t)
        ) or "<li>No data yet.</li>"
        groups = "".join(f"<li>{html.escape(t)}</li>" for t in tenants if is_group(t))
        body = f"<p>Companies with data:</p><ul>{items}</ul>"
        if groups:
            body += f"<p>Consolidation groups:</p><ul>{groups}</ul>"
        return _page("yoraito-sync", body)

    @api.get("/drill/tb/{tenant_id}/{snapshot_id}/{account_id}")
    def drill(tenant_id: str, snapshot_id: str, account_id: str):
        try:
            info, table = s.store.read(tenant_id, "trial_balance", snapshot_id)
        except (KeyError, ValueError):
            return _page("Not found", "<p>That snapshot is not on this computer.</p>", 404)
        row = next((r for r in table.to_pylist() if r["account_id"] == account_id), None)
        if row is None:
            return _page("Not found", "<p>That account is not in this snapshot.</p>", 404)
        latest = s.store.latest(tenant_id, "trial_balance")
        cells = [
            ("Account", f"{row.get('account_code') or ''} {row['account_name']}".strip()),
            ("Type", row.get("account_type") or ""),
            ("Debit", f"{row['debit']:,.2f}"),
            ("Credit", f"{row['credit']:,.2f}"),
            ("As of", str(row["as_of"])),
            ("Snapshot", info.snapshot_id + ("" if latest and latest.snapshot_id == info.snapshot_id else " (not the latest)")),
            ("Pulled", info.created_at),
            ("Source", row["source_ref"]),
        ]
        table_html = "".join(f"<tr><th style='text-align:left;padding-right:1rem'>{html.escape(k)}</th>"
                             f"<td>{html.escape(v)}</td></tr>" for k, v in cells)
        return _page(row["account_name"], f"<table>{table_html}</table>")

    @api.exception_handler(qbo_auth.QboAuthError)
    async def auth_error(request: Request, exc: qbo_auth.QboAuthError):
        return JSONResponse({"error": "quickbooks_auth", "detail": str(exc)}, status_code=401)

    ai_api.register(api, s)
    consolidation_api.register(api, s)

    return LocalGuard(api, port=port, install_key=s.install_key,
                      open_paths=("/api/health", SESSION_PATH), open_prefixes=("/oauth/",))


def serve(settings: Settings, secrets: SecretStore) -> None:
    """Run the daemon on 127.0.0.1 until the process ends: ``yoraito-sync serve`` and the window."""
    import uvicorn

    services = Services(settings=settings, secrets=secrets, store=SnapshotStore(storage_root()),
                        http=httpx.Client(timeout=130.0))
    services.install_key()
    services.runner.start_schedule()
    # Access logs off: OAuth callback query strings carry codes and sealed tokens.
    uvicorn.run(create_app(services), host="127.0.0.1", port=settings.port, access_log=False)
