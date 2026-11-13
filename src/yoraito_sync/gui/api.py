"""What the window and the tray icon share: calls to the daemon, the administrator's settings and
app keys, and opening files.

Every daemon call carries the per-install key in ``X-Yoraito-Key``, as the CLI's
client does; the daemon's ``LocalGuard`` answers 401 without it. The key is read
here and nowhere else in the GUI, and :meth:`DaemonApi.safe_message` takes it out
of any error text before a dialog or notification shows it.

The Settings dialog saves app secrets to the keychain under the same entries the
``set-app`` commands use (:data:`APP_KEY_ENTRIES`), never to settings.json, and
never reads a secret back to show it. Non-secret values go to settings.json
through :meth:`Settings.save`, after which the daemon is asked to read the file
again (``POST /api/v1/settings/reload``). Nothing here imports Tk, so the tests
run without a display.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

from yoraito_core import installkey
from yoraito_core.secretstore import KeyringSecretStore, MemorySecretStore, SecretStore

from .. import APP
from ..settings import Settings

# What the daemon's error codes mean to someone using the window: what to do, and for setup
# problems what an administrator has to enter in Settings (the window's dialog).
MESSAGES = {
    "install_key_required": "the daemon refused this app's install key. If the key was rotated, restart Yoraito Sync.",
    "not_connected": "that company is not connected to an accounting system, so there is nothing to sync.",
    "groups_are_not_synced": "a consolidation group is not synced; its figures come from consolidating its "
                             "companies.",
    "zoho_app_not_configured": "no Zoho app is set up. An administrator has to enter the Zoho app's client ID and "
                               "client secret in Settings, on the Zoho Books tab.",
    "netsuite_app_not_configured": "no NetSuite integration record is set up. An administrator has to enter its "
                                   "client ID in Settings, on the NetSuite tab.",
    "netsuite_redirect_not_configured": "NetSuite needs the https address of the relay page. An administrator has "
                                        "to enter it in Settings, on the NetSuite tab.",
    "bad_netsuite_redirect_uri": "the NetSuite relay page address must start with https://, because NetSuite refuses "
                                 "http:// addresses. An administrator can correct it in Settings, on the NetSuite tab.",
    "bad_netsuite_account": "that is not a NetSuite account ID. It looks like 1234567, or 1234567_SB1 for a sandbox.",
    "sage_app_not_configured": "no Sage app is set up. An administrator has to enter the Sage app's client ID and "
                               "client secret in Settings, on the Sage tab.",
    "tally_host_not_allowed": "Yoraito Sync only connects to a TallyPrime on this computer or the office network. To "
                              "allow another address, an administrator adds it to TallyPrime allowed hosts in "
                              "Settings, on the Sync and TallyPrime tab (tally_allowed_hosts in settings.json).",
    "xero_client_not_configured": "Xero is not set up. An administrator has to enter the Xero app's client ID in "
                                  "Settings, on the Xero tab.",
    "sync_already_running": "a sync for that company is already running.",
    "sync_running": "a sync of that company is running. Try again when it has finished.",
    "unknown_company": "that company is neither connected nor stored on this computer.",
    "groups_are_removed_in_consolidation": "a consolidation group isn't removed here; its companies stay as they are.",
    "hosted_exchange_not_configured": "the hosted QuickBooks login is not set up. An administrator has to enter the "
                                      "hosted exchange URL and client ID from Yoraito, or the firm's own Intuit app, "
                                      "in Settings, on the QuickBooks tab.",
    "byo_app_not_configured": "no Intuit app is set up. An administrator has to enter the app's client ID, client "
                              "secret and redirect URI in Settings, on the QuickBooks tab.",
    "bad_mode": "the QuickBooks login method (qbo_mode in settings.json) must be \"hosted\" or \"byo\". An "
                "administrator can choose it in Settings, on the QuickBooks tab.",
    "bad_environment": "the QuickBooks company type (qbo_environment in settings.json) must be \"production\" or "
                       "\"sandbox\". An administrator can choose it in Settings, on the QuickBooks tab.",
    "google_client_not_configured": "Google is not set up. An administrator has to enter the Google client ID and "
                                    "client secret in Settings, on the Google tab.",
    "google_picker_not_configured": "choosing an existing spreadsheet needs the Google API key and app ID. An "
                                    "administrator has to enter them in Settings, on the Google tab.",
    "google_not_connected": "Google is not connected yet. Click Connect Google first.",
    "bad_spreadsheet_id": "that is not a Google Sheets link or ID.",
    "microsoft_client_not_configured": "Microsoft is not set up. An administrator has to enter the Microsoft app's "
                                       "client ID in Settings, on the Microsoft tab.",
    "bad_ms_tenant": "the Microsoft tenant must be common, organizations, consumers, a tenant ID or a domain. An "
                     "administrator can correct it in Settings, on the Microsoft tab.",
    "microsoft_not_connected": "Microsoft is not connected yet. Click Connect Microsoft first.",
    "push_already_running": "a push for that company is already running.",
    "no_trial_balance": "that company has no trial balance yet. Sync it first.",
}

# The systems the Connect... dialog offers, in its order.
CONNECT_SYSTEMS = ["quickbooks", "xero", "zoho", "tally", "netsuite", "sage"]

# App keys in the keychain, as {"client_id", "client_secret"}: the entries the daemon reads (its BYO_APP_ENTRY,
# ZOHO_APP_ENTRY, NETSUITE_APP_ENTRY, SAGE_APP_ENTRY) and the `set-app` commands write.
APP_KEY_ENTRIES = {"quickbooks": "qbo:byo-app", "zoho": "zoho:app", "netsuite": "netsuite:app", "sage": "sage:app"}

# The settings the Settings dialog edits, with the label it shows, for messages that name a field.
SETTING_LABELS = {
    "qbo_mode": "QuickBooks login",
    "qbo_environment": "QuickBooks company type",
    "qbo_hosted_exchange_url": "Hosted exchange URL",
    "qbo_hosted_client_id": "Hosted client ID",
    "qbo_byo_redirect_uri": "Intuit app redirect URI",
    "xero_client_id": "Xero client ID",
    "netsuite_redirect_uri": "Relay page address",
    "google_client_id": "Google client ID",
    "google_client_secret": "Google client secret",
    "google_api_key": "Google API key",
    "google_app_id": "Google app ID",
    "ms_client_id": "Microsoft client ID",
    "ms_tenant": "Microsoft tenant",
    "sync_interval_minutes": "Sync check interval",
    "tally_allowed_hosts": "TallyPrime allowed hosts",
}

_SHEET_URL = re.compile(r"/spreadsheets/d/([A-Za-z0-9_-]+)")
_HOST = re.compile(r"^[A-Za-z0-9._:\[\]%-]{1,255}$")
_LOCAL_HTTP = re.compile(r"^http://(localhost|127\.0\.0\.1)(:\d+)?(/|$)", re.IGNORECASE)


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


# -- text for the window ------------------------------------------------------------------------


def is_group(tenant_id: str | None) -> bool:
    return bool(tenant_id) and tenant_id.startswith("group-")


def company_label(company: dict) -> str:
    """How the Company list shows a company or a consolidation group."""
    name, tenant = company.get("name") or "", company["tenant_id"]
    label = f"{name} ({tenant})" if name else tenant
    return f"Consolidation group: {label}" if company.get("kind") == "group" else label


def local_time(stamp: str | None) -> str:
    """An ISO time from the daemon as this computer's local time, like 11 Nov 2026 09:15."""
    if not stamp:
        return ""
    try:
        return datetime.fromisoformat(stamp).astimezone().strftime("%d %b %Y %H:%M")
    except ValueError:
        return stamp


