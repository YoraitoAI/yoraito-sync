"""yoraito-sync's MCP server: its tools for AI clients (Claude, Cursor, OpenCode, ...).

It runs over stdio, started by the client (``yoraito-sync mcp``), and talks to
the yoraito-sync daemon on 127.0.0.1 with the per-install key, like Excel does.
Every number it returns comes from the daemon (stored snapshots, DuckDB); the
model chooses tools and explains. Every call is written to a hash-chained
audit log (``~/.yoraito/sync/mcp_tool_calls.jsonl``).

Tool names follow the ``sync.*`` list with underscores (``sync_pull``),
because some clients reject dots in tool names. ``sync_coa_map`` (the
``sync.coa_map``) maps several companies' charts of accounts to one standard
chart and consolidates them; it lives in :mod:`yoraito_sync.mcp_coa`.

The same tools are also a yoraito-mcp pack: ``register`` (entry point
``yoraito.mcp_packs: sync``) adds them, the ``review_month`` prompt and the skill
to yoraito-mcp's shared server, which serves every installed Yoraito tool.
"""

from __future__ import annotations

import csv
import logging
import re
import sys
import time
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from yoraito_core.mcp import DaemonClient, DaemonError, ToolAudit, audited, create_server, server_instructions

from . import __version__, excel, mcp_coa
from . import templates as template_catalog
from .analysis_tables import ANALYSES
from .graph import safe_text

SKILL_URI = "yoraito://skills/yoraito-sync"
_FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,100}$")

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
CHANGES = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
CALLS_ACCOUNTING = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True,
                                   open_world_hint=True)

PRODUCT = """\
yoraito-sync keeps a local, versioned copy of a company's accounting data (QuickBooks Online, Xero, Zoho Books, \
TallyPrime, NetSuite, Sage Accounting) on this computer: general ledger, trial balance, reports, budgets and master \
data. These tools read that copy, start syncs, trace numbers to their source and export them to Excel or CSV. \
Nothing here writes to the accounting system."""

WORKFLOW = """\
Typical workflow:
1. sync_status: which companies are connected (their tenant_id) and when each last synced.
2. sync_pull if the data is stale (ask first; it calls the accounting system).
3. sync_reports, then sync_report for statements and analyses, or sync_query for anything else (SQL over \
general_ledger, trial_balance, master_data, documents, budget, report_cells).
4. sync_diff to see what changed between syncs; sync_lineage to trace a trial balance figure to ledger lines.
5. sync_export to hand the user an Excel workbook or a CSV file.
6. sync_coa_map for several companies as one group: create the group, suggest a mapping, have the user review and \
confirm it, enter exchange rates and eliminations, consolidate; then read the group's reports with sync_report like \
a company's (its tenant_id is the group id)."""


def start_hint() -> str:
    """What to do when the daemon does not answer. The installed app (a frozen .exe, which an AI client starts
    as ``yoraito-sync.exe mcp``) has no ``serve`` command: its window and tray run the daemon."""
    if getattr(sys, "frozen", False):
        return "Start the Yoraito Sync app (Start menu or desktop shortcut)."
    return "Start it with: yoraito-sync serve"


def skill_text() -> str:
    return resources.files("yoraito_sync").joinpath("skills", "yoraito-sync.md").read_text(encoding="utf-8")


def csv_cell(value):
    """A CSV cell: numbers as they are, text that Excel would run as a formula (``=``, ``+``, ``-``, ``@``,
    tab, carriage return first) with a leading apostrophe, as Excel for the web pushes do. Names and
    memos come from the accounting system, so one could be ``=HYPERLINK(...)``."""
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return safe_text(str(value))


def _rows(table: dict, max_rows: int) -> dict:
    rows = table.get("rows") or []
    out = {k: v for k, v in table.items() if k != "rows"}
    out["rows"] = rows[:max_rows]
    out["total_rows"] = len(rows)
    out["truncated"] = len(rows) > max_rows
    return out


