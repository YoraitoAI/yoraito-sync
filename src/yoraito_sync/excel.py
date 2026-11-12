"""Excel desktop: Power Query reading from the daemon, and workbook templates.

A workbook holds these queries:

* ``YoraitoKey``: a text parameter holding the per-install key. Rotating the
  key means pasting the new one here.
* ``YoraitoTenant``: a text parameter naming the company (``qbo-<realm>``), so
  one template file can be pointed at another company by changing one value.
* one query per sheet: ``Web.Contents`` against 127.0.0.1 with the key in the
  ``X-Yoraito-Key`` header. Excel only allows custom headers on anonymous
  connections, which is what a loopback source with its own key needs.

Data, then Refresh All, pulls the latest stored data; template workbooks also
refresh when opened. Excel for the web cannot reach 127.0.0.1, so it gets
pushed data (Microsoft Graph) instead: see :mod:`yoraito_sync.graph`.

Templates (see :mod:`yoraito_sync.templates`) are built by driving Excel
itself through COM on Windows (``excel_builder.ps1``), so the file Excel saves
is one Excel wrote.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from importlib import resources
from pathlib import Path

_KEY = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
_TENANT = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_REPORT = re.compile(r"^[A-Za-z]{2,64}$")
_TABLE = re.compile(r"^[a-z][a-z-]{1,63}$")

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

# FastAPI answers errors as {"detail": ...}; the guard in yoraito-core as {"error": ...}.
_ERROR_TEXT = '(try Body[error] otherwise (try Body[detail] otherwise "request failed"))'


def _parameter_m(value: str) -> str:
    return f'"{value}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]'


def key_parameter_m(install_key: str) -> str:
    if not _KEY.match(install_key):
        raise ValueError("unexpected install key format")
    return _parameter_m(install_key)


def tenant_parameter_m(tenant_id: str) -> str:
    if not _TENANT.match(tenant_id):
        raise ValueError("invalid tenant id")
    return _parameter_m(tenant_id)


def _request_m(port: int, relative_path: str, key_query: str) -> str:
    return f"""    Response = Web.Contents("http://127.0.0.1:{port}", [
        RelativePath = {relative_path},
        Headers = [#"X-Yoraito-Key" = {key_query}, Accept = "application/json"],
        ManualStatusHandling = {{401, 403, 404}}
    ]),
    Status = Value.Metadata(Response)[Response.Status],
    Body = Json.Document(Response),
    Checked = if Status = 200 then Body
        else error Error.Record("Yoraito", "yoraito-sync answered " & Text.From(Status) & ": " & {_ERROR_TEXT}),"""


# Headings for the trial balance template; the account id becomes "Key", as on the report sheets.
TB_DISPLAY_NAMES = {
    "account_code": "Account code",
    "account_name": "Account",
    "account_type": "Type",
    "debit": "Debit",
    "credit": "Credit",
    "net": "Net",
    "account_id": "Key",
    "source_ref": "Source",
}


def trial_balance_m(tenant_id: str | None = None, port: int = 8765, key_query: str = "YoraitoKey",
                    tenant_query: str | None = None, display_names: bool = False) -> str:
    """The trial balance, for a fixed tenant or one named by a parameter query."""
    if tenant_query:
        path = f'"api/v1/tenants/" & {tenant_query} & "/trial-balance"'
    else:
        if not tenant_id or not _TENANT.match(tenant_id):
            raise ValueError("invalid tenant id")
        path = f'"api/v1/tenants/{tenant_id}/trial-balance"'
    names = ", ".join(f'"{c}"' for c, _ in TB_COLUMNS)
    types = ", ".join(f'{{"{c}", {t}}}' for c, t in TB_COLUMNS)
    if display_names:
        renames = ", ".join(f'{{"{c}", "{TB_DISPLAY_NAMES[c]}"}}' for c, _ in TB_COLUMNS)
        last = f"""    Typed = Table.TransformColumnTypes(Rows, {{{types}}}),
    Named = Table.RenameColumns(Typed, {{{renames}}})
in
    Named"""
    else:
        last = f"""    Typed = Table.TransformColumnTypes(Rows, {{{types}}})
in
    Typed"""
    return f"""let
{_request_m(port, path, key_query)}
    Rows = Table.FromRecords(Checked[rows], {{{names}}}, MissingField.UseNull),
{last}"""


def _shaped_m(path: str, port: int, key_query: str) -> str:
    """A table the daemon has already shaped: it lists the columns and says
    which are money or percentages, so one query fits every report and analysis."""
    return f"""let
{_request_m(port, path, key_query)}
    Names = List.Transform(Checked[columns], each [name]),
    Rows = Table.FromRecords(Checked[rows], Names, MissingField.UseNull),
    Types = List.Transform(Checked[columns], each {{[name],
        if [type] = "money" then Currency.Type else if [type] = "percent" then type number else type text}}),
    Typed = Table.TransformColumnTypes(Rows, Types)
in
    Typed"""


def report_m(report_name: str, port: int = 8765, key_query: str = "YoraitoKey",
             tenant_query: str = "YoraitoTenant") -> str:
    """Any stored report in its own layout (``/reports/<name>/table``)."""
    if not _REPORT.match(report_name):
        raise ValueError("invalid report name")
    return _shaped_m(f'"api/v1/tenants/" & {tenant_query} & "/reports/{report_name}/table"', port, key_query)


def table_m(table_name: str, port: int = 8765, key_query: str = "YoraitoKey",
            tenant_query: str = "YoraitoTenant") -> str:
    """A table computed from the normalized ledger (``/tables/<name>``)."""
    if not _TABLE.match(table_name):
        raise ValueError("invalid table name")
    return _shaped_m(f'"api/v1/tenants/" & {tenant_query} & "/tables/{table_name}"', port, key_query)


class BuildError(Exception):
    pass


def build_workbook(spec: dict, out: Path, install_key: str, timeout: int = 600) -> dict:
    """Build a template workbook with Excel on this computer (Windows).

    The key goes to the builder in an environment variable, not on the command
    line and not in the spec file.
    """
    if sys.platform != "win32":
        raise BuildError("building template workbooks needs Excel for Windows; on other systems use "
                         "`yoraito-sync excel m` and paste the queries into Excel")
    if not _KEY.match(install_key):
        raise BuildError("unexpected install key format")
    out = Path(out).resolve()
    if out.suffix.lower() != ".xlsx":
        raise BuildError("the output file must end in .xlsx")
    if out.exists():
        raise BuildError(f"{out} already exists")
    script = resources.files("yoraito_sync").joinpath("excel_builder.ps1")
    with tempfile.TemporaryDirectory() as tmp, resources.as_file(script) as script_path:
        spec_path = Path(tmp) / "spec.json"
        spec_path.write_text(json.dumps(spec), encoding="utf-8")
        env = {**os.environ, "YORAITO_KEY": install_key}
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                 str(script_path), "-SpecPath", str(spec_path), "-Out", str(out)],
                capture_output=True, text=True, env=env, timeout=timeout,
                # From the windowed app, PowerShell would otherwise open a console window for the build.
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired:
            # Python's own message would show the builder's command line. Stopping PowerShell skips
            # the script's cleanup, so the hidden Excel it started can still be running.
            minutes = max(1, round(timeout / 60))
            raise BuildError(
                f"Excel did not finish building the workbook within {minutes} minute{'s' if minutes != 1 else ''}. "
                "Excel may still be running in the background: end Microsoft Excel in Task Manager, delete "
                f"{out.name} if it was created, then try again with fewer templates.") from None
    lines = [line for line in proc.stdout.splitlines() if line.strip().startswith("{")]
    if proc.returncode != 0 or not lines:
        detail = (proc.stderr or proc.stdout).strip().splitlines()[-6:]
        raise BuildError("Excel could not build the workbook: " + " | ".join(detail))
    return json.loads(lines[-1])
