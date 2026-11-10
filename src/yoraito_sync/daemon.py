"""The yoraito-sync daemon: a FastAPI app on 127.0.0.1.

Every route except the health probe, the OAuth callbacks and the session
hand-off needs the per-install key (``X-Yoraito-Key``) or the browser session
cookie; see :mod:`yoraito_core.localapi`.
"""

from __future__ import annotations

import html
import json
import secrets
import threading
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel

from yoraito_core import installkey
from yoraito_core.connectors.quickbooks import auth as qbo_auth
from yoraito_core.connectors.base import Connector
from yoraito_core.connectors.quickbooks.client import QboClient
from yoraito_core.connectors.quickbooks.connector import QuickBooksConnector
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

from . import APP, __version__, ai_api, analysis_tables, excel, report_tables, sheets, templates
from .settings import Settings
from .sync_loop import ConnectionRegistry, SyncLog, SyncRunner, SyncStateStore

BYO_APP_ENTRY = "qbo:byo-app"
ZOHO_APP_ENTRY = "zoho:app"  # {"client_id", "client_secret"}, set by `yoraito-sync zoho set-app`
SESSION_PATH = "/session"


@dataclass
class Services:
    settings: Settings
    secrets: SecretStore
    store: SnapshotStore
    http: httpx.Client
    pending: PendingLogins = field(default_factory=PendingLogins)
    session_codes: dict[str, float] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)
    registry: ConnectionRegistry | None = None
    states: SyncStateStore | None = None
    sync_log: SyncLog | None = None
    runner: SyncRunner | None = None
    # One limiter for every QuickBooks call the daemon makes, so a background
    # sync and an API request together stay under Intuit's per-company limits.
    limiter: RateLimiter = field(default_factory=RateLimiter)
    # Xero allows 60 calls a minute per organisation.
    xero_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(per_minute=55, per_second=5))
    # Zoho allows 100 calls a minute per organisation.
    zoho_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(per_minute=90, per_second=5))
    _vault: qbo_auth.TokenVault | None = None
    _xero: xero_auth.XeroAuth | None = None
    _zoho: zoho_auth.ZohoAuth | None = None

    def __post_init__(self) -> None:
        home = app_dir(APP)
        self.registry = self.registry or ConnectionRegistry(home / "connections.json")
        self.states = self.states or SyncStateStore(home)
        self.sync_log = self.sync_log or SyncLog(home / "sync_log.jsonl")
        self.runner = self.runner or SyncRunner(self.connector, self.store, self.states, self.sync_log,
                                                self.registry, self.settings.sync_interval_minutes,
                                                {"xero": self.settings.xero_sync_interval_minutes,
                                                 "zoho": self.settings.zoho_sync_interval_minutes})

    def install_key(self) -> str:
        return installkey.load_or_create(self.secrets, APP)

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
        raise KeyError(f"no connector for {entry['provider']}")

    def xero(self) -> xero_auth.XeroAuth:
        """One Xero token store for the daemon's life, like the QuickBooks vault."""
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
        """One Zoho token store for the daemon's life. The client secret stays in the keychain."""
        app = self.zoho_app()
        if not app:
            raise HTTPException(409, "zoho_app_not_configured")
        with self.lock:
            if self._zoho is None or self._zoho.client_id != app["client_id"]:
                self._zoho = zoho_auth.ZohoAuth(app["client_id"], app["client_secret"], self.secrets, self.http)
            return self._zoho

    def google(self) -> sheets.GoogleAuth:
        if not self.settings.google_client_id:
            raise HTTPException(409, "google_client_not_configured")
        return sheets.GoogleAuth(self.settings.google_client_id, self.settings.google_client_secret,
                                 self.secrets, self.http)


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title>"
        f"<body style='font-family:system-ui;max-width:40rem;margin:3rem auto;padding:0 1rem'>"
        f"<h1 style='font-size:1.3rem'>{html.escape(title)}</h1>{body}</body>",
        status_code=status,
    )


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


class PullBody(BaseModel):
    as_of: date
    accounting_method: str = "Accrual"