def add_tools(server, daemon: DaemonClient, audit: ToolAudit, exports_dir: Path, install_key: str,
              port: int = 8765) -> None:
    """The eleven sync_* tools and the review_month prompt, on yoraito-sync's own server (``build_server``) or on
    yoraito-mcp's shared one (``register``)."""

    def report_table(tenant_id: str, name: str, as_of: str | None = None) -> dict:
        if name in ("TrialBalance", "trial-balance", "trial_balance"):
            return daemon.get(f"/api/v1/tenants/{tenant_id}/trial-balance")
        if name in ANALYSES:
            return daemon.get(f"/api/v1/tenants/{tenant_id}/tables/{name}", as_of=as_of)
        if not re.fullmatch(r"[A-Za-z]{2,64}", name):
            raise ValueError(f"unknown report {name!r}; call sync_reports for the list")
        return daemon.get(f"/api/v1/tenants/{tenant_id}/reports/{name}/table")

    @server.tool(name="sync_status", annotations=READ)
    @audited(audit, "sync_status")
    def sync_status() -> dict[str, Any]:
        """Every company the other tools can read, and the sync schedule. `companies`: connected companies
        (tenant_id, system, name), whether a sync is running, when each last synced and how it went.
        `stored_companies`: companies with data on this computer but no connection, such as the sample company
        `demo`; they don't sync. `groups`: consolidation groups. Every tool takes any of these tenant ids."""
        status = daemon.get("/api/v1/sync/status")
        connected = {c["tenant_id"] for c in status["companies"]}
        stored = daemon.get("/api/v1/tenants")
        status["stored_companies"] = [
            {"tenant_id": t["tenant_id"],
             "trial_balance_stored_at": (t.get("trial_balance") or {}).get("created_at"),
             "note": "The built-in sample company." if t["tenant_id"] == "demo"
             else "Not connected, so it doesn't sync."}
            for t in stored["tenants"] if t["tenant_id"] not in connected]
        status["groups"] = [{"tenant_id": g["tenant_id"], "name": g.get("name") or ""} for g in stored["groups"]]
        status["schedule"] = daemon.get("/api/v1/sync/schedule")
        return status

    def connect_tally(company: str | None, host: str, port: int) -> dict[str, Any]:
        try:
            if not company:
                found = daemon.get("/api/v1/tally/companies", host=host, port=port)["companies"]
                names = ", ".join(c["name"] for c in found)
                raise ToolError("TallyPrime needs company: the name of a company open in TallyPrime"
                                + (f" ({names})." if names else "; none is open, so ask the user to open one "
                                   "(Company > Select)."))
            reply = daemon.post("/api/v1/tally/connect", {"company": company, "host": host, "port": port})
        except DaemonError as exc:
            if exc.status == 404:
                raise ToolError("This version of yoraito-sync cannot connect TallyPrime yet.") from None
            raise ToolError(f"TallyPrime could not be connected: {exc}") from None
        return {"tenant_id": reply["tenant_id"], "company_name": reply["company_name"],
                "next_step": "Connected; the first sync has started." if reply.get("sync_started")
                else "Connected. Start the first sync with sync_pull."}

    @server.tool(name="sync_connect", annotations=CHANGES)
    @audited(audit, "sync_connect")
    def sync_connect(provider: Literal["quickbooks", "xero", "zoho", "tally", "netsuite", "sage"],
                     quickbooks_mode: Literal["hosted", "byo"] = "hosted",
                     environment: Literal["production", "sandbox"] = "production",
                     company: str | None = None, host: str = "localhost", port: int = 9000,
                     account_id: str | None = None) -> dict[str, Any]:
        """Start connecting a company. QuickBooks, Xero, Zoho Books, NetSuite and Sage Accounting return a login
        link: show it to the user, who opens it, signs in and picks the company (Xero: ticks organisations; Zoho and
        Sage: every organisation or business of that login is added; NetSuite: every subsidiary of the account).
        NetSuite needs account_id (e.g. 1234567 or 1234567_SB1). TallyPrime (provider "tally") has no login: give
        company, its name as TallyPrime shows it, plus host and port if TallyPrime is not on this computer at port
        9000; it is connected at once. The first sync then starts by itself."""
        if provider == "quickbooks":
            reply = daemon.post("/api/v1/qbo/connect", {"mode": quickbooks_mode, "environment": environment})
        elif provider == "tally":
            return connect_tally(company, host, port)
        else:
            names = {"xero": "Xero", "zoho": "Zoho Books", "netsuite": "NetSuite", "sage": "Sage Accounting"}
            # The installed app has a Settings dialog for these; a source install has the commands too.
            setup = {"xero": "an administrator enters the Xero app's client id in Yoraito Sync's Settings, on the "
                             "Xero tab (it is xero_client_id in yoraito-sync's settings.json)",
                     "zoho": "an administrator enters the Zoho app's client id and secret in Yoraito Sync's "
                             "Settings, on the Zoho Books tab, or runs `yoraito-sync zoho set-app` from a source "
                             "install",
                     "netsuite": "an administrator enters the integration record's client id and the https address "
                                 "of the relay page (netsuite_redirect_uri) in Yoraito Sync's Settings, on the "
                                 "NetSuite tab, or runs `yoraito-sync netsuite set-app` from a source install",
                     "sage": "an administrator enters the Sage app's client id and secret in Yoraito Sync's "
                             "Settings, on the Sage tab, or runs `yoraito-sync sage set-app` from a source install"}
            body = None
            if provider == "netsuite":
                if not account_id:
                    raise ToolError("NetSuite needs account_id: the account id from Setup > Company > Company "
                                    "Information (e.g. 1234567, or 1234567_SB1 for a sandbox).")
                body = {"account_id": account_id}
            try:
                reply = daemon.post(f"/api/v1/{provider}/connect", body)
            except DaemonError as exc:
                if exc.status == 404:
                    raise ToolError(f"This version of yoraito-sync cannot connect {names[provider]} yet.") from None
                if exc.status == 409:
                    raise ToolError(f"{names[provider]} is not set up yet ({exc}): {setup[provider]}, then try again.") from None
                if exc.status == 400:
                    raise ToolError(f"The {names[provider]} login could not start ({exc}).") from None
                raise
        return {"authorize_url": reply["authorize_url"],
                "next_step": "Open this link in a browser on this computer, sign in and choose the company."}

    @server.tool(name="sync_pull", annotations=CALLS_ACCOUNTING)
    @audited(audit, "sync_pull")
    def sync_pull(tenant_id: str, full: bool = False, wait_seconds: int = 0) -> dict[str, Any]:
        """Sync one company now from its accounting system. full=True pulls everything again instead of only
        what changed. With wait_seconds (up to 600), wait for the sync to finish and return its result."""
        started = daemon.post(f"/api/v1/connections/{tenant_id}/sync", {"mode": "full" if full else "auto"})
        deadline = time.monotonic() + max(0, min(wait_seconds, 600))
        while time.monotonic() < deadline:
            time.sleep(1)
            company = next((c for c in daemon.get("/api/v1/sync/status")["companies"]
                            if c["tenant_id"] == tenant_id), None)
            if company and not company["running"]:
                return {"tenant_id": tenant_id, "status": "finished", "result": company["last_sync"]}
        return {"tenant_id": tenant_id, "status": "started" if wait_seconds <= 0 else "still running",
                "mode": started.get("mode")}

    @server.tool(name="sync_reports", annotations=READ)
    @audited(audit, "sync_reports")
    def sync_reports(tenant_id: str) -> dict[str, Any]:
        """What sync_report can return for a company: the stored accounting reports, the trial balance, and the
        analyses computed from the ledger."""
        stored = daemon.get(f"/api/v1/tenants/{tenant_id}/reports")["reports"]
        latest: dict[str, dict] = {}
        for run in stored:
            if run["report"] and (run["report"] not in latest or run["created_at"] > latest[run["report"]]["pulled_at"]):
                latest[run["report"]] = {"report": run["report"], "pulled_at": run["created_at"],
                                         "params": run.get("params", {})}
        # A consolidation group has its consolidated reports and trial balance, not the ledger analyses.
        group = tenant_id.startswith("group-")
        return {"tenant_id": tenant_id, "reports": sorted(latest.values(), key=lambda r: r["report"]),
                "always": ["TrialBalance"], "analyses": [] if group else list(ANALYSES)}

    @server.tool(name="sync_report", annotations=READ)
    @audited(audit, "sync_report")
    def sync_report(tenant_id: str, name: str, max_rows: int = 200, as_of: str | None = None) -> dict[str, Any]:
        """One report as a table: a stored report (ProfitAndLoss, BalanceSheet, CashFlow, AgedReceivables,
        AgedReceivableDetail, AgedPayables, AgedPayableDetail), TrialBalance, or an analysis (sync_reports lists
        them, e.g. pnl-quarterly, budget-vs-actual, current-quick-ratio, general-ledger; as_of YYYY-MM-DD picks
        the month they run through). Rows keep the report's layout; Kind marks headings and totals."""
        return _rows(report_table(tenant_id, name, as_of), max(1, min(max_rows, 2000)))

    @server.tool(name="sync_query", annotations=READ)
    @audited(audit, "sync_query")
    def sync_query(tenant_id: str, sql: str, max_rows: int = 200) -> dict[str, Any]:
        """Run one read-only SQL SELECT (DuckDB) over the company's tables: general_ledger, trial_balance,
        master_data, documents, budget, report_cells. Use it for totals, filters and comparisons instead of
        calculating.
        Amounts come back as exact decimal text."""
        return daemon.post(f"/api/v1/tenants/{tenant_id}/query",
                           {"sql": sql, "limit": max(1, min(max_rows, 10_000))})

    @server.tool(name="sync_diff", annotations=READ)
    @audited(audit, "sync_diff")
    def sync_diff(tenant_id: str, from_snapshot: str | None = None, to_snapshot: str | None = None) -> dict[str, Any]:
        """Accounts whose trial balance changed between two syncs (default: the last two)."""
        if not (from_snapshot and to_snapshot):
            snaps = daemon.get(f"/api/v1/tenants/{tenant_id}/snapshots", dataset="trial_balance")["snapshots"]
            if len(snaps) < 2:
                raise ToolError("Only one trial balance has been stored so far, so there is nothing to compare.")
            from_snapshot = from_snapshot or snaps[-2]["snapshot_id"]
            to_snapshot = to_snapshot or snaps[-1]["snapshot_id"]
        diff = daemon.get(f"/api/v1/tenants/{tenant_id}/trial-balance/diff",
                          from_snapshot=from_snapshot, to_snapshot=to_snapshot)
        return {"tenant_id": tenant_id, "from_snapshot": from_snapshot, "to_snapshot": to_snapshot, **diff}

    @server.tool(name="sync_lineage", annotations=READ)
    @audited(audit, "sync_lineage")
    def sync_lineage(tenant_id: str, account_id: str, snapshot: str | None = None) -> dict[str, Any]:
        """Where a trial balance figure came from: its snapshot and source reference in the accounting system,
        the account's ledger lines by month, the largest lines, and how far the stored ledger explains it."""
        return daemon.get(f"/api/v1/tenants/{tenant_id}/lineage/trial-balance/{account_id}", snapshot=snapshot)

    @server.tool(name="sync_schedule", annotations=CHANGES)
    @audited(audit, "sync_schedule")
    def sync_schedule(interval_minutes: int | None = None) -> dict[str, Any]:
        """Read the sync schedule, or set how often every company syncs (minutes, 0 turns it off). Ask the user
        before changing it."""
        if interval_minutes is None:
            return daemon.get("/api/v1/sync/schedule")
        return daemon.put("/api/v1/sync/schedule", {"interval_minutes": interval_minutes})

    @server.tool(name="sync_export", annotations=CHANGES)
    @audited(audit, "sync_export")
    def sync_export(tenant_id: str, format: Literal["xlsx", "csv"] = "xlsx", templates: list[str] | None = None,
                    report: str | None = None, file_name: str | None = None) -> dict[str, Any]:
        """Write a file the user can open, in yoraito-sync's exports folder (never overwriting).
        xlsx: an Excel workbook of templates that refresh from yoraito-sync (Windows with Excel). By default every
        template the company has data for; the result's skipped lists the others and why. Named templates without
        data are refused.
        csv: one report or analysis as a CSV file (name it in report)."""
        exports_dir.mkdir(parents=True, exist_ok=True)
        stem = file_name or f"{tenant_id}-{report or 'templates'}-{date.today().isoformat()}"
        stem = stem.rsplit(".", 1)[0] if stem.lower().endswith((".xlsx", ".csv")) else stem
        if not _FILE_NAME.match(stem):
            raise ValueError("file_name: letters, digits, spaces, '.', '_' and '-' only")
        path = exports_dir / f"{stem}.{format}"
        if path.exists():
            raise ValueError(f"{path.name} already exists in the exports folder; choose another file_name")
        if format == "xlsx":
            listed = daemon.get("/api/v1/excel/templates", tenant=tenant_id)["templates"]
            try:
                chosen, skipped = template_catalog.choose_available(templates, listed, tenant_id)
            except ValueError as exc:
                raise ToolError(str(exc)) from None
            spec = template_catalog.workbook_spec(chosen, tenant_id, port)
            try:
                built = excel.build_workbook(spec, path, install_key)
            except excel.BuildError as exc:
                raise ToolError(str(exc)) from None
            return {"path": str(path), "sheets": built["sheets"],
                    "skipped": [{"template": t["id"], "reason": t["reason"]} for t in skipped]}
        if not report:
            raise ValueError("csv export needs report (a name from sync_reports)")
        table = report_table(tenant_id, report)
        columns = [c["name"] if isinstance(c, dict) else c for c in table.get("columns") or []] or \
            list((table.get("rows") or [{}])[0].keys())
        with path.open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.writer(fh)
            writer.writerow([csv_cell(str(c)) for c in columns])
            for row in table.get("rows") or []:
                writer.writerow([csv_cell(row.get(c)) for c in columns])
        return {"path": str(path), "rows": len(table.get("rows") or [])}

    @server.tool(name="sync_coa_map", description=mcp_coa.DESCRIPTION, annotations=CHANGES)
    @audited(audit, "sync_coa_map")
    def sync_coa_map(action: mcp_coa.Action, group_id: str | None = None, name: str | None = None,
                     members: list[str] | None = None, reporting_currency: str | None = None,
                     fiscal_year_start_month: int | None = None, member_tenant_id: str | None = None,
                     account_id: str | None = None, standard_code: str | None = None,
                     override_cross_class: bool = False, reason: str | None = None, rules: list[str] | None = None,
                     min_confidence: float | None = None, rates: list[dict[str, Any]] | None = None,
                     entry_date: str | None = None, description: str | None = None,
                     lines: list[dict[str, Any]] | None = None, start: str | None = None, end: str | None = None,
                     as_of: str | None = None, basis: Literal["Accrual", "Cash"] = "Accrual",
                     include_suggested: bool = False, max_rows: int = 200) -> dict[str, Any]:
        return mcp_coa.run(daemon, action, {
            "group_id": group_id, "name": name, "members": members, "reporting_currency": reporting_currency,
            "fiscal_year_start_month": fiscal_year_start_month, "member_tenant_id": member_tenant_id,
            "account_id": account_id, "standard_code": standard_code, "override_cross_class": override_cross_class,
            "reason": reason, "rules": rules, "min_confidence": min_confidence, "rates": rates,
            "entry_date": entry_date, "description": description, "lines": lines, "start": start, "end": end,
            "as_of": as_of, "basis": basis, "include_suggested": include_suggested, "max_rows": max_rows})

    @server.prompt(name="review_month", description="Review one company's month: freshness, statements, "
                                                    "what changed, and where the big numbers come from.")
    def review_month(tenant_id: str, month: str) -> str:
        return (f"Review {month} for {tenant_id} with the yoraito-sync tools. Check sync_status first and offer "
                f"sync_pull if the last sync is old. Then read ProfitAndLoss and BalanceSheet with sync_report, "
                f"run sync_diff, and for the three largest movements use sync_lineage. Every figure must come "
                f"from a tool result, with its snapshot id.")


