"""Google Sheets: the daemon writes into the sheet through the Sheets API.

Apps Script runs on Google's servers and cannot reach 127.0.0.1, so the
PRD's sidebar cannot pull from the daemon. The daemon pushes instead.

* Login: Google's desktop-app flow. Loopback redirect to
  ``http://127.0.0.1:<port>/oauth/google/callback`` with PKCE (S256), which
  Google requires for desktop apps.
* Scope: ``drive.file`` only. Google classes it as non-sensitive: the app can
  open only files it created or the user picked for it, not the rest of the
  user's Drive. The broader ``spreadsheets`` and ``drive`` scopes need
  Google's verification (``drive`` is restricted).
* Writing: account names come from the source system, so data cells are
  written with ``valueInputOption=RAW`` and a name like ``=IMPORTXML(...)``
  stays text. Only formulas this module builds (drill links, totals) go in
  with ``USER_ENTERED``.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from decimal import Decimal
from urllib.parse import urlencode

import httpx

from yoraito_core.secretstore import SecretStore

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SHEETS_API = "https://sheets.googleapis.com/v4/spreadsheets"
SCOPE = "https://www.googleapis.com/auth/drive.file"
SHEET_TITLE = "Trial Balance"
SECRET_ENTRY = "google:connection"
MONEY_FORMAT = "#,##0.00;(#,##0.00);-"


class GoogleError(Exception):
    pass


def authorize_url(client_id: str, redirect_uri: str, state: str, code_challenge: str) -> str:
    return AUTH_URL + "?" + urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
        }
    )


class GoogleAuth:
    """Refresh token in the keychain, access token in memory."""

    def __init__(self, client_id: str, client_secret: str, store: SecretStore, http: httpx.Client,
                 clock: Callable[[], float] = time.time) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.store = store
        self.http = http
        self.clock = clock
        self._access: tuple[str, float] | None = None
        self._lock = threading.Lock()

    def connected(self) -> bool:
        return self.store.get(SECRET_ENTRY) is not None

    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> None:
        response = self.http.post(TOKEN_URL, data={
            "code": code,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        })
        if response.status_code != 200:
            raise GoogleError(f"Google token endpoint returned {response.status_code}")
        body = response.json()
        if "refresh_token" not in body:
            raise GoogleError("Google returned no refresh token")
        granted = set(body.get("scope", SCOPE).split())
        if SCOPE not in granted:
            raise GoogleError("drive.file access was not granted")
        self.store.set(SECRET_ENTRY, json.dumps({"refresh_token": body["refresh_token"]}))
        self._access = (body["access_token"], self.clock() + float(body.get("expires_in", 3600)))

    def access_token(self) -> str:
        with self._lock:
            if self._access and self._access[1] - 120 > self.clock():
                return self._access[0]
            raw = self.store.get(SECRET_ENTRY)
            if raw is None:
                raise GoogleError("Google is not connected")
            response = self.http.post(TOKEN_URL, data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": json.loads(raw)["refresh_token"],
                "grant_type": "refresh_token",
            })
            if response.status_code != 200:
                raise GoogleError(f"Google refresh failed with {response.status_code}; connect again")
            body = response.json()
            self._access = (body["access_token"], self.clock() + float(body.get("expires_in", 3600)))
            return self._access[0]


class SheetsClient:
    def __init__(self, http: httpx.Client, token: Callable[[], str]) -> None:
        self.http = http
        self.token = token

    def _call(self, method: str, url: str, body: dict | None = None) -> dict:
        response = self.http.request(method, url, json=body,
                                     headers={"Authorization": f"Bearer {self.token()}"}, timeout=60.0)
        if response.status_code != 200:
            try:
                message = response.json().get("error", {}).get("message", "")
            except ValueError:
                message = ""
            raise GoogleError(f"Sheets API {response.status_code}: {message}")
        return response.json()

    def create(self, title: str, sheet_title: str) -> dict:
        return self._call("POST", SHEETS_API, {
            "properties": {"title": title},
            "sheets": [{"properties": {"title": sheet_title}}],
        })

    def get(self, spreadsheet_id: str) -> dict:
        return self._call("GET", f"{SHEETS_API}/{spreadsheet_id}?fields=spreadsheetId,spreadsheetUrl,sheets.properties")

    def batch_update(self, spreadsheet_id: str, requests: list[dict]) -> dict:
        return self._call("POST", f"{SHEETS_API}/{spreadsheet_id}:batchUpdate", {"requests": requests})

    def clear(self, spreadsheet_id: str, ranges: list[str]) -> dict:
        return self._call("POST", f"{SHEETS_API}/{spreadsheet_id}/values:batchClear", {"ranges": ranges})

    def write(self, spreadsheet_id: str, data: list[dict], input_option: str) -> dict:
        return self._call("POST", f"{SHEETS_API}/{spreadsheet_id}/values:batchUpdate",
                          {"valueInputOption": input_option, "data": data})


def _sheet_id(meta: dict, title: str) -> int | None:
    for sheet in meta.get("sheets", []):
        if sheet["properties"]["title"] == title:
            return sheet["properties"]["sheetId"]
    return None


def _hyperlink(url: str, label: str) -> str:
    # Double any quote so a value cannot end the string and add formula text.
    return f'=HYPERLINK("{url.replace(chr(34), chr(34) * 2)}", "{label.replace(chr(34), chr(34) * 2)}")'


def _num(value: Decimal | None) -> float:
    return float(value or 0)


def push_trial_balance(client: SheetsClient, rows: list[dict], *, tenant_id: str, snapshot_id: str,
                       as_of: str, currency: str, drill_base: str, spreadsheet_id: str | None = None,
                       company_name: str = "") -> dict:
    """Write one trial balance snapshot to its tab. Returns the spreadsheet id and URL."""
    if spreadsheet_id:
        meta = client.get(spreadsheet_id)
        sheet_id = _sheet_id(meta, SHEET_TITLE)
        if sheet_id is None:
            reply = client.batch_update(spreadsheet_id, [{"addSheet": {"properties": {"title": SHEET_TITLE}}}])
            sheet_id = reply["replies"][0]["addSheet"]["properties"]["sheetId"]
    else:
        title = f"Yoraito - {company_name or tenant_id} - Trial Balance"
        meta = client.create(title, SHEET_TITLE)
        spreadsheet_id = meta["spreadsheetId"]
        sheet_id = meta["sheets"][0]["properties"]["sheetId"]

    tab = f"'{SHEET_TITLE}'"
    header = [
        [f"Trial balance as of {as_of} ({currency})"],
        [f"Source: QuickBooks Online - snapshot {snapshot_id}"],
        [],
        ["Account code", "Account", "Type", "Debit", "Credit", "Net", "Source"],
    ]
    body = [
        [r.get("account_code") or "", r["account_name"], r.get("account_type") or "",
         _num(r["debit"]), _num(r["credit"]), _num((r["debit"] or 0) - (r["credit"] or 0))]
        for r in rows
    ]
    first, last = 5, 4 + len(rows)
    links = [[_hyperlink(f"{drill_base}/drill/tb/{tenant_id}/{snapshot_id}/{r['account_id']}", "open")] for r in rows]
    total_row = last + 1
    totals = [["Total", "", "", f"=SUM(D{first}:D{last})", f"=SUM(E{first}:E{last})", f"=SUM(F{first}:F{last})"]]

    client.clear(spreadsheet_id, [f"{tab}!A1:Z"])
    client.write(spreadsheet_id, [{"range": f"{tab}!A1", "values": header + body}], "RAW")
    formula_data = [{"range": f"{tab}!A{total_row}", "values": totals}]
    if rows:
        formula_data.append({"range": f"{tab}!G{first}", "values": links})
    client.write(spreadsheet_id, formula_data, "USER_ENTERED")
    client.batch_update(spreadsheet_id, [
        {"repeatCell": {
            "range": {"sheetId": sheet_id, "startRowIndex": first - 1, "endRowIndex": total_row,
                      "startColumnIndex": 3, "endColumnIndex": 6},
            "cell": {"userEnteredFormat": {"numberFormat": {"type": "NUMBER", "pattern": MONEY_FORMAT}}},
            "fields": "userEnteredFormat.numberFormat",
        }},
        {"repeatCell": {
            "range": {"sheetId": sheet_id, "startRowIndex": 3, "endRowIndex": 4},
            "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
            "fields": "userEnteredFormat.textFormat.bold",
        }},
        {"updateSheetProperties": {
            "properties": {"sheetId": sheet_id, "gridProperties": {"frozenRowCount": 4}},
            "fields": "gridProperties.frozenRowCount",
        }},
    ])
    return {
        "spreadsheet_id": spreadsheet_id,
        "url": meta.get("spreadsheetUrl") or f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit",
        "rows": len(rows),
    }