def describe_sync(entry: dict) -> str:
    """One sync log entry as a few lines for the Sync log window."""
    outcome = "done" if entry.get("ok") else f"failed. {entry.get('error') or 'No reason was recorded.'}"
    when = local_time(entry.get("finished_at") or entry.get("started_at"))
    lines = [f"{when}  {(entry.get('mode') or '').capitalize()} sync {outcome}"]
    if entry.get("reason"):
        lines.append(f"    Why this kind of sync: {entry['reason']}")
    if entry.get("ok"):
        months = entry.get("months") or []
        lines.append(f"    New snapshots: {entry.get('new_snapshots', 0)}"
                     + (f"; ledger months pulled: {months[0]} to {months[-1]}" if months else ""))
    lines += [f"    Note: {note}" for note in entry.get("notes") or []]
    return "\n".join(lines)


def describe_target(target: dict | None) -> str:
    """Where Push to Google Sheets writes for a company (``GET .../sheets/target``)."""
    if not target or not target.get("spreadsheet_id"):
        return "No spreadsheet chosen: each push creates a new one."
    return f"Pushes write to “{target.get('title') or target['spreadsheet_id']}”."


def describe_push(status: dict) -> str:
    """Microsoft and the company's last push to Excel for the web (``GET .../excel-online/status``)."""
    microsoft = status.get("microsoft") or {}
    if status.get("running"):
        return "Pushing to Excel for the web..."
    if not microsoft.get("configured"):
        return ("Microsoft is not set up: an administrator enters the Microsoft app's client ID in Settings, on the "
                "Microsoft tab.")
    if not microsoft.get("connected"):
        return "Microsoft is not connected."
    text = f"Signed in as {microsoft['account']}." if microsoft.get("account") else "Microsoft is connected."
    last = status.get("last_push")
    if last:
        when = local_time(last.get("finished_at") or last.get("started_at"))
        if last.get("ok"):
            text += f" Last push {when}: {len(last.get('sheets') or [])} sheets to {last.get('name') or 'the workbook'}."
        else:
            text += f" Last push {when} failed: {last.get('error') or 'no reason recorded'}"
    return text


