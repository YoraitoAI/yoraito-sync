"""Google Sheets: the daemon writes into the sheet through the Sheets API.

Apps Script runs on Google's servers and cannot reach 127.0.0.1, so the
A Sheets sidebar cannot pull from the daemon. The daemon pushes instead.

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
* Target: a push writes into the spreadsheet given in the request, else the
  one chosen for the company with Google Picker, else a new one.

Google Picker (choosing an existing sheet). What this relies on, from Google's
documentation (checked 11 Nov 2026):

* https://developers.google.com/workspace/drive/api/guides/api-specific-auth:
  ``drive.file`` covers files "that you open with an app or that the user
  shares with an app while using the Google Picker API". Picking a sheet is
  what lets this app open a sheet it did not create.
* https://developers.google.com/workspace/drive/picker/guides/web-picker: the
  page loads ``https://apis.google.com/js/api.js`` and ``gapi.load('picker')``;
  it needs an API key (``setDeveloperKey``), the Cloud project number as the
  app id (``setAppId``, "to allow the app to access the user's files") and an
  OAuth access token with the ``drive.file`` scope (``setOAuthToken``). The
  Picker "renders in an iframe hosted on docs.google.com". The key's API
  restriction should be the Google Picker API; a website restriction must also
  list ``https://docs.google.com/*``. The callback gets
  ``data[google.picker.Response.ACTION]`` (``google.picker.Action.PICKED``)
  and ``data[google.picker.Response.DOCUMENTS]``.
* https://developers.google.com/workspace/drive/picker/reference/picker.pickerbuilder:
  ``setOrigin`` "should be set to the window.location.protocol + '//' +
  window.location.host"; ``setAppId`` "Sets the Id of the application needing
  to access the user's files via the Drive API".
* https://developers.google.com/workspace/drive/picker/reference/picker.viewid:
  ``ViewId.SPREADSHEETS`` is "Google Drive Spreadsheets";
  ``DocsView(viewId).setMimeTypes`` narrows it to native Google Sheets, the
  only kind the Sheets API writes.

The access token reaches the page through ``POST /api/v1/google/picker-token``
on the daemon's own origin (install key or session cookie), never in the HTML.
The app id is the project number of the project that holds
``google_client_id``, so the file is granted to the same app whose refresh
token the daemon keeps. The page's Content-Security-Policy allows scripts only
from the daemon and ``apis.google.com``, frames only from
``docs.google.com``, and fetches only to the daemon. Loaded in Chrome on
11 Nov 2026 (with a made-up key and token), the page fetched ``api.js`` and
the picker modules from ``apis.google.com/_/scs/...`` and opened the
``docs.google.com/picker`` frame with no CSP violation. The Picker adds a
``<style>`` element and the page uses style attributes, so styles (not
scripts) may be inline.
"""

from __future__ import annotations

import html
import json
import re
import threading
import time
from collections.abc import Callable
from decimal import Decimal
from urllib.parse import urlencode

import httpx

from yoraito_core.secretstore import SecretStore

from . import systems

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SHEETS_API = "https://sheets.googleapis.com/v4/spreadsheets"
SCOPE = "https://www.googleapis.com/auth/drive.file"
SHEET_TITLE = "Trial Balance"
SECRET_ENTRY = "google:connection"
MONEY_FORMAT = "#,##0.00;(#,##0.00);-"


class GoogleError(Exception):
    pass


def authorize_url(client_id: str, redirect_uri: str, state: str, code_challenge: str = "") -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "state": state,
        "access_type": "offline",
        "prompt": "consent",
    }
    if code_challenge:
        params["code_challenge"] = code_challenge
        params["code_challenge_method"] = "S256"
    return AUTH_URL + "?" + urlencode(params)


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
        return self._call("GET", f"{SHEETS_API}/{spreadsheet_id}"
                                 "?fields=spreadsheetId,spreadsheetUrl,properties.title,sheets.properties")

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
                       company_name: str = "", source_system: str = "") -> dict:
    """Write one trial balance snapshot to its tab. Returns the spreadsheet id and URL.

    ``source_system`` is the provider the rows came from (``quickbooks``, ``xero``, ...,
    ``consolidation`` for a group), named on the sheet's second row."""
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
        [f"Source: {systems.name(source_system)} - snapshot {snapshot_id}" if source_system
         else f"Snapshot {snapshot_id}"],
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


