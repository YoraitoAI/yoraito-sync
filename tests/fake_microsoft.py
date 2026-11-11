"""A fake Microsoft identity platform and Microsoft Graph (OneDrive files and the Excel API) for tests.

It keeps a small OneDrive in memory: folders, uploaded files and, per workbook, its worksheets
with their cells' values and number formats. Every request is recorded, so tests can check
what was sent and in which order.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from urllib.parse import parse_qs

import httpx

LOGIN_HOST = "login.microsoftonline.com"
GRAPH_HOST = "graph.microsoft.com"
_RANGE = re.compile(r"^range\(address='([A-Z]+)([0-9]+)(?::([A-Z]+)([0-9]+))?'\)$")


def column_number(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


class FakeMicrosoft:
    def __init__(self, drive_type: str = "business") -> None:
        self.requests: list[httpx.Request] = []
        self.token_forms: list[dict] = []
        self.drive_type = drive_type
        self.refresh_count = 0
        self.issued_refresh = ""
        self.scope = "Files.ReadWrite User.Read profile openid email"
        self.items: dict[str, dict] = {}  # id: driveItem (+ "path")
        self.workbooks: dict[str, dict] = {}  # item id: {"sheets": [{"id", "name", "cells": {(r, c): {...}}}]}
        self.calls: list[tuple[str, str, dict | None]] = []  # (method, Graph path, JSON body), Excel calls only
        self.sessions_opened = 0
        # answers to give instead, once each, to the first request with that method and path fragment
        self.fail_next: list[tuple[str, str, int, dict, dict]] = []
        self._next_id = 0

    # -- helpers for tests

    def new_id(self, prefix: str) -> str:
        self._next_id += 1
        return f"{prefix}{self._next_id}"

    def file_named(self, path: str) -> dict | None:
        return next((i for i in self.items.values() if i["path"] == path), None)

    def sheet(self, item_id: str, name: str) -> dict:
        return next(s for s in self.workbooks[item_id]["sheets"] if s["name"] == name)

    def cell(self, item_id: str, sheet: str, address: str) -> dict:
        match = re.match(r"^([A-Z]+)([0-9]+)$", address)
        return self.sheet(item_id, sheet)["cells"].get((int(match[2]), column_number(match[1])), {})

    def fail(self, method: str, path_part: str, status: int, body: dict | None = None,
             headers: dict | None = None) -> None:
        self.fail_next.append((method, path_part, status, body or {}, headers or {}))

    # -- transport

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == LOGIN_HOST:
            return self._token(request)
        path = request.url.path
        assert path.startswith("/v1.0/"), path
        path = path[len("/v1.0"):]
        assert request.headers["authorization"].startswith("Bearer ms-access-")
        for i, (method, end, status, body, headers) in enumerate(self.fail_next):
            if request.method == method and end in path:
                del self.fail_next[i]
                return httpx.Response(status, json=body, headers=headers)
        body = json.loads(request.content) if request.content and request.headers.get(
            "content-type", "").startswith("application/json") else None
        if path == "/me":
            return httpx.Response(200, json={"displayName": "Ada Lovelace", "userPrincipalName": "ada@contoso.example"})
        if path == "/me/drive":
            return httpx.Response(200, json={"id": "drive1", "driveType": self.drive_type})
        if path.startswith("/me/drive/root:/"):
            found = self.file_named(path[len("/me/drive/root:/"):])
            return httpx.Response(200, json=found) if found else self._missing()
        if path == "/me/drive/root/children" and request.method == "POST":
            if self.file_named(body["name"]):
                return httpx.Response(409, json={"error": {"code": "nameAlreadyExists"}})
            folder = {"id": self.new_id("folder"), "name": body["name"], "folder": {"childCount": 0},
                      "path": body["name"]}
            self.items[folder["id"]] = folder
            return httpx.Response(201, json=folder)
        upload = re.match(r"^/me/drive/items/([^/:]+):/(.+):/content$", path)
        if upload and request.method == "PUT":
            parent = self.items[upload[1]]
            item = {"id": self.new_id("item"), "name": upload[2], "file": {},
                    "webUrl": f"https://contoso-my.sharepoint.example/{upload[2]}", "path": f"{parent['path']}/{upload[2]}"}
            self.items[item["id"]] = item
            self.workbooks[item["id"]] = {"content_type": request.headers.get("content-type"),
                                          "sheets": [self._sheet(n) for n in _sheet_names(request.content)]}
            return httpx.Response(201, json=item)
        workbook = re.match(r"^/me/drive/items/([^/]+)/workbook/(.*)$", path)
        if workbook:
            return self._workbook(request, workbook[1], workbook[2], body)
        item = re.match(r"^/me/drive/items/([^/]+)$", path)
        if item:
            found = self.items.get(item[1])
            return httpx.Response(200, json=found) if found else self._missing()
        return httpx.Response(400, json={"error": {"code": "unexpected", "message": f"{request.method} {path}"}})

    def _missing(self) -> httpx.Response:
        return httpx.Response(404, json={"error": {"code": "itemNotFound", "message": "The resource could not be found."}})

    def _sheet(self, name: str) -> dict:
        return {"id": "{" + self.new_id("00000000-0001-0000-0000-") + "}", "name": name, "cells": {}}

    def _workbook(self, request: httpx.Request, item_id: str, rest: str, body: dict | None) -> httpx.Response:
        self.calls.append((request.method, rest, body))
        book = self.workbooks[item_id]
        if rest == "createSession":
            assert body == {"persistChanges": True}
            self.sessions_opened += 1
            return httpx.Response(201, json={"id": f"session-{self.sessions_opened}", "persistChanges": True})
        assert request.headers.get("workbook-session-id", "").startswith("session-"), rest
        if rest == "closeSession":
            return httpx.Response(204)
        if rest == "worksheets":
            return httpx.Response(200, json={"value": [{"id": s["id"], "name": s["name"]} for s in book["sheets"]]})
        if rest == "worksheets/add":
            sheet = self._sheet(body["name"])
            book["sheets"].append(sheet)
            return httpx.Response(201, json={"id": sheet["id"], "name": sheet["name"]})
        match = re.match(r"^worksheets/([^/]+)/(.*)$", rest)
        sheet = next(s for s in book["sheets"] if s["id"] == match[1])
        action = match[2]
        if action == "usedRange":
            cells = [k for k, v in sheet["cells"].items() if v.get("value") not in (None, "")]
            if not cells:
                return httpx.Response(200, json={"address": f"'{sheet['name']}'!A1"})
            rows, cols = max(r for r, _ in cells), max(c for _, c in cells)
            return httpx.Response(200, json={"address": f"'{sheet['name']}'!A1:{_letters(cols)}{rows}"})
        target, _, tail = action.partition(")")
        r1, c1, r2, c2 = _bounds(target + ")")
        if tail == "" and request.method == "PATCH":
            for key, prop in (("values", "value"), ("numberFormat", "format"), ("formulas", "formula")):
                if key in body:
                    grid = body[key]
                    assert len(grid) == r2 - r1 + 1 and all(len(row) == c2 - c1 + 1 for row in grid), key
                    for dr, row in enumerate(grid):
                        for dc, value in enumerate(row):
                            if value is not None:
                                sheet["cells"].setdefault((r1 + dr, c1 + dc), {})[prop] = value
            return httpx.Response(200, json={})
        if tail == "/clear":
            for (r, c) in [k for k in sheet["cells"] if r1 <= k[0] <= r2 and c1 <= k[1] <= c2]:
                del sheet["cells"][(r, c)]
            return httpx.Response(200)
        if tail in ("/format/font", "/format/autofitColumns"):
            return httpx.Response(200, json={})
        return httpx.Response(400, json={"error": {"code": "unexpected", "message": rest}})

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.token_forms.append(form)
        assert request.url.path.endswith("/oauth2/v2.0/token")
        assert "client_secret" not in form  # a public client
        if form["grant_type"] == "authorization_code":
            if form.get("code") != "ms-code" or not form.get("code_verifier"):
                return httpx.Response(400, json={"error": "invalid_grant",
                                                 "error_description": "AADSTS70000: The provided value for 'code' is not valid."})
        elif form["grant_type"] == "refresh_token":
            if form.get("refresh_token") != self.issued_refresh:
                return httpx.Response(400, json={"error": "invalid_grant",
                                                 "error_description": "AADSTS700082: The refresh token has expired.\r\nTrace ID: x"})
        self.refresh_count += 1
        self.issued_refresh = f"ms-refresh-{self.refresh_count}"
        return httpx.Response(200, json={"token_type": "Bearer", "access_token": f"ms-access-{self.refresh_count}",
                                         "expires_in": 3599, "scope": self.scope, "refresh_token": self.issued_refresh})


def _letters(n: int) -> str:
    out = ""
    while n:
        n, rest = divmod(n - 1, 26)
        out = chr(65 + rest) + out
    return out


def _bounds(target: str) -> tuple[int, int, int, int]:
    match = _RANGE.match(target)
    assert match, target
    c1, r1 = column_number(match[1]), int(match[2])
    c2, r2 = (column_number(match[3]), int(match[4])) if match[3] else (c1, r1)
    return r1, c1, r2, c2


def _sheet_names(content: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        workbook = archive.read("xl/workbook.xml").decode()
    return re.findall(r'<sheet name="([^"]+)"', workbook)