# -- the administrator's settings and app keys --------------------------------------------------


def parse_hosts(text: str) -> list[str]:
    """TallyPrime allowed hosts as typed: separated by commas, spaces or new lines."""
    hosts = [h for h in re.split(r"[\s,;]+", text or "") if h]
    bad = [h for h in hosts if not _HOST.match(h) or "/" in h]
    if bad:
        raise ValueError(f"{SETTING_LABELS['tally_allowed_hosts']}: {', '.join(bad)} is not a host name or address. "
                         "Enter names or addresses only, such as 203.0.113.7 or tally.example.com, without http://.")
    return list(dict.fromkeys(hosts))


def _url(name: str, value: str, local_http: bool = True) -> str:
    value = value.strip()
    if value and not (value.lower().startswith("https://") or (local_http and _LOCAL_HTTP.match(value))):
        allowed = "https://" + (" (or http://localhost)" if local_http else "")
        raise ValueError(f"{SETTING_LABELS[name]} must start with {allowed}.")
    return value


def check_settings(values: dict[str, str]) -> dict:
    """The Settings dialog's entries (text, as typed) as settings.json values, or ValueError naming the field.

    Only the names in ``values`` are returned. ``google_client_secret`` left empty is left out, so the saved
    one stays. An empty relay page address means Yoraito's default.
    """
    out: dict = {}
    for name, raw in values.items():
        if name not in SETTING_LABELS:
            raise ValueError(f"{name} is not a setting the Settings dialog changes")
        text = (raw or "").strip() if isinstance(raw, str) else raw
        if name == "qbo_mode":
            if text not in ("", "hosted", "byo"):
                raise ValueError(f"{SETTING_LABELS[name]} must be hosted, byo or empty.")
            out[name] = text
        elif name == "qbo_environment":
            if text not in ("production", "sandbox"):
                raise ValueError(f"{SETTING_LABELS[name]} must be production or sandbox.")
            out[name] = text
        elif name in ("qbo_hosted_exchange_url", "qbo_byo_redirect_uri"):
            out[name] = _url(name, text)
        elif name == "netsuite_redirect_uri":
            out[name] = _url(name, text, local_http=False) or Settings().netsuite_redirect_uri
        elif name == "google_client_secret":
            if text:
                out[name] = text
        elif name == "google_app_id":
            if text and not text.isdigit():
                raise ValueError(f"{SETTING_LABELS[name]} is the Google Cloud project number: digits only.")
            out[name] = text
        elif name == "ms_tenant":
            from .. import graph

            try:
                out[name] = graph.check_tenant(text or "common")
            except graph.MicrosoftError:
                raise ValueError(f"{SETTING_LABELS[name]} must be common, organizations, consumers, a tenant ID "
                                 "or a domain.") from None
        elif name == "sync_interval_minutes":
            try:
                minutes = int(str(text))
            except ValueError:
                raise ValueError(f"{SETTING_LABELS[name]} must be a whole number of minutes.") from None
            if not 0 <= minutes <= 10_080:
                raise ValueError(f"{SETTING_LABELS[name]} must be between 0 (schedule off) and 10080 (a week).")
            out[name] = minutes
        elif name == "tally_allowed_hosts":
            out[name] = parse_hosts(text) if isinstance(text, str) else list(text)
        else:
            out[name] = text
    return out