def build_server(daemon: DaemonClient, audit: ToolAudit, exports_dir: Path, install_key: str,
                 port: int = 8765) -> MCPServer:
    """yoraito-sync's own MCP server (``yoraito-sync mcp``)."""
    server = create_server("yoraito-sync", server_instructions(PRODUCT, WORKFLOW), version=__version__)
    add_tools(server, daemon, audit, exports_dir, install_key, port)

    @server.resource(SKILL_URI, name="yoraito-sync skill", mime_type="text/markdown",
                     description="How to use these tools for a month-end review, a variance question or an export.")
    def skill() -> str:
        return skill_text()

    return server


def register(server, context) -> None:
    """yoraito-mcp pack (entry point ``yoraito.mcp_packs: sync``): the same tools, the review_month prompt and the
    skill, on yoraito-mcp's shared server, calling the daemon the way ``yoraito-sync mcp`` does. ``context.audit``
    is yoraito-mcp's audit log, so each call is logged once there."""
    from yoraito_core.paths import app_dir
    from yoraito_core.secretstore import KeyringSecretStore

    from . import APP, keyfile
    from .settings import Settings

    settings = Settings.load()
    key = keyfile.read()
    if not key:
        from yoraito_core import installkey
        key = installkey.load_or_create(KeyringSecretStore("yoraito"), APP)
    daemon = DaemonClient(settings.base_url, key, start_hint=start_hint())
    add_tools(server, daemon, context.audit, app_dir(APP) / "exports", key, settings.port)
    server.skill(resources.files("yoraito_sync") / "skills" / "yoraito-sync.md")


def run_stdio(daemon: DaemonClient, audit: ToolAudit, exports_dir: Path, install_key: str, port: int) -> None:
    # stdout carries the protocol; anything else goes to stderr, and per-request HTTP logs are noise there.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    print("yoraito-sync MCP server on stdio", file=sys.stderr)
    build_server(daemon, audit, exports_dir, install_key, port).run("stdio")
