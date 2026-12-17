"""Excel for the web: the daemon writes into a workbook in the user's OneDrive through Microsoft Graph.

Power Query in Excel for the web runs on Microsoft's servers and cannot reach 127.0.0.1, so the
daemon pushes values instead, as :mod:`yoraito_sync.sheets` does for Google Sheets.

* Login: the Microsoft identity platform's authorization code flow with PKCE (S256), as a public
  client: no secret. The redirect is ``http://localhost:<port>/oauth/microsoft/callback``.
* Scopes: ``Files.ReadWrite`` (the signed-in user's own files), ``User.Read`` (who signed in, shown
  as a label) and ``offline_access`` (a refresh token).
* Tokens: the refresh token in the keychain, with the tenant it came from; the access token in memory.
* Workbook: ``Yoraito/<company> (<tenant>).xlsx`` in the user's OneDrive, uploaded once as an empty
  workbook this module writes with the standard library. Then one worksheet per table: a title, a
  "Last pushed" line, a bold header row, the rows with their ``Key`` column. Values only; the push
  never writes a formula.

What this relies on, from Microsoft's documentation (checked 11 Nov 2026):

Login
  https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow
  - authorize at ``https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize`` with client_id,
    response_type=code, redirect_uri, response_mode=query, scope, state, code_challenge and
    code_challenge_method=S256. PKCE is "recommended for all application types".
  - redeem at ``.../{tenant}/oauth2/v2.0/token`` with client_id, scope, code, redirect_uri,
    grant_type=authorization_code and code_verifier. "Public clients, which include native
    applications and single page apps, must not use secrets or certificates when redeeming an
    authorization code."
  - a refresh token comes back only when ``offline_access`` was requested. Refreshing returns "A
    new OAuth 2.0 refresh token. Replace the old refresh token with this newly acquired refresh token".
  - errors come back as JSON with ``error`` and ``error_description`` (AADSTS codes).
  https://learn.microsoft.com/en-us/entra/identity-platform/v2-protocols
  - tenant: ``common`` (Microsoft accounts and work or school accounts), ``organizations`` (work or
    school only), ``consumers`` (Microsoft accounts only), or a tenant id or domain.
  https://learn.microsoft.com/en-us/entra/identity-platform/refresh-tokens
  - refresh tokens last 90 days by default (24 hours for single-page apps), "replace themselves with
    a fresh token upon every use", and can be revoked before then (a password change, the user or an
    admin revoking them), so a failed refresh means connecting again.
  https://learn.microsoft.com/en-us/entra/identity-platform/reply-url
  - ``http`` is allowed only for localhost, and "the port component ... is ignored for the purposes of
    matching a localhost redirect URI", so registering ``http://localhost/oauth/microsoft/callback``
    covers whatever port the daemon uses. Redirect URIs with an ``http`` 127.0.0.1 address can only be
    added through the app manifest, which is why this uses ``localhost``.
  https://learn.microsoft.com/en-us/entra/identity-platform/scenario-desktop-app-registration
  - desktop apps register their redirect URI under "Mobile and desktop applications".
  https://learn.microsoft.com/en-us/entra/identity-platform/scopes-oidc
  - a scope with no resource is a Microsoft Graph scope (``User.Read`` is
    ``https://graph.microsoft.com/User.Read``); ``offline_access`` must be requested to get refresh tokens.
  https://learn.microsoft.com/en-us/graph/permissions-reference
  - Files.ReadWrite: "Allows the app to read, create, update and delete the signed-in user's files";
    no admin consent.

Files
  https://learn.microsoft.com/en-us/graph/api/driveitem-get (GET ``/me/drive/root:/{path}`` or
  ``/me/drive/items/{id}``), driveitem-post-children (POST ``/me/drive/root/children`` with ``folder``
  and ``@microsoft.graph.conflictBehavior``), driveitem-put-content (PUT
  ``/me/drive/items/{parent-id}:/{filename}:/content``, "only supports files up to 250 MB"; 201 for a
  new file). The empty workbook is a few kilobytes, so the upload sessions for large files are not needed.
  https://learn.microsoft.com/en-us/graph/api/resources/drive: ``driveType`` is ``personal`` for
  OneDrive personal, ``business`` for OneDrive for Business.

Excel
  https://learn.microsoft.com/en-us/graph/api/resources/excel
  - "Support for workbooks stored in OneDrive Consumer platform is still not available. At this
    time, only the files stored in business platform are supported by Excel REST APIs." So the push
    stops with a clear message for a personal Microsoft account (``driveType`` ``personal``).
  - only Office Open XML workbooks (.xlsx); sessions are optional, ``workbook-session-id`` names one;
    a persistent session expires after about 5 minutes without requests.
  - ``null`` in a ``values`` or ``numberFormat`` grid leaves that cell alone; ``""`` clears it.
  - unbounded ranges (``A:B``) cannot be written, and large ranges should be written "in multiple
    smaller range sizes".
  - worksheet ids contain ``{`` and ``}``, which must be URL-encoded in the path.
  https://learn.microsoft.com/en-us/graph/api/workbook-createsession (``persistChanges``; 201; "might
  occasionally receive a 504 HTTP error. The appropriate response to this error is to repeat the
  request"), worksheetcollection-add (``{"name"}``, 201), range-update (PATCH ``range(address=...)``
  with ``values``, ``formulas``, ``numberFormat``), range-clear (``applyTo`` All/Formats/Contents),
  worksheet-usedrange, rangefont-update, rangeformat-autofitcolumns.

Text that looks like a formula
  https://learn.microsoft.com/en-us/javascript/api/excel/excel.range#excel-excel-range-values-member
  (Graph's ``workbookRange.values`` is the same property): "If the returned value starts with a plus
  ("+"), minus ("-"), or equal sign ("="), Excel interprets this value as a formula." Neither the
  Graph nor the Office.js documentation says whether the ``@`` (text) number format or a leading
  apostrophe stops that, so both are used. Every text cell gets ``numberFormat`` ``@`` in a request
  before the one that writes its value (which also keeps codes like ``0100`` as text), and text that
  starts with ``=``, ``+``, ``-`` or ``@`` (or a tab or carriage return, as OWASP's CSV injection
  advice adds) is written with a leading apostrophe. By the documented rule a value that starts with
  an apostrophe is not a formula; at worst the apostrophe shows in the cell.

Throttling and errors
  https://learn.microsoft.com/en-us/graph/throttling: 429 with ``Retry-After`` in seconds; wait that
  long and retry; with no ``Retry-After``, back off exponentially.
  https://learn.microsoft.com/en-us/graph/workbook-best-practice: send one request at a time per
  workbook; respect ``Retry-After``.
  https://learn.microsoft.com/en-us/graph/workbook-error-handling: second-level error codes in
  ``error.innerError.code``; ``serviceUnavailableUncategorized``, ``tooManyRequestsUncategorized``
  and ``transientFailure`` mean wait for the cooldown; "For sessionful requests, if you encounter a
  502/badGateway or 503/serviceUnavailable error, when a known second-level error code is found,
  follow the corresponding instructions; otherwise, you should recreate the session directly."
"""