# -- Google Picker -------------------------------------------------------------------------------

SPREADSHEET_ID = re.compile(r"^[A-Za-z0-9_-]{10,200}$")
PICKER_LOADER = "https://apis.google.com/js/api.js"
PICKER_CSP = "; ".join([
    "default-src 'none'",
    "script-src 'self' https://apis.google.com",
    "frame-src https://docs.google.com",
    "connect-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'none'",
])


def picker_page(tenant_id: str, company_name: str = "") -> str:
    """The page that opens Google Picker. It holds no key and no token: its script asks the daemon."""
    label = html.escape(company_name or tenant_id)
    return (
        "<!doctype html><meta charset=utf-8><title>Choose a Google Sheet</title>"
        f"<body data-tenant=\"{html.escape(tenant_id, quote=True)}\" "
        "style='font-family:system-ui;max-width:40rem;margin:3rem auto;padding:0 1rem'>"
        "<h1 style='font-size:1.3rem'>Choose a Google Sheet</h1>"
        f"<p>Pick the spreadsheet that {label}'s trial balance should go into. yoraito-sync can open "
        "that spreadsheet, and the ones it created, but nothing else in your Drive.</p>"
        "<p id=status role=status>Loading Google Picker...</p>"
        "<p><button id=open type=button hidden>Choose a spreadsheet</button></p>"
        f"<script src=\"{PICKER_LOADER}\"></script>"
        "<script src=\"/sheets/pick.js\"></script>"
    )


PICKER_JS = """\
"use strict";
(function () {
  var tenant = document.body.getAttribute("data-tenant");
  var status = document.getElementById("status");
  var button = document.getElementById("open");
  var config = null;

  function say(text) { status.textContent = text; }

  function post(path, body) {
    return fetch(path, {
      method: "POST",
      credentials: "same-origin",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body || {})
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) {
          throw new Error(data.detail || data.error || ("yoraito-sync answered " + response.status));
        }
        return data;
      });
    });
  }

  function picked(data) {
    var action = data[google.picker.Response.ACTION];
    if (action === google.picker.Action.CANCEL) {
      say("Nothing was chosen. Click the button to try again.");
      return;
    }
    if (action !== google.picker.Action.PICKED) { return; }
    var doc = data[google.picker.Response.DOCUMENTS][0];
    say("Saving your choice...");
    post("/api/v1/tenants/" + encodeURIComponent(tenant) + "/sheets/target",
         {spreadsheet_id: doc[google.picker.Document.ID]})
      .then(function (saved) {
        say("Done. Pushes for this company now write into \u201c" + (saved.title || saved.spreadsheet_id) +
            "\u201d. You can close this tab.");
      })
      .catch(function (error) { say("Could not save the choice: " + error.message); });
  }

  function show() {
    var view = new google.picker.DocsView(google.picker.ViewId.SPREADSHEETS)
      .setMimeTypes("application/vnd.google-apps.spreadsheet");
    new google.picker.PickerBuilder()
      .addView(view)
      .setOAuthToken(config.access_token)
      .setDeveloperKey(config.developer_key)
      .setAppId(config.app_id)
      .setOrigin(window.location.protocol + "//" + window.location.host)
      .setCallback(picked)
      .build()
      .setVisible(true);
  }

  if (typeof gapi === "undefined") {
    say("Google's Picker script did not load. Check the internet connection, then reload this page.");
    return;
  }
  post("/api/v1/google/picker-token").then(function (data) {
    config = data;
    gapi.load("picker", {
      callback: function () {
        button.hidden = false;
        button.addEventListener("click", show);
        say("Choose the spreadsheet in Google's window.");
        show();
      },
      onerror: function () { say("Google Picker could not load. Reload this page to try again."); }
    });
  }).catch(function (error) { say("Could not start: " + error.message); });
})();
"""
