"""Excel desktop: Power Query reading from the daemon.

The workbook holds two queries:

* ``YoraitoKey``: a text parameter holding the per-install key. Rotating the
  key means pasting the new one here.
* the data query: ``Web.Contents`` against 127.0.0.1 with the key in the
  ``X-Yoraito-Key`` header. Excel only allows custom headers on anonymous
  connections, which is what a loopback source with its own key needs.

Data, then Refresh All, pulls the latest snapshot. Excel for the web cannot
reach 127.0.0.1, so it gets pushed data (Microsoft Graph) instead.
"""

from __future__ import annotations

import re

_KEY = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
_TENANT = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")

TB_COLUMNS = [
    ("account_code", "type text"),
    ("account_name", "type text"),
    ("account_type", "type text"),
    ("debit", "Currency.Type"),
    ("credit", "Currency.Type"),
    ("net", "Currency.Type"),
    ("account_id", "type text"),
    ("source_ref", "type text"),
]


def key_parameter_m(install_key: str) -> str:
    if not _KEY.match(install_key):
        raise ValueError("unexpected install key format")
    return f'"{install_key}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]'


def trial_balance_m(tenant_id: str, port: int = 8765, key_query: str = "YoraitoKey") -> str:
    if not _TENANT.match(tenant_id):
        raise ValueError("invalid tenant id")
    names = ", ".join(f'"{c}"' for c, _ in TB_COLUMNS)
    types = ", ".join(f'{{"{c}", {t}}}' for c, t in TB_COLUMNS)
    return f"""let
    Response = Web.Contents("http://127.0.0.1:{port}", [
        RelativePath = "api/v1/tenants/{tenant_id}/trial-balance",
        Headers = [#"X-Yoraito-Key" = {key_query}, Accept = "application/json"],
        ManualStatusHandling = {{401, 403, 404}}
    ]),
    Status = Value.Metadata(Response)[Response.Status],
    Body = Json.Document(Response),
    Checked = if Status = 200 then Body
        else error Error.Record("Yoraito", "yoraito-sync answered " & Text.From(Status) & ": " & (try Body[error] otherwise "request failed")),
    Rows = Table.FromRecords(Checked[rows], {{{names}}}, MissingField.UseNull),
    Typed = Table.TransformColumnTypes(Rows, {{{types}}})
in
    Typed"""