from __future__ import annotations

import io
import json
import math
import re
import threading
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from email.utils import parsedate_to_datetime
from urllib.parse import quote, unquote, urlencode
from xml.sax.saxutils import escape

import httpx

from yoraito_core.secretstore import SecretStore
from yoraito_core.storage import SnapshotStore

from . import analysis_tables, excel, report_tables, templates

LOGIN = "https://login.microsoftonline.com"
GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = ("offline_access", "Files.ReadWrite", "User.Read")
SECRET_ENTRY = "microsoft:connection"
FOLDER = "Yoraito"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# The template workbooks' formats (excel_builder.ps1): money in brackets when negative, a dash for
# zero; percentages are stored as 94.2 for 94.2%.
MONEY_FORMAT = '#,##0.00;(#,##0.00);"-"'
PERCENT_FORMAT = '0.0"%";-0.0"%";"-"'
TEXT_FORMAT = "@"
HEADER_ROW = 4  # title, "Last pushed" line, a blank row, then the header, as in the template workbooks
CELLS_PER_WRITE = 5000
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
PERSONAL_ONEDRIVE = ("This Microsoft account has a personal OneDrive. Microsoft's Excel API only works on "
                     "OneDrive for Business and SharePoint, so connect a work or school account "
                     "(yoraito-sync microsoft connect).")

