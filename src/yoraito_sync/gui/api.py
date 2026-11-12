"""What the window and the tray icon share: calls to the daemon, and opening files.

Every daemon call carries the per-install key in ``X-Yoraito-Key``, as the CLI's
client does; the daemon's ``LocalGuard`` answers 401 without it. The key is read
here and nowhere else in the GUI, and :meth:`DaemonApi.safe_message` takes it out
of any error text before a dialog or notification shows it.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import quote

import httpx

from yoraito_core import installkey
from yoraito_core.secretstore import KeyringSecretStore, MemorySecretStore, SecretStore

from .. import APP
from ..settings import Settings

# What the daemon's error codes mean to someone using the window.
MESSAGES = {
    "install_key_required": "the daemon refused this app's install key. If the key was rotated, restart Yoraito Sync.",
    "not_connected": "that company is not connected to an accounting system, so there is nothing to sync.",
    "zoho_app_not_configured": "no Zoho app is set up. Save its client id and secret with `yoraito-sync zoho set-app`.",
    "netsuite_app_not_configured": "no NetSuite integration record is set up. Save its client id with "
                                   "`yoraito-sync netsuite set-app`.",
    "netsuite_redirect_not_configured": "NetSuite needs the https address of the relay page in netsuite_redirect_uri "
                                        "(settings.json); `yoraito-sync netsuite set-app` asks for it.",
    "bad_netsuite_redirect_uri": "netsuite_redirect_uri in settings.json must be an https:// address; NetSuite "
                                 "refuses http:// redirects.",
    "bad_netsuite_account": "that is not a NetSuite account id. It looks like 1234567, or 1234567_SB1 for a sandbox.",
    "sage_app_not_configured": "no Sage app is set up. Save its client id and secret with `yoraito-sync sage set-app`.",
    "tally_host_not_allowed": "yoraito-sync only connects to a TallyPrime on this computer or the local network. To "
                              "allow another address, add it to tally_allowed_hosts in settings.json.",
    "xero_client_not_configured": "Xero is not set up. Fill in xero_client_id in settings.json.",
    "sync_already_running": "a sync for that company is already running.",
    "hosted_exchange_not_configured": "the hosted QuickBooks login is not set up. Fill in qbo_hosted_exchange_url "
                                      "and qbo_hosted_client_id in settings.json, or use your own Intuit app "
                                      "(qbo_mode \"byo\").",
    "byo_app_not_configured": "no Intuit app is set up. Save its keys with `yoraito-sync qbo set-app` and set "
                              "qbo_byo_redirect_uri in settings.json.",
    "bad_mode": "qbo_mode in settings.json must be \"hosted\" or \"byo\".",
    "bad_environment": "qbo_environment in settings.json must be \"production\" or \"sandbox\".",
    "google_client_not_configured": "Google is not set up. Fill in google_client_id and google_client_secret "
                                    "in settings.json.",
    "google_picker_not_configured": "choosing an existing sheet needs google_api_key and google_app_id in "
                                    "settings.json.",
    "google_not_connected": "Google is not connected yet. Click Connect Google first.",
    "bad_spreadsheet_id": "that is not a Google Sheets link or ID.",
    "microsoft_client_not_configured": "Microsoft is not set up. Fill in ms_client_id in settings.json.",
    "bad_ms_tenant": "ms_tenant in settings.json must be common, organizations, consumers, a tenant id or a domain.",
    "microsoft_not_connected": "Microsoft is not connected yet. Run `yoraito-sync microsoft connect`.",
    "push_already_running": "a push for that company is already running.",
    "no_trial_balance": "that company has no trial balance yet. Sync it first.",
}

_SHEET_URL = re.compile(r"/spreadsheets/d/([A-Za-z0-9_-]+)")


class DaemonError(Exception):
    """A daemon call failed. ``str()`` is meant for the user and never holds the key."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status  # 0 when nothing answered
        self.code = code


def default_secrets() -> SecretStore:
    """The keychain, as the CLI uses; ``YORAITO_NO_KEYCHAIN=1`` keeps secrets in memory (testing)."""
    return MemorySecretStore() if os.environ.get("YORAITO_NO_KEYCHAIN") else KeyringSecretStore("yoraito")


def open_path(path: str | Path) -> None:
    """Open a file (Excel for .xlsx) or a folder with the system's default app."""
    target = str(path)
    if sys.platform == "win32":
        os.startfile(target)  # `start` through a shell reads a quoted path with spaces as a window title
    elif sys.platform == "darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])