def check_app_keys(system: str, client_id: str, client_secret: str, saved: dict | None,
                   public: bool = False) -> dict | None:
    """The keychain record to save for one app, or None to leave the saved one as it is.

    An empty secret keeps the saved secret while the client ID stays the same; a new client ID needs its
    secret. ``public`` (NetSuite only): a public client, saved with an empty secret.
    """
    name = {"quickbooks": "Intuit app", "zoho": "Zoho app", "netsuite": "NetSuite integration record",
            "sage": "Sage app"}[system]
    client_id, client_secret = (client_id or "").strip(), (client_secret or "").strip()
    saved = saved or {}
    if not client_id and not client_secret:
        return None
    if not client_id:
        raise ValueError(f"Enter the {name}'s client ID with its secret.")
    if public and system == "netsuite":
        secret = ""
    elif client_secret:
        secret = client_secret
    elif saved.get("client_secret") and saved.get("client_id") == client_id:
        secret = saved["client_secret"]
    else:
        raise ValueError(f"Enter the {name}'s client secret.")
    record = {"client_id": client_id, "client_secret": secret}
    return None if record == {k: saved.get(k) for k in record} else record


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

    def rotate_key(self) -> str:
        """A new install key, at once, as ``yoraito-sync key rotate``: workbooks with the old one stop refreshing."""
        try:
            key = installkey.rotate(self._secrets, APP)
        except Exception as exc:
            raise DaemonError(0, "keychain", f"could not save a new install key in the keychain "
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

    @staticmethod
    def _tenant(tenant_id: str) -> str:
        return f"/api/v1/tenants/{quote(tenant_id, safe='')}"

    # -- companies and syncing -----------------------------------------------------------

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
        """Companies to choose from: every company with data (``/api/v1/tenants``), then any connected
        company whose first sync has not written data yet, then the consolidation groups (``kind`` "group")."""
        names = {c["tenant_id"]: c.get("company_name") or "" for c in self.get("/api/v1/connections")["connections"]}
        listed = self.get("/api/v1/tenants")
        ids = [t["tenant_id"] for t in listed["tenants"]]
        ids += [t for t in names if t not in ids]
        companies = [{"tenant_id": t, "name": names.get(t, ""), "connected": t in names, "kind": "company"}
                     for t in ids]
        return companies + [{"tenant_id": g["tenant_id"], "name": g.get("name") or "", "connected": False,
                             "kind": "group"} for g in listed.get("groups") or []]

    def sync_status(self) -> dict:
        return self.get("/api/v1/sync/status")

    def remove_company(self, tenant_id: str, delete_data: bool = False) -> dict:
        """Stop syncing a company and forget its login; with ``delete_data`` its stored books go too."""
        return self.request("DELETE", f"/api/v1/connections/{quote(tenant_id, safe='')}",
                            params={"delete_data": "true" if delete_data else "false"})

    def sync(self, tenant_id: str, mode: str = "auto") -> dict:
        """Start a sync: ``auto``, or ``full`` to pull everything again (``sync now --full``)."""
        return self.post(f"/api/v1/connections/{quote(tenant_id, safe='')}/sync", {"mode": mode})

    def sync_log(self, tenant_id: str, limit: int = 10) -> list[dict]:
        """The company's last syncs, newest first (``sync log --tenant``)."""
        return self.get("/api/v1/sync/log", tenant_id=tenant_id, limit=limit)["entries"]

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

    # -- connecting --------------------------------------------------------------------------

    def connect_qbo(self) -> str:
        """The Intuit login URL, for the login mode and environment in settings."""
        return self.post("/api/v1/qbo/connect", self.settings.qbo_login())["authorize_url"]

    def connect(self, system: str, account_id: str = "") -> str:
        """The login URL for QuickBooks, Xero, Zoho, NetSuite (``account_id`` needed) or Sage: the routes
        ``qbo connect``, ``xero connect`` and the others call. TallyPrime has no login: :meth:`connect_tally`."""
        if system == "quickbooks":
            return self.connect_qbo()
        if system == "netsuite":
            if not account_id.strip():
                raise DaemonError(0, "bad_netsuite_account", "enter the NetSuite account ID. It is under Setup > "
                                  "Company > Company Information, and looks like 1234567 or 1234567_SB1.")
            return self.post("/api/v1/netsuite/connect", {"account_id": account_id.strip()})["authorize_url"]
        if system not in ("xero", "zoho", "sage"):
            raise ValueError(f"no login for {system}")
        return self.post(f"/api/v1/{system}/connect")["authorize_url"]

    def tally_companies(self, host: str = "localhost", port: int = 9000) -> list[dict]:
        """The companies open in TallyPrime at ``host``:``port`` (``tally companies``)."""
        return self.get("/api/v1/tally/companies", host=host.strip() or "localhost", port=port)["companies"]

    def connect_tally(self, company: str, host: str = "localhost", port: int = 9000) -> dict:
        """Connect a TallyPrime company at once (``tally connect``): no login."""
        return self.post("/api/v1/tally/connect", {"company": company.strip(), "host": host.strip() or "localhost",
                                                   "port": port})

    def connect_google(self) -> str:
        return self.post("/api/v1/google/connect")["authorize_url"]

    def connect_microsoft(self) -> str:
        return self.post("/api/v1/microsoft/connect")["authorize_url"]

    # -- Google Sheets ----------------------------------------------------------------------------

    def push_sheets(self, tenant_id: str, spreadsheet: str | None = None) -> dict:
        """Write the latest trial balance to a sheet: an ID or a sheet's URL, or None for a new one."""
        spreadsheet = (spreadsheet or "").strip()
        match = _SHEET_URL.search(spreadsheet)
        body = {"spreadsheet_id": (match.group(1) if match else spreadsheet) or None}
        return self.post(f"{self._tenant(tenant_id)}/sheets/push", body)

    def sheet_target(self, tenant_id: str) -> dict:
        """The spreadsheet chosen for the company with Google's file picker: ``spreadsheet_id`` None for none."""
        return self.get(f"{self._tenant(tenant_id)}/sheets/target")

    def picker_url(self, tenant_id: str) -> str:
        """A one-time link to the daemon's page that opens Google's file picker for the company (``sheets pick``)."""
        page = f"/sheets/pick?{urlencode({'tenant': tenant_id})}"
        return self.post("/api/v1/session-code", {"next": page})["url"]

    def session_url(self) -> str:
        """A one-time link that opens the daemon's own pages in the browser."""
        return self.post("/api/v1/session-code")["url"]

    # -- Excel for the web --------------------------------------------------------------------------

    def excel_online_push(self, tenant_id: str, template_ids: list[str]) -> dict:
        """Start a push of the trial balance and these templates' tables (``excel-online push``); 202."""
        return self.post(f"{self._tenant(tenant_id)}/excel-online/push", {"tables": template_ids})

    def excel_online_status(self, tenant_id: str) -> dict:
        return self.get(f"{self._tenant(tenant_id)}/excel-online/status")

    # -- Excel desktop ----------------------------------------------------------------------------------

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

    # -- the administrator's settings and app keys ---------------------------------------------

    def app_keys(self) -> dict[str, dict]:
        """For each app in the keychain: its client ID, and whether a secret is saved. Never the secret."""
        out = {}
        for system, entry in APP_KEY_ENTRIES.items():
            try:
                saved = json.loads(self._secrets.get(entry) or "{}")
            except ValueError:
                saved = {}
            out[system] = {"client_id": saved.get("client_id") or "", "secret_saved": bool(saved.get("client_secret")),
                           "saved": bool(saved.get("client_id"))}
        return out

    def saved_app(self, system: str) -> dict | None:
        """The saved record for one app, for :func:`check_app_keys` to keep its secret. Stays in this process."""
        raw = self._secrets.get(APP_KEY_ENTRIES[system])
        return json.loads(raw) if raw else None

    def save_app_keys(self, system: str, record: dict) -> None:
        """Save an app's client ID and secret under the entry the daemon reads (as the ``set-app`` commands do)."""
        self._secrets.set(APP_KEY_ENTRIES[system], json.dumps({"client_id": record["client_id"],
                                                               "client_secret": record.get("client_secret", "")}))

    def save_settings(self, changes: dict) -> dict:
        """Write ``changes`` (from :func:`check_settings`) to settings.json, then have the daemon read it again.

        Answers ``restart_needed`` (true when the daemon could not reload, or the file names another port)
        and ``reload_error`` when the daemon could not be asked.
        """
        current = Settings.load()
        for name, value in changes.items():
            setattr(current, name, value)
        current.save()
        for name, value in changes.items():  # this window's own copy; a daemon started here shares it
            setattr(self.settings, name, value)
        try:
            reply = self.post("/api/v1/settings/reload")
        except DaemonError as exc:
            return {"restart_needed": True, "reload_error": str(exc)}
        return {"restart_needed": bool(reply.get("restart_needed"))}