_TENANT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,99}$")
_ADDRESS = re.compile(r"^[A-Z]{1,3}[0-9]{1,7}(:[A-Z]{1,3}[0-9]{1,7})?$")
_BAD_FILE_CHARS = re.compile(r'["*:<>?/\\|#%\x00-\x1f]+')
# Second-level codes that mean "wait and send the same request again" (workbook-error-handling).
_WAIT_CODES = {"serviceunavailableuncategorized", "toomanyrequestsuncategorized", "transientfailure"}
_RETRY_STATUSES = (429, 503, 504)


class MicrosoftError(Exception):
    """A Microsoft login or Graph failure. ``str()`` is meant for the user and never holds a token."""


class GraphError(MicrosoftError):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


# -- login ---------------------------------------------------------------------------------


def check_tenant(tenant: str) -> str:
    """``common``, ``organizations``, ``consumers``, a tenant id or a domain. It goes into the
    login URL's path, so nothing else gets through."""
    tenant = (tenant or "").strip()
    if not _TENANT.match(tenant):
        raise MicrosoftError("ms_tenant must be common, organizations, consumers, a tenant id or a domain")
    return tenant


def authorize_url(client_id: str, tenant: str, redirect_uri: str, state: str, code_challenge: str = "") -> str:
    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "response_mode": "query",
        "scope": " ".join(SCOPES),
        "state": state,
        "prompt": "select_account",
    }
    if code_challenge:
        params["code_challenge"] = code_challenge
        params["code_challenge_method"] = "S256"
    return f"{LOGIN}/{check_tenant(tenant)}/oauth2/v2.0/authorize?" + urlencode(params)


def _granted(scope: str | None, wanted: str) -> bool:
    """Whether a token reply's ``scope`` includes ``wanted``. No ``scope`` means the token is for
    the scopes requested (v2-oauth2-auth-code-flow); Graph scopes may come back with their
    ``https://graph.microsoft.com/`` prefix."""
    if not scope:
        return True
    names = {unquote(s).rsplit("/", 1)[-1].casefold() for s in scope.split()}
    return wanted.casefold() in names


class MicrosoftAuth:
    """Refresh token in the keychain, access token in memory."""

    def __init__(self, client_id: str, tenant: str, store: SecretStore, http: httpx.Client,
                 clock: Callable[[], float] = time.time) -> None:
        self.client_id = client_id
        self.tenant = check_tenant(tenant)
        self.store = store
        self.http = http
        self.clock = clock
        self._access: tuple[str, float] | None = None
        self._lock = threading.Lock()

    def _saved(self) -> dict | None:
        raw = self.store.get(SECRET_ENTRY)
        return json.loads(raw) if raw else None

    def connected(self) -> bool:
        return self.store.get(SECRET_ENTRY) is not None

    def account(self) -> str:
        """Who signed in (name and sign-in address), or "" when unknown."""
        return (self._saved() or {}).get("account", "")

    def _token(self, tenant: str, form: dict) -> dict:
        response = self.http.post(f"{LOGIN}/{tenant}/oauth2/v2.0/token", timeout=60.0,
                                  data={"client_id": self.client_id, "scope": " ".join(SCOPES), **form})
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status_code != 200 or not body.get("access_token"):
            error = str(body.get("error") or response.status_code)
            detail = str(body.get("error_description") or "").strip().splitlines()
            reason = f" ({detail[0][:200]})" if detail else ""
            raise MicrosoftError(f"Microsoft's token endpoint refused the request: {error}{reason}")
        return body

    def _who(self, access_token: str) -> str:
        try:
            response = self.http.get(f"{GRAPH}/me?$select=displayName,userPrincipalName", timeout=30.0,
                                     headers={"Authorization": f"Bearer {access_token}"})
            me = response.json() if response.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            me = {}
        name, upn = me.get("displayName") or "", me.get("userPrincipalName") or ""
        return f"{name} <{upn}>" if name and upn else (upn or name)

    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> str:
        """Redeem the login's code; returns who signed in."""
        body = self._token(self.tenant, {"grant_type": "authorization_code", "code": code,
                                         "redirect_uri": redirect_uri, "code_verifier": verifier})
        if not body.get("refresh_token"):
            raise MicrosoftError("Microsoft returned no refresh token, so the connection would end within the hour")
        if not _granted(body.get("scope"), "Files.ReadWrite"):
            raise MicrosoftError("Files.ReadWrite was not granted, so yoraito-sync could not write the workbook")
        account = self._who(body["access_token"])
        with self._lock:
            self.store.set(SECRET_ENTRY, json.dumps({"refresh_token": body["refresh_token"], "tenant": self.tenant,
                                                     "account": account}))
            self._access = (body["access_token"], self.clock() + float(body.get("expires_in", 3600)))
        return account

    def access_token(self) -> str:
        with self._lock:
            if self._access and self._access[1] - 120 > self.clock():
                return self._access[0]
            saved = self._saved()
            if not saved:
                raise MicrosoftError("Microsoft is not connected; run yoraito-sync microsoft connect")
            try:
                body = self._token(saved.get("tenant") or self.tenant,
                                   {"grant_type": "refresh_token", "refresh_token": saved["refresh_token"]})
            except MicrosoftError as exc:
                raise MicrosoftError(f"{exc}. Connect Microsoft again (yoraito-sync microsoft connect).") from None
            if body.get("refresh_token") and body["refresh_token"] != saved["refresh_token"]:
                # Microsoft hands out a new refresh token on every use; keep the newest.
                self.store.set(SECRET_ENTRY, json.dumps({**saved, "refresh_token": body["refresh_token"]}))
            self._access = (body["access_token"], self.clock() + float(body.get("expires_in", 3600)))
            return self._access[0]