class DaemonApi:
    def __init__(self, settings: Settings, secrets: SecretStore, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self._secrets = secrets
        self._client = client or httpx.Client(base_url=settings.base_url, timeout=60.0)
        self._keys: set[str] = set()  # every key read so far, so a rotated one is still hidden

    # -- the key -----------------------------------------------------------------

    def install_key(self) -> str:
        """Read on every call: the daemon does the same, so a rotated key takes effect at once."""
        try:
            key = installkey.load_or_create(self._secrets, APP)
        except Exception as exc:  # keyring errors name the backend, never the value
            raise DaemonError(0, "keychain", f"could not read the install key from the keychain "
                                             f"({type(exc).__name__})") from None
        self._keys.add(key)
        return key

    def safe_message(self, exc: BaseException) -> str:
        """Text for a dialog: the error's message with any install key taken out."""
        text = str(exc) or type(exc).__name__
        for key in self._keys:
            text = text.replace(key, "[install key]")
        return text

    # -- transport -----------------------------------------------------------------

    def request(self, method: str, path: str, **kw) -> dict:
        headers = {installkey.KEY_HEADER: self.install_key()}
        try:
            response = self._client.request(method, path, headers=headers, **kw)
        except httpx.ConnectError:
            raise DaemonError(0, "daemon_not_running",
                              f"yoraito-sync is not running on port {self.settings.port}.") from None
        except httpx.HTTPError as exc:
            raise DaemonError(0, "request_failed", f"no answer from yoraito-sync ({type(exc).__name__}).") from None
        if response.status_code >= 400:
            raise self._error(response)
        return response.json()

    def _error(self, response: httpx.Response) -> DaemonError:
        try:
            body = response.json()
        except ValueError:
            body = {}
        detail = body.get("detail") if isinstance(body, dict) else None
        code = (body.get("error") if isinstance(body, dict) else None) or (detail if isinstance(detail, str) else "")
        if code in MESSAGES:
            message = MESSAGES[code]
        elif isinstance(detail, str) and detail:
            message = detail  # e.g. a Google or QuickBooks error the daemon passed on
        else:
            message = f"yoraito-sync answered {response.status_code}"
        return DaemonError(response.status_code, code or "request_failed", self.safe_message(Exception(message)))

    def get(self, path: str, **params) -> dict:
        return self.request("GET", path, params={k: v for k, v in params.items() if v is not None})

    def post(self, path: str, body: dict | None = None) -> dict:
        return self.request("POST", path, json=body or {})

    # -- calls -----------------------------------------------------------------------

    def running(self) -> bool:
        """True when a yoraito-sync daemon answers on the configured port.

        The only call without the key: the health route is open, and this probe may
        reach some other program that holds the port.
        """
        try:
            return self._client.get("/api/health", timeout=2.0).json().get("ok") is True
        except (httpx.HTTPError, ValueError):
            return False

    def companies(self) -> list[dict]:
        """Companies to choose from: every company with data (``/api/v1/tenants``), then any
        connected company whose first sync has not written data yet."""
        names = {c["tenant_id"]: c.get("company_name") or "" for c in self.get("/api/v1/connections")["connections"]}
        ids = [t["tenant_id"] for t in self.get("/api/v1/tenants")["tenants"]]
        ids += [t for t in names if t not in ids]
        return [{"tenant_id": t, "name": names.get(t, ""), "connected": t in names} for t in ids]

    def sync_status(self) -> dict:
        return self.get("/api/v1/sync/status")

    def sync(self, tenant_id: str, mode: str = "auto") -> dict:
        return self.post(f"/api/v1/connections/{quote(tenant_id, safe='')}/sync", {"mode": mode})

    def sync_all(self, mode: str = "auto") -> tuple[list[str], list[str]]:
        """Start a sync for every connected company: (started, already running)."""
        started, busy = [], []
        for connection in self.get("/api/v1/connections")["connections"]:
            tenant = connection["tenant_id"]
            try:
                self.sync(tenant, mode)
            except DaemonError as exc:
                if exc.code != "sync_already_running":
                    raise
                busy.append(tenant)
            else:
                started.append(tenant)
        return started, busy

    def connect_qbo(self) -> str:
        """The Intuit login URL, for the login mode and environment in settings."""
        return self.post("/api/v1/qbo/connect", self.settings.qbo_login())["authorize_url"]

    def connect_google(self) -> str:
        return self.post("/api/v1/google/connect")["authorize_url"]

    def push_sheets(self, tenant_id: str, spreadsheet: str | None = None) -> dict:
        """Write the latest trial balance to a sheet: an ID or a sheet's URL, or None for a new one."""
        spreadsheet = (spreadsheet or "").strip()
        match = _SHEET_URL.search(spreadsheet)
        body = {"spreadsheet_id": (match.group(1) if match else spreadsheet) or None}
        return self.post(f"/api/v1/tenants/{quote(tenant_id, safe='')}/sheets/push", body)

    def session_url(self) -> str:
        """A one-time link that opens the daemon's own pages in the browser."""
        return self.post("/api/v1/session-code")["url"]

    def templates_for(self, tenant_id: str) -> list[dict]:
        """The template catalog with ``available`` and ``reason`` for one company or group."""
        return self.get("/api/v1/excel/templates", tenant=tenant_id)["templates"]

    def plan_workbook(self, tenant_id: str, template_id: str | None) -> tuple[list[str], list[dict]]:
        """The templates to build for ``template_id`` (None: all of them) and the ones skipped for having no
        data. A single template without data raises :class:`~yoraito_sync.templates.NoTemplateData`,
        before anything starts Excel."""
        from .. import templates

        return templates.choose_available([template_id] if template_id else None, self.templates_for(tenant_id),
                                          tenant_id)

    def build_workbook(self, tenant_id: str, template_ids: Iterable[str], out: str | Path) -> dict:
        """Build a template workbook with Excel: the same code as ``yoraito-sync excel template``.

        It runs in this process; a frozen app has no ``yoraito-sync`` command on PATH.
        """
        from .. import excel, templates

        spec = templates.workbook_spec(list(template_ids) or templates.default_templates(tenant_id), tenant_id,
                                       self.settings.port)
        return excel.build_workbook(spec, Path(out), self.install_key())
