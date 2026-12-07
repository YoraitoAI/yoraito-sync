"""Command line for yoraito-sync.

    yoraito-sync serve                      run the daemon on 127.0.0.1
    yoraito-sync key show | rotate          the per-install key for Excel
    yoraito-sync demo load [--variant 2]    a demo company, no QuickBooks needed
    yoraito-sync excel m --tenant demo      Power Query code to paste into Excel
    yoraito-sync excel template --tenant demo --out Book.xlsx [--template pnl-monthly ...]
                                            build a template workbook with Excel (Windows)
    yoraito-sync excel templates            list the templates
    yoraito-sync qbo set-app                save your own Intuit app's keys (BYO)
    yoraito-sync qbo connect [--mode byo]   open the QuickBooks login (mode and environment default to settings)
    yoraito-sync qbo sync --realm ID [--full]   sync one QuickBooks company now
    yoraito-sync sync now --tenant ID [--full]  sync one connected company now (any system)
    yoraito-sync sync status | log [--tenant ID]
    yoraito-sync xero connect               open the Xero login (any organisations you tick)
    yoraito-sync zoho set-app               save your Zoho app's client id and secret (keychain)
    yoraito-sync zoho connect               open the Zoho Books login (every organisation of that user)
    yoraito-sync tally companies [--host H --port P]   the companies open in TallyPrime
    yoraito-sync tally connect --company NAME [--host H --port P]
                                            connect a TallyPrime company (no login; default localhost:9000)
    yoraito-sync netsuite set-app           save your NetSuite integration record's client id (keychain) and relay URL
    yoraito-sync netsuite connect --account ID   open the NetSuite login (every subsidiary of the account)
    yoraito-sync sage set-app               save your Sage app's client id and secret (keychain)
    yoraito-sync sage connect               open the Sage Accounting login (every business of that user)
    yoraito-sync google connect             open the Google login (Sheets)
    yoraito-sync sheets push --tenant demo  write the latest trial balance to a sheet
    yoraito-sync sheets pick --tenant demo  choose an existing sheet for that company (Google Picker)
    yoraito-sync microsoft connect          open the Microsoft login (Excel for the web)
    yoraito-sync excel-online push --tenant demo [--tables pnl-monthly ar-aging | all]
                                            write the trial balance (and those templates' tables)
                                            to the company's workbook in OneDrive
    yoraito-sync excel-online status --tenant demo
    yoraito-sync groups list                consolidation groups
    yoraito-sync groups create --name N --members t1,t2 --currency USD
    yoraito-sync groups suggest --group G   suggest a standard account for every unmapped account
    yoraito-sync groups validate --group G [--as-of 2026-10-31]
    yoraito-sync groups consolidate --group G --start 2026-01-01 --end 2026-10-31
    yoraito-sync open                       open the daemon's pages in the browser
    yoraito-sync gui                        the window and tray icon (starts the daemon if it is not running)
    yoraito-sync mcp                        the MCP server for AI clients (stdio; the client starts it)
    yoraito-sync mcp config                 the snippet to add yoraito-sync to Claude Desktop, Cursor and others
    yoraito-sync mcp log                    the last MCP tool calls, and whether the log is intact
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
import time
import webbrowser
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

from yoraito_core import installkey
from yoraito_core.paths import storage_root

from . import keyfile
from yoraito_core.secretstore import KeyringSecretStore, MemorySecretStore, SecretStore
from yoraito_core.storage import SnapshotStore

from . import APP
from .settings import Settings, SettingsError

NETSUITE_APP_ENTRY = "netsuite:app"  # the daemon's NETSUITE_APP_ENTRY


def _secrets(args) -> SecretStore:
    return MemorySecretStore() if getattr(args, "no_keychain", False) else KeyringSecretStore("yoraito")


def _api(settings: Settings, store: SecretStore) -> httpx.Client:
    return httpx.Client(base_url=settings.base_url, timeout=180.0,
                        headers={installkey.KEY_HEADER: installkey.load_or_create(store, APP)})


def _call(client: httpx.Client, method: str, path: str, **kw) -> dict:
    try:
        response = client.request(method, path, **kw)
    except httpx.ConnectError:
        sys.exit("yoraito-sync is not running. Start it with: yoraito-sync serve")
    if response.status_code >= 400:
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict) and body.get("message"):  # {"error": code, "message": what went wrong}
            sys.exit(f"{response.status_code} {body.get('error')}: {body['message']}")
        sys.exit(f"{response.status_code}: {response.text}")
    return response.json()


def _groups(args, client: httpx.Client) -> None:
    """Consolidation groups: list, create, suggest a mapping, validate it, consolidate."""
    if args.action == "list":
        print(json.dumps(_call(client, "GET", "/api/v1/groups"), indent=2))
        return
    if args.action == "create":
        if not (args.name and args.members and args.currency):
            sys.exit("--name, --members and --currency are required")
        body = {"name": args.name, "members": [m.strip() for m in args.members.split(",") if m.strip()],
                "reporting_currency": args.currency, "fiscal_year_start_month": args.fiscal_start_month}
        print(json.dumps(_call(client, "POST", "/api/v1/groups", json=body), indent=2))
        return
    if not args.group:
        sys.exit("--group is required")
    base = f"/api/v1/groups/{quote(args.group, safe='')}"
    if args.action == "suggest":
        result = _call(client, "POST", f"{base}/mapping/suggest")
        print(json.dumps(result, indent=2))
        print(f"Suggested {len(result['added'])} rule(s); {result['kept']} account(s) already had one; "
              f"{len(result['no_suggestion'])} without a suggestion. Confirm them before consolidating.",
              file=sys.stderr)
    elif args.action == "validate":
        params = {"basis": args.basis, "include_suggested": str(args.include_suggested).lower()}
        if args.as_of:
            params["as_of"] = args.as_of
        report = _call(client, "GET", f"{base}/mapping/validate", params=params)
        print(json.dumps(report, indent=2))
        print("Ready to consolidate." if report["ready"] else f"Not ready: {report['summary']}", file=sys.stderr)
    elif args.action == "consolidate":
        if not (args.start and args.end):
            sys.exit("--start and --end are required (whole months, e.g. --start 2026-01-01 --end 2026-10-31)")
        body = {"start": args.start, "end": args.end, "basis": args.basis,
                "include_suggested": args.include_suggested}
        print(json.dumps(_call(client, "POST", f"{base}/consolidate", json=body), indent=2))


def mcp_config() -> dict:
    """The entry an AI client's MCP settings need. The client starts the server itself: the installed app's
    .exe with the one argument ``mcp`` (see ``__main__``), or the Python that runs this code."""
    if getattr(sys, "frozen", False):
        server = {"command": sys.executable, "args": ["mcp"]}
    else:
        server = {"command": sys.executable, "args": ["-m", "yoraito_sync.cli", "mcp"]}
    return {"mcpServers": {"yoraito-sync": server}}


def _mcp(action: str, settings: Settings, store: SecretStore) -> None:
    from yoraito_core.mcp import ToolAudit
    from yoraito_core.paths import app_dir

    audit = ToolAudit(app_dir(APP) / "mcp_tool_calls.jsonl")
    if action == "config":
        print(json.dumps(mcp_config(), indent=2))
        return
    if action == "log":
        intact, broken_at = audit.verify()
        print("audit log intact" if intact else f"audit log BROKEN at line {broken_at}: edited or deleted entries")
        for entry in audit.entries(20):
            print(f"{entry['finished_at'][:19]}  {entry['status']:<5}  {entry['tool']:<14}  "
                  f"{entry['summary'] or entry['error']}")
        return
    from yoraito_core.mcp import DaemonClient

    from .mcp_server import run_stdio, start_hint

    key = keyfile.read() or installkey.load_or_create(store, APP)
    daemon = DaemonClient(settings.base_url, key, start_hint=start_hint())
    run_stdio(daemon, audit, app_dir(APP) / "exports", key, settings.port)


def _excel_online(args, client: httpx.Client, poll_seconds: float = 2.0, timeout_seconds: float = 3600.0) -> None:
    """Start a push, then follow it on the status route until it ends; print where it went."""
    base = f"/api/v1/tenants/{quote(args.tenant, safe='')}/excel-online"
    if args.action == "status":
        print(json.dumps(_call(client, "GET", f"{base}/status"), indent=2))
        return
    started = _call(client, "POST", f"{base}/push", json={"tables": args.tables})
    print(f"Pushing {', '.join(started['tables'])} ...")
    deadline = time.monotonic() + timeout_seconds
    status = _call(client, "GET", f"{base}/status")
    while status["running"] and time.monotonic() < deadline:
        time.sleep(poll_seconds)
        status = _call(client, "GET", f"{base}/status")
    if status["running"]:
        sys.exit("The push is still running; check later with: yoraito-sync excel-online status --tenant "
                 + args.tenant)
    last = status.get("last_push") or {}
    if not last.get("ok"):
        sys.exit(f"The push failed: {last.get('error') or 'no result'}")
    for sheet in last.get("sheets", []):
        print(f"{sheet['sheet']}: {sheet['rows']} rows")
    print(f"Workbook: {last.get('name')}\n{last.get('url')}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="yoraito-sync")
    parser.add_argument("--no-keychain", action="store_true", help="keep secrets in memory only (testing)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    key = sub.add_parser("key")
    key.add_argument("action", choices=["show", "rotate"])
    demo = sub.add_parser("demo")
    demo.add_argument("action", choices=["load"])
    demo.add_argument("--variant", type=int, default=1, choices=[1, 2])
    ex = sub.add_parser("excel")
    ex.add_argument("action", choices=["m", "template", "templates"])
    ex.add_argument("--tenant")
    ex.add_argument("--template", action="append",
                    help="template id; repeat for several (default: every template the company has data for)")
    ex.add_argument("--out", help="template: the .xlsx file to write")
    qbo = sub.add_parser("qbo")
    qbo.add_argument("action", choices=["set-app", "connect", "pull", "sync"])
    qbo.add_argument("--mode", choices=["hosted", "byo"], help="default: qbo_mode in settings")
    qbo.add_argument("--environment", choices=["production", "sandbox"], help="default: qbo_environment in settings")
    qbo.add_argument("--realm")
    qbo.add_argument("--as-of")
    qbo.add_argument("--full", action="store_true", help="sync: pull everything again")
    st = sub.add_parser("sync")
    st.add_argument("action", choices=["status", "log", "now"])
    st.add_argument("--tenant")
    st.add_argument("--realm", help=argparse.SUPPRESS)
    st.add_argument("--full", action="store_true")
    xr = sub.add_parser("xero")
    xr.add_argument("action", choices=["connect"])
    zo = sub.add_parser("zoho")
    zo.add_argument("action", choices=["set-app", "connect"])
    tl = sub.add_parser("tally")
    tl.add_argument("action", choices=["connect", "companies"])
    tl.add_argument("--company", help="connect: the company's name as TallyPrime shows it")
    tl.add_argument("--host", default="localhost", help="the PC TallyPrime runs on (default: this one)")
    tl.add_argument("--port", type=int, default=9000, help="TallyPrime's port (default 9000)")
    ns = sub.add_parser("netsuite")
    ns.add_argument("action", choices=["set-app", "connect"])
    ns.add_argument("--account", help="connect: the NetSuite account id, e.g. 1234567 or 1234567_SB1")
    sg = sub.add_parser("sage")
    sg.add_argument("action", choices=["set-app", "connect"])
    g = sub.add_parser("google")
    g.add_argument("action", choices=["connect"])
    sh = sub.add_parser("sheets")
    sh.add_argument("action", choices=["push", "pick"])
    sh.add_argument("--tenant", required=True)
    sh.add_argument("--spreadsheet-id", help="push: write into this sheet instead of the chosen one")
    ms = sub.add_parser("microsoft")
    ms.add_argument("action", choices=["connect"])
    eo = sub.add_parser("excel-online")
    eo.add_argument("action", choices=["push", "status"])
    eo.add_argument("--tenant", required=True)
    eo.add_argument("--tables", nargs="+", default=[], metavar="TEMPLATE",
                    help="template ids besides the trial balance (see `excel templates`), or all")
    gr = sub.add_parser("groups", help="consolidation groups of several companies")
    gr.add_argument("action", choices=["list", "create", "suggest", "validate", "consolidate"])
    gr.add_argument("--group", help="the group id, group-<name>")
    gr.add_argument("--name", help="create: the group's name")
    gr.add_argument("--members", help="create: member tenant ids, comma-separated")
    gr.add_argument("--currency", help="create: the reporting currency, e.g. USD")
    gr.add_argument("--fiscal-start-month", type=int, default=1, help="create: 1-12 (default 1)")
    gr.add_argument("--as-of", help="validate: the date to check balances at (default: each member's latest)")
    gr.add_argument("--start", help="consolidate: first day of the first month")
    gr.add_argument("--end", help="consolidate: last day of the last month (the balance sheet date)")
    gr.add_argument("--basis", choices=["Accrual", "Cash"], default="Accrual")
    gr.add_argument("--include-suggested", action="store_true",
                    help="use unconfirmed suggestions too (a preview)")
    sub.add_parser("open")
    sub.add_parser("gui", help="open the graphical interface")
    mc = sub.add_parser("mcp")
    mc.add_argument("action", nargs="?", default="run", choices=["run", "config", "log"])
    args = parser.parse_args(argv)

    try:
        settings = Settings.load()
    except SettingsError as exc:
        sys.exit(str(exc))
    store = _secrets(args)

    if args.cmd == "serve":
        from .daemon import serve

        serve(settings, store)
    elif args.cmd == "mcp":
        _mcp(args.action, settings, store)
    elif args.cmd == "key":
        value = installkey.rotate(store, APP) if args.action == "rotate" else installkey.load_or_create(store, APP)
        print(value)
    elif args.cmd == "demo":
        from .demo import load_demo

        info, created = load_demo(SnapshotStore(storage_root()), args.variant)
        print(json.dumps({"snapshot_id": info.snapshot_id, "created": created, "rows": info.row_count}))
    elif args.cmd == "excel":
        from . import excel, templates

        if args.action == "templates":
            for t in templates.TEMPLATES.values():
                print(f"{t.id:<15} {t.title}: {t.description}")
            return
        if not args.tenant:
            sys.exit("--tenant is required")
        if args.action == "m":
            print("// Query 1, named YoraitoKey:")
            print(excel.key_parameter_m(installkey.load_or_create(store, APP)))
            print("\n// Query 2, named TrialBalance:")
            print(excel.trial_balance_m(args.tenant, settings.port))
            return
        if not args.out:
            sys.exit("--out is required, for example --out Yoraito-Reports.xlsx")
        # Which templates the company has data for, before Excel starts: without --template only those are
        # built; a --template without data is refused.
        listed = _call(_api(settings, store), "GET", "/api/v1/excel/templates", params={"tenant": args.tenant})
        try:
            chosen, skipped = templates.choose_available(args.template, listed["templates"], args.tenant)
            if skipped:
                print(templates.describe_skipped(skipped), file=sys.stderr)
            spec = templates.workbook_spec(chosen, args.tenant, settings.port)
            result = excel.build_workbook(spec, Path(args.out), installkey.load_or_create(store, APP))
        except (ValueError, excel.BuildError) as exc:
            sys.exit(str(exc))
        for sheet in result["sheets"]:
            print(f"{sheet['name']}: {sheet['rows']} rows")
        print(f"Saved {result['out']}")
    elif args.cmd == "qbo" and args.action == "set-app":
        client_id = input("Intuit client ID: ").strip()
        client_secret = getpass.getpass("Intuit client secret (not shown): ").strip()
        redirect = input(f"Redirect URI registered in the app [{settings.qbo_byo_redirect_uri or 'none'}]: ").strip()
        store.set("qbo:byo-app", json.dumps({"client_id": client_id, "client_secret": client_secret}))
        if redirect:
            settings.qbo_byo_redirect_uri = redirect
            settings.save()
        print("Saved to the keychain.")
    elif args.cmd == "qbo" and args.action == "connect":
        reply = _call(_api(settings, store), "POST", "/api/v1/qbo/connect",
                      json=settings.qbo_login(args.mode, args.environment))
        webbrowser.open(reply["authorize_url"])
        print("Finish the login in your browser.")
    elif args.cmd == "qbo" and args.action == "pull":
        if not (args.realm and args.as_of):
            sys.exit("--realm and --as-of are required")
        print(json.dumps(_call(_api(settings, store), "POST", f"/api/v1/qbo/{args.realm}/pull/trial-balance",
                               json={"as_of": args.as_of}), indent=2))
    elif args.cmd == "qbo" and args.action == "sync":
        if not args.realm:
            sys.exit("--realm is required")
        print(json.dumps(_call(_api(settings, store), "POST", f"/api/v1/qbo/{args.realm}/sync",
                               json={"mode": "full" if args.full else "auto"}), indent=2))
    elif args.cmd == "sync":
        tenant = args.tenant or (f"qbo-{args.realm}" if args.realm else None)
        if args.action == "now":
            if not tenant:
                sys.exit("--tenant is required")
            print(json.dumps(_call(_api(settings, store), "POST", f"/api/v1/connections/{tenant}/sync",
                                   json={"mode": "full" if args.full else "auto"}), indent=2))
        else:
            path = "/api/v1/sync/status" if args.action == "status" else "/api/v1/sync/log"
            params = {"tenant_id": tenant} if tenant else None
            print(json.dumps(_call(_api(settings, store), "GET", path, params=params), indent=2))
    elif args.cmd == "xero":
        reply = _call(_api(settings, store), "POST", "/api/v1/xero/connect")
        webbrowser.open(reply["authorize_url"])
        print("Finish the login in your browser.")
    elif args.cmd == "zoho" and args.action == "set-app":
        client_id = input("Zoho client ID: ").strip()
        client_secret = getpass.getpass("Zoho client secret (not shown): ").strip()
        store.set("zoho:app", json.dumps({"client_id": client_id, "client_secret": client_secret}))
        print("Saved to the keychain. In Zoho's API console, add the redirect URI "
              f"http://localhost:{settings.port}/oauth/zoho/callback and turn on Multi DC.")
    elif args.cmd == "zoho" and args.action == "connect":
        reply = _call(_api(settings, store), "POST", "/api/v1/zoho/connect")
        webbrowser.open(reply["authorize_url"])
        print("Finish the login in your browser.")
    elif args.cmd == "tally" and args.action == "companies":
        reply = _call(_api(settings, store), "GET", "/api/v1/tally/companies",
                      params={"host": args.host, "port": args.port})
        if not reply["companies"]:
            print("No company is open in TallyPrime. Open one with Company > Select.")
        for company in reply["companies"]:
            print(f"{company['name']}  ({company['tenant_id']}{', connected' if company['connected'] else ''})")
    elif args.cmd == "tally":
        if not args.company:
            sys.exit("--company is required: the company's name as TallyPrime shows it "
                     "(see `yoraito-sync tally companies`)")
        reply = _call(_api(settings, store), "POST", "/api/v1/tally/connect",
                      json={"company": args.company, "host": args.host, "port": args.port})
        print(f"Connected {reply['company_name']} as {reply['tenant_id']}."
              + (" The first sync has started." if reply["sync_started"] else ""))
    elif args.cmd == "netsuite" and args.action == "set-app":
        client_id = input("NetSuite integration record's client ID: ").strip()
        client_secret = getpass.getpass("Client secret (not shown; leave empty for a public client): ").strip()
        redirect = input("The relay page's https address, registered as the record's redirect URI "
                         f"[{settings.netsuite_redirect_uri or 'none'}]: ").strip()
        if redirect and not redirect.lower().startswith("https://"):
            sys.exit("The redirect URI must be https:// (NetSuite refuses http://). Press Enter to keep Yoraito's "
                     "hosted relay, or host relay/netsuite.html on your own https address and enter that.")
        if not client_id:
            sys.exit("The client ID is required.")
        store.set(NETSUITE_APP_ENTRY, json.dumps({"client_id": client_id, "client_secret": client_secret}))
        if redirect:
            settings.netsuite_redirect_uri = redirect
            settings.save()
        print("Saved to the keychain." + ("" if settings.netsuite_redirect_uri else
                                          " Set netsuite_redirect_uri before connecting."))
    elif args.cmd == "netsuite":
        if not args.account:
            sys.exit("--account is required (Setup > Company > Company Information > Account ID)")
        reply = _call(_api(settings, store), "POST", "/api/v1/netsuite/connect", json={"account_id": args.account})
        webbrowser.open(reply["authorize_url"])
        print("Finish the login in your browser.")
    elif args.cmd == "sage" and args.action == "set-app":
        from yoraito_core.connectors.sage.auth import save_app

        client_id = input("Sage client ID: ").strip()
        client_secret = getpass.getpass("Sage client secret (not shown): ").strip()
        try:
            save_app(store, client_id, client_secret)
        except ValueError as exc:
            sys.exit(str(exc))
        print("Saved to the keychain. In Sage Developer Self Service, add the callback URL "
              f"http://localhost:{settings.port}/oauth/sage/callback to the app.")
    elif args.cmd == "sage":
        reply = _call(_api(settings, store), "POST", "/api/v1/sage/connect")
        webbrowser.open(reply["authorize_url"])
        print("Finish the login in your browser.")
    elif args.cmd == "google":
        reply = _call(_api(settings, store), "POST", "/api/v1/google/connect")
        webbrowser.open(reply["authorize_url"])
        print("Finish the login in your browser.")
    elif args.cmd == "sheets" and args.action == "pick":
        page = f"/sheets/pick?{urlencode({'tenant': args.tenant})}"
        webbrowser.open(_call(_api(settings, store), "POST", "/api/v1/session-code", json={"next": page})["url"])
        print("Choose the spreadsheet in your browser.")
    elif args.cmd == "sheets":
        print(json.dumps(_call(_api(settings, store), "POST", f"/api/v1/tenants/{quote(args.tenant, safe='')}/sheets/push",
                               json={"spreadsheet_id": args.spreadsheet_id}), indent=2))
    elif args.cmd == "microsoft":
        reply = _call(_api(settings, store), "POST", "/api/v1/microsoft/connect")
        webbrowser.open(reply["authorize_url"])
        print("Finish the login in your browser.")
    elif args.cmd == "excel-online":
        _excel_online(args, _api(settings, store))
    elif args.cmd == "groups":
        _groups(args, _api(settings, store))
    elif args.cmd == "open":
        webbrowser.open(_call(_api(settings, store), "POST", "/api/v1/session-code")["url"])
    elif args.cmd == "gui":
        from .gui.app import main as gui_main

        gui_main(store)


if __name__ == "__main__":
    main()