# -- Graph -----------------------------------------------------------------------------------


def _q(value: str) -> str:
    return quote(value, safe="")


def _error_code(response: httpx.Response) -> str:
    try:
        error = response.json().get("error") or {}
    except (ValueError, AttributeError):
        return ""
    if not isinstance(error, dict):
        return str(error).casefold()
    inner = error.get("innerError") or error.get("innererror") or {}
    code = inner.get("code") if isinstance(inner, dict) else None
    return str(code or error.get("code") or "").casefold()


def _error_message(response: httpx.Response) -> str:
    try:
        error = response.json().get("error") or {}
    except (ValueError, AttributeError):
        return ""
    return str(error.get("message") or "")[:200] if isinstance(error, dict) else str(error)[:200]


def retry_after(response: httpx.Response, attempt: int, now: Callable[[], float] = time.time) -> float:
    """Seconds to wait: ``Retry-After`` (seconds or an HTTP date), else 1, 2, 4, 8 ..."""
    header = (response.headers.get("Retry-After") or "").strip()
    if header.isdigit():
        return float(header)
    if header:
        try:
            return max(0.0, parsedate_to_datetime(header).timestamp() - now())
        except (TypeError, ValueError):
            pass
    return float(2 ** max(attempt - 1, 0))


class GraphClient:
    """Microsoft Graph calls, one at a time, sent again when Graph says to wait."""

    def __init__(self, http: httpx.Client, token: Callable[[], str], sleep: Callable[[float], None] = time.sleep,
                 attempts: int = 6, max_wait: float = 120.0) -> None:
        self.http = http
        self.token = token
        self.sleep = sleep
        self.attempts = attempts
        self.max_wait = max_wait
        self.session_id: str | None = None
        self._session_item: str | None = None

    def call(self, method: str, path: str, body: dict | None = None, *, content: bytes | None = None,
             content_type: str = "", ok: tuple[int, ...] = (200, 201, 204), missing_ok: bool = False) -> dict | None:
        attempt, renewed = 0, False
        while True:
            headers = {"Authorization": f"Bearer {self.token()}"}
            if self.session_id:
                headers["workbook-session-id"] = self.session_id
            if content is not None:
                headers["Content-Type"] = content_type
            response = self.http.request(method, GRAPH + path, json=body, content=content, headers=headers,
                                         timeout=120.0)
            status = response.status_code
            if status in ok:
                try:
                    return response.json() if response.content else {}
                except ValueError:
                    return {}
            if status == 404 and missing_ok:
                return None
            code = _error_code(response)
            if status in (502, 503) and self.session_id and code not in _WAIT_CODES and not renewed:
                renewed = True
                self._renew_session()
                continue
            attempt += 1
            if status in _RETRY_STATUSES and attempt < self.attempts:
                wait = retry_after(response, attempt)
                if wait > self.max_wait:
                    raise GraphError(status, code, f"Microsoft Graph asked to wait {math.ceil(wait)} seconds; "
                                                   "push again later")
                self.sleep(wait)
                continue
            message = _error_message(response)
            raise GraphError(status, code, f"Microsoft Graph answered {status}" + (f": {message}" if message else ""))

    # -- OneDrive

    def drive(self) -> dict:
        return self.call("GET", "/me/drive?$select=id,driveType,webUrl")

    def item(self, item_id: str) -> dict | None:
        return self.call("GET", f"/me/drive/items/{_q(item_id)}?$select=id,name,webUrl,file,folder", missing_ok=True)

    def item_by_path(self, path: str) -> dict | None:
        segments = "/".join(_q(p) for p in path.split("/"))
        return self.call("GET", f"/me/drive/root:/{segments}?$select=id,name,webUrl,file,folder", missing_ok=True)

    def create_folder(self, name: str) -> dict:
        try:
            return self.call("POST", "/me/drive/root/children",
                             {"name": name, "folder": {}, "@microsoft.graph.conflictBehavior": "fail"}, ok=(201,))
        except GraphError as exc:
            if exc.status != 409:
                raise
            found = self.item_by_path(name)  # made a moment ago by someone else
            if found is None:
                raise
            return found

    def upload(self, folder_id: str, name: str, data: bytes) -> dict:
        return self.call("PUT", f"/me/drive/items/{_q(folder_id)}:/{_q(name)}:/content", content=data,
                         content_type=XLSX_TYPE, ok=(200, 201))

    # -- workbook

    def _wb(self, item_id: str) -> str:
        return f"/me/drive/items/{_q(item_id)}/workbook"

    def _range(self, item_id: str, sheet_id: str, address: str) -> str:
        if not _ADDRESS.match(address):
            raise ValueError(f"unexpected range address {address!r}")
        return f"{self._wb(item_id)}/worksheets/{_q(sheet_id)}/range(address='{address}')"

    def open_session(self, item_id: str) -> None:
        self._session_item, self.session_id = item_id, None
        reply = self.call("POST", f"{self._wb(item_id)}/createSession", {"persistChanges": True}, ok=(200, 201))
        self.session_id = (reply or {}).get("id") or None

    def _renew_session(self) -> None:
        self.session_id = None
        if self._session_item:
            self.open_session(self._session_item)

    def close_session(self) -> None:
        if self.session_id and self._session_item:
            try:
                self.call("POST", f"{self._wb(self._session_item)}/closeSession", {})
            except (GraphError, httpx.HTTPError):
                pass  # it expires by itself after a few idle minutes
        self.session_id, self._session_item = None, None

    def worksheets(self, item_id: str) -> list[dict]:
        return self.call("GET", f"{self._wb(item_id)}/worksheets?$select=id,name").get("value", [])

    def add_worksheet(self, item_id: str, name: str) -> dict:
        return self.call("POST", f"{self._wb(item_id)}/worksheets/add", {"name": name}, ok=(200, 201))

    def used_range(self, item_id: str, sheet_id: str) -> str:
        reply = self.call("GET", f"{self._wb(item_id)}/worksheets/{_q(sheet_id)}/usedRange?$select=address")
        return str(reply.get("address") or "A1").rsplit("!", 1)[-1].replace("$", "")

    def clear(self, item_id: str, sheet_id: str, address: str) -> None:
        self.call("POST", f"{self._range(item_id, sheet_id, address)}/clear", {"applyTo": "All"})

    def update_range(self, item_id: str, sheet_id: str, address: str, body: dict) -> None:
        self.call("PATCH", self._range(item_id, sheet_id, address), body)

    def font(self, item_id: str, sheet_id: str, address: str, body: dict) -> None:
        self.call("PATCH", f"{self._range(item_id, sheet_id, address)}/format/font", body)

    def autofit(self, item_id: str, sheet_id: str, address: str) -> None:
        self.call("POST", f"{self._range(item_id, sheet_id, address)}/format/autofitColumns")