class SyncBody(BaseModel):
    mode: str = "auto"


class PushBody(BaseModel):
    spreadsheet_id: str | None = None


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
        out = []
        for tenant in s.store.tenants():
            latest = s.store.latest(tenant, "trial_balance")
            out.append({"tenant_id": tenant, "trial_balance": latest.to_dict() if latest else None})
        return {"tenants": out}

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
        if month is None:
            try:
                state = s.states.load(tenant_id)
            except ValueError:
                raise HTTPException(404, "unknown_tenant") from None
            # The sync's history starts on the first day of a fiscal year.
            month = date.fromisoformat(state.history_start).month if state else 1
        if not 1 <= month <= 12:
            raise HTTPException(400, "bad_fiscal_start_month")
        try:
            # Default to the last complete month: comparing a few days of this month with all of
            # the same month last year (or a full month of budget) misleads.
            through = as_of or (date.today().replace(day=1) - timedelta(days=1))
            table = analysis_tables.analysis_table(s.store, tenant_id, table_name, through, month)
        except ValueError:
            table = None
        if table is None:
            raise HTTPException(404, "no_data")
        return table

    @api.get("/api/v1/excel/templates")
    def excel_templates():
        return {"templates": [{"id": t.id, "title": t.title, "sheet": t.sheet, "description": t.description,
                               "first_batch": t.id in templates.FIRST_BATCH} for t in templates.TEMPLATES.values()]}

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
            return _page("QuickBooks login failed", "<p>No QuickBooks app keys are saved. Run "
                         "<code>yoraito-sync qbo set-app</code> and connect again.</p>", 409)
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

    def _start_sync(tenant_id: str, mode: str):
        if mode not in ("auto", "full"):
            raise HTTPException(400, "bad_mode")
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

    # -- Xero ----------------------------------------------------------------------

    # Xero allows http redirects to localhost (and nothing else that is not https).
    xero_redirect = f"http://localhost:{port}/oauth/xero/callback"

    @api.post("/api/v1/xero/connect")
    def xero_connect():
        s.xero()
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
            organisations = s.xero().connections(login.auth_id)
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

    # -- Google Sheets ------------------------------------------------------------

    google_redirect = f"http://127.0.0.1:{port}/oauth/google/callback"

    @api.post("/api/v1/google/connect")
    def google_connect():
        s.google()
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
        client = sheets.SheetsClient(s.http, s.google().access_token)
        rows = table.to_pylist()
        try:
            return sheets.push_trial_balance(
                client, rows, tenant_id=tenant_id, snapshot_id=info.snapshot_id,
                as_of=info.params.get("as_of", ""), currency=rows[0]["currency"] if rows else "",
                drill_base=s.settings.base_url, spreadsheet_id=body.spreadsheet_id,
            )
        except sheets.GoogleError as exc:
            raise HTTPException(502, str(exc)) from None

    # -- browser pages --------------------------------------------------------------

    @api.post("/api/v1/session-code")
    def session_code():
        code = secrets.token_urlsafe(24)
        with s.lock:
            now = time.monotonic()
            for c in [c for c, t in s.session_codes.items() if now - t > 120]:
                del s.session_codes[c]
            s.session_codes[code] = now
        return {"url": f"{s.settings.base_url}{SESSION_PATH}?code={code}"}

    @api.get(SESSION_PATH)
    def session(code: str = ""):
        with s.lock:
            issued = s.session_codes.pop(code, None)
        if issued is None or time.monotonic() - issued > 120:
            return _page("Link expired", "<p>Run <code>yoraito-sync open</code> again.</p>", 400)
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(installkey.SESSION_COOKIE, installkey.browser_session_token(s.install_key()),
                            httponly=True, samesite="lax", path="/")
        return response

    @api.get("/")
    def home():
        items = "".join(
            f"<li>{html.escape(t)}</li>" for t in s.store.tenants()
        ) or "<li>No data yet.</li>"
        return _page("yoraito-sync", f"<p>Companies with data:</p><ul>{items}</ul>")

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