# -- the workbook file ------------------------------------------------------------------------

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def empty_workbook(sheet_name: str) -> bytes:
    """A valid .xlsx with one empty worksheet, from the standard library (SpreadsheetML in a zip)."""
    parts = {
        "[Content_Types].xml": (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '</Types>'),
        "_rels/.rels": (
            f'<Relationships xmlns="{_PKG_REL}">'
            f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>'),
        "xl/workbook.xml": (
            f'<workbook xmlns="{_MAIN}" xmlns:r="{_REL}"><sheets>'
            f'<sheet name="{escape(sheet_name, {chr(34): "&quot;"})}" sheetId="1" r:id="rId1"/>'
            '</sheets></workbook>'),
        "xl/_rels/workbook.xml.rels": (
            f'<Relationships xmlns="{_PKG_REL}">'
            f'<Relationship Id="rId1" Type="{_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
            f'<Relationship Id="rId2" Type="{_REL}/styles" Target="styles.xml"/>'
            '</Relationships>'),
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{_MAIN}"><sheetData/></worksheet>',
        "xl/styles.xml": (
            f'<styleSheet xmlns="{_MAIN}">'
            '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="2"><fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
            '</styleSheet>'),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, xml in parts.items():
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, _HEAD + xml)
    return buffer.getvalue()


def workbook_name(tenant_id: str, company_name: str = "") -> str:
    """``Cobalt Ridge (qbo-123).xlsx``: the company's name for people, the tenant id so two companies
    with one name never share a workbook. Characters OneDrive refuses become dashes."""
    label = re.sub(r"\s+", " ", _BAD_FILE_CHARS.sub("-", company_name or "")).strip(" .")[:80]
    return f"{label} ({tenant_id}).xlsx" if label else f"{tenant_id}.xlsx"


# -- what goes on each sheet ------------------------------------------------------------------


@dataclass
class SheetData:
    name: str
    title: str
    note: str
    columns: list[tuple[str, str]]  # (heading, "text" | "money" | "percent")
    rows: list[list] = field(default_factory=list)


def safe_text(text: str) -> str:
    """Text that Excel would read as a formula gets a leading apostrophe (see the module docstring)."""
    return "'" + text if text.startswith(FORMULA_START) else text


def _cell(value, kind: str):
    if value is None:
        return ""
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        number = float(value)
        if kind == "text":
            return safe_text(str(value))
        return number if math.isfinite(number) else ""
    if isinstance(value, (date, datetime)):
        value = value.isoformat()
    return safe_text(str(value))


def _number_format(kind: str) -> str:
    return {"money": MONEY_FORMAT, "percent": PERCENT_FORMAT}.get(kind, TEXT_FORMAT)


def sheet_grid(sheet: SheetData, pushed_at: str) -> tuple[list[list], list[list]]:
    """The values and number formats of a whole sheet, from A1."""
    width = max(len(sheet.columns), 1)
    pad = [""] * (width - 1)
    note = f"{sheet.note} Last pushed {pushed_at}.".strip()
    values = [[safe_text(sheet.title)] + pad, [safe_text(note)] + pad, [""] * width,
              ([safe_text(name) for name, _ in sheet.columns] or [""])]
    formats = [[TEXT_FORMAT] * width for _ in range(HEADER_ROW)]
    kinds = [kind for _, kind in sheet.columns]
    row_format = [_number_format(kind) for kind in kinds]
    for row in sheet.rows:
        values.append([_cell(value, kind) for value, kind in zip(row, kinds)])
        formats.append(list(row_format))
    return values, formats


def column_letter(n: int) -> str:
    letters = ""
    while n > 0:
        n, rest = divmod(n - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def write_sheet(client: GraphClient, item_id: str, sheet_id: str, values: list[list], formats: list[list],
                clear: str | None = None) -> None:
    if clear:
        client.clear(item_id, sheet_id, clear)
    width = len(values[0])
    last = column_letter(width)
    step = max(1, CELLS_PER_WRITE // width)
    for start in range(0, len(values), step):
        chunk = values[start:start + step]
        address = f"A{start + 1}:{last}{start + len(chunk)}"
        # Number formats first, so text cells are already text when their values arrive.
        client.update_range(item_id, sheet_id, address, {"numberFormat": formats[start:start + step]})
        client.update_range(item_id, sheet_id, address, {"values": chunk})
    client.font(item_id, sheet_id, "A1", {"bold": True, "size": 14})
    client.font(item_id, sheet_id, f"A{HEADER_ROW}:{last}{HEADER_ROW}", {"bold": True})
    client.autofit(item_id, sheet_id, f"A{HEADER_ROW}:{last}{len(values)}")


def find_or_create_workbook(client: GraphClient, name: str, item_id: str | None,
                            first_sheet: str) -> tuple[dict, bool]:
    """The company's workbook: by its id from the last push (it may have been moved or renamed),
    else ``Yoraito/<name>``, else a new empty one there. Returns the drive item and whether it is new."""
    if item_id:
        item = client.item(item_id)
        if item and "file" in item:
            return item, False
    item = client.item_by_path(f"{FOLDER}/{name}")
    if item:
        if "file" not in item:
            raise MicrosoftError(f"OneDrive has a folder called {FOLDER}/{name}; rename it so the workbook can be made")
        return item, False
    folder = client.item_by_path(FOLDER) or client.create_folder(FOLDER)
    if "folder" not in folder:
        raise MicrosoftError(f"OneDrive has a file called {FOLDER} where yoraito-sync keeps its folder; rename it")
    item = client.upload(folder["id"], name, empty_workbook(first_sheet))
    if not item.get("webUrl"):  # the upload's reply is a driveItem; ask again if it came without the link
        item = client.item(item["id"]) or item
    return item, True


def push_workbook(client: GraphClient, sheets: list[SheetData], *, workbook: str, state: dict,
                  pushed_at: str) -> dict:
    """Write every sheet into the company's workbook.

    ``state`` is this company's record from the last push (the workbook's id, and the rows and
    columns each sheet got, which are cleared before the new values go in); it is updated here
    and the caller saves it, also when the push fails part way.
    """
    if not sheets:
        raise ValueError("nothing to push")
    if client.drive().get("driveType") == "personal":
        raise MicrosoftError(PERSONAL_ONEDRIVE)
    item, created = find_or_create_workbook(client, workbook, state.get("item_id"), sheets[0].name)
    if state.get("item_id") != item["id"]:
        state.clear()
        state["item_id"] = item["id"]
    state["name"], state["url"] = item.get("name") or workbook, item.get("webUrl") or ""
    written: dict = state.setdefault("sheets", {})
    results = []
    client.open_session(item["id"])
    try:
        existing = {ws["name"].casefold(): ws for ws in client.worksheets(item["id"])}
        for sheet in sheets:
            worksheet, clear = existing.get(sheet.name.casefold()), None
            previous = written.get(sheet.name)
            if worksheet is None:
                worksheet = client.add_worksheet(item["id"], sheet.name)
            elif previous:
                clear = f"A1:{column_letter(previous['columns'])}{previous['rows']}"
            elif not created:
                clear = client.used_range(item["id"], worksheet["id"])
            values, formats = sheet_grid(sheet, pushed_at)
            size = {"rows": len(values), "columns": len(values[0])}
            # Until this sheet is written, the next push must clear whichever area is bigger.
            written[sheet.name] = {k: max(v, (previous or {}).get(k, 0)) for k, v in size.items()}
            write_sheet(client, item["id"], worksheet["id"], values, formats, clear)
            written[sheet.name] = size
            results.append({"sheet": sheet.name, "rows": len(sheet.rows)})
    finally:
        client.close_session()
    return {"workbook_id": item["id"], "name": state["name"], "url": state["url"], "created": created,
            "sheets": results}


# -- the tables -------------------------------------------------------------------------------

_TB_KINDS = {"Currency.Type": "money"}


def trial_balance_sheet(rows: list[dict], *, as_of: str, currency: str, snapshot_id: str) -> SheetData:
    """The trial balance in the template's columns (``Key`` is the account id), with a total row."""
    columns = [(excel.TB_DISPLAY_NAMES[c], _TB_KINDS.get(t, "text")) for c, t in excel.TB_COLUMNS]
    body, debit, credit = [], Decimal(0), Decimal(0)
    for r in rows:
        d, c = r["debit"] or Decimal(0), r["credit"] or Decimal(0)
        record = {**r, "debit": d, "credit": c, "net": d - c}
        body.append([record.get(name) for name, _ in excel.TB_COLUMNS])
        debit, credit = debit + d, credit + c
    total = {"account_name": "Total", "debit": debit, "credit": credit, "net": debit - credit}
    body.append([total.get(name) for name, _ in excel.TB_COLUMNS])
    title = f"Trial balance as of {as_of}" + (f" ({currency})" if currency else "")
    return SheetData(templates.TEMPLATES["trial-balance"].sheet, title,
                     f"From yoraito-sync, trial balance snapshot {snapshot_id}.", columns, body)


def table_sheet(template: templates.Template, table: dict | None) -> SheetData:
    """A report or analysis table (``report_tables``/``analysis_tables``), as the template's sheet."""
    if table is None:
        return SheetData(template.sheet, template.title,
                         "No data for this table yet: sync the company, then push again.", [("Line", "text")])
    columns = [(c["name"], c.get("type", "text")) for c in table["columns"]]
    rows = [[row.get(name) for name, _ in columns] for row in table["rows"]]
    start, end, currency = table.get("start_date"), table.get("end_date"), table.get("currency")
    title = template.title + (f", {start} to {end}" if start and end else "") + (f" ({currency})" if currency else "")
    note = (f"From yoraito-sync, report snapshot {table['snapshot_id']}." if table.get("snapshot_id")
            else "Computed by yoraito-sync from the synced ledger.")
    return SheetData(template.sheet, title, note, columns, rows)


def template_sheets(store: SnapshotStore, tenant_id: str, template_ids: list[str], *, through: date,
                    fiscal_start_month: int) -> list[SheetData]:
    """The latest trial balance first, then each chosen template's table, as the Power Query
    templates and the daemon's ``/reports`` and ``/tables`` routes shape them."""
    info, table = store.read(tenant_id, "trial_balance")
    rows = table.to_pylist()
    sheets = [trial_balance_sheet(rows, as_of=info.params.get("as_of", ""), snapshot_id=info.snapshot_id,
                                  currency=rows[0]["currency"] if rows else "")]
    for template_id in dict.fromkeys(template_ids):
        template = templates.TEMPLATES[template_id]
        if template_id == "trial-balance":
            continue
        try:
            if template.table:
                data = analysis_tables.analysis_table(store, tenant_id, template.table, through, fiscal_start_month)
            else:
                data = report_tables.report_table(store, tenant_id, template.report)
        except (KeyError, ValueError):
            data = None
        sheets.append(table_sheet(template, data))
    return sheets


def pick_templates(requested: list[str] | None, tenant_id: str | None = None) -> list[str]:
    """Template ids to push: the trial balance always, first; ``all`` for every template that
    ``tenant_id`` has data for (a consolidation group: its trial balance, P&L and balance sheet)."""
    chosen: list[str] = []
    for item in requested or []:
        chosen += [t.strip() for t in str(item).split(",") if t.strip()]
    if "all" in chosen:
        chosen = templates.default_templates(tenant_id or "")
    unknown = [t for t in chosen if t not in templates.TEMPLATES]
    if unknown:
        raise ValueError(f"unknown template(s): {', '.join(unknown)}")
    chosen = list(dict.fromkeys(["trial-balance", *chosen]))
    return templates.check_for_tenant(chosen, tenant_id) if tenant_id else chosen


# -- background pushes --------------------------------------------------------------------------


class PushRunner:
    """Pushes in background threads, one at a time per company."""

    def __init__(self) -> None:
        self._running: set[str] = set()
        self._lock = threading.Lock()

    def is_running(self, tenant_id: str) -> bool:
        with self._lock:
            return tenant_id in self._running

    def run(self, tenant_id: str, job: Callable[[], object], wait: bool = False) -> bool:
        """Start ``job``. False when a push for this company is already running."""
        with self._lock:
            if tenant_id in self._running:
                return False
            self._running.add(tenant_id)

        def work():
            try:
                job()
            finally:
                with self._lock:
                    self._running.discard(tenant_id)

        if wait:
            work()
        else:
            threading.Thread(target=work, name=f"excel-online-{tenant_id}", daemon=True).start()
        return True


def utc_stamp(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M UTC")
