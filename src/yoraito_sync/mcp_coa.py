"""``sync_coa_map``: the MCP tool for chart-of-accounts mapping and consolidation.

The intended ``sync.coa_map``, as one tool with an ``action`` so a client's tool
list stays short. It calls the daemon's ``/api/v1/groups`` routes
(:mod:`yoraito_sync.consolidation_api`), which do all the work in
:mod:`yoraito_core.consolidation`.

The AI boundary (``yoraito_core.mcp.AI_BOUNDARY``) applies. Read-only actions
return what is stored. Changing actions are described to the user and called
only after they agree (the description says so); each result has
``changed: true`` and ``did``, one sentence saying what was done, so the model
can report it without working it out.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal
from urllib.parse import quote

from mcp.server.mcpserver.exceptions import ToolError

READ_ACTIONS = ("list_groups", "show_group", "show_mapping", "validate")
CHANGE_ACTIONS = ("create_group", "suggest", "set_rule", "confirm", "delete_rule", "set_fx_rate",
                  "add_elimination", "consolidate")
Action = Literal["list_groups", "show_group", "show_mapping", "validate", "create_group", "suggest", "set_rule",
                 "confirm", "delete_rule", "set_fx_rate", "add_elimination", "consolidate"]

DESCRIPTION = """\
Chart-of-accounts mapping and consolidation of several connected companies into one group (id group-<name>).

Read-only actions:
- list_groups
- show_group(group_id): members, reporting currency, rule counts, rates, eliminations, last consolidation.
- show_mapping(group_id, member_tenant_id?): the standard chart, every rule (unconfirmed suggestions first, lowest \
confidence first) and the accounts with no rule.
- validate(group_id, as_of?, include_suggested?): what stops a consolidation as of a date: accounts with a balance \
and no rule, suggestions awaiting confirmation, rule problems, members without a trial balance for that date.

Changing actions write to the group's setup. Before calling one, tell the user exactly what will change and wait \
for their yes. The result's `did` says what was done.
- create_group(name, members=[tenant ids], reporting_currency, fiscal_year_start_month?)
- suggest(group_id): a suggested standard account for every member account without a rule; existing rules stay.
- set_rule(group_id, member_tenant_id, account_id, standard_code, override_cross_class?, reason?): map one account \
as a confirmed rule. Mapping across classifications (an asset to a revenue code) needs override_cross_class=true.
- confirm(group_id, rules=["<member_tenant_id>/<account_id>", ...]) or confirm(group_id, min_confidence=0.9)
- delete_rule(group_id, member_tenant_id, account_id)
- set_fx_rate(group_id, rates=[{"from_currency": "GBP", "rate_type": "closing", "end_date": "2026-10-31", \
"rate": "1.27"}, {"from_currency": "GBP", "rate_type": "average", "start_date": "2026-10-01", \
"end_date": "2026-10-31", "rate": "1.26"}]): 1 from_currency = rate in the reporting currency (to_currency \
defaults to it). Closing rates at the consolidation date; average rates for the fiscal year to date and for each \
month. Rates come from the user; never make one up.
- add_elimination(group_id, entry_date, description, lines=[{"standard_code": "2400", "debit": "5000.00"}, \
{"standard_code": "1400", "credit": "5000.00"}]): a balanced entry in the reporting currency.
- consolidate(group_id, start, end, basis?, include_suggested?): whole months (start on a 1st, end on a month end). \
Stores the trial balance as of end, the P&L by month and the balance sheet. include_suggested=true is a preview \
using unconfirmed suggestions.

Then read the results with sync_report(group_id, "ProfitAndLoss" | "BalanceSheet" | "TrialBalance") and trace a \
consolidated line with sync_lineage(group_id, standard_code)."""


def _q(value: str) -> str:
    return quote(str(value), safe="")


def _need(action: str, args: dict, *names: str) -> None:
    missing = [n for n in names if args.get(n) in (None, "", [])]
    if missing:
        raise ToolError(f"{action} needs {', '.join(missing)}")


def _text(value) -> Any:
    """Amounts and rates go to the daemon as text, so no digit is lost on the way."""
    return value if value is None or isinstance(value, str) else str(value)


def _cut(items: list, max_rows: int) -> tuple[list, bool]:
    return items[:max_rows], len(items) > max_rows


def _base(args: dict) -> str:
    return f"/api/v1/groups/{_q(args['group_id'])}"


# -- read-only ----------------------------------------------------------------------------------------


def list_groups(daemon, args: dict) -> dict:
    groups = daemon.get("/api/v1/groups")["groups"]
    return {"groups": groups, "count": len(groups)}


def show_group(daemon, args: dict) -> dict:
    return {"tenant_id": args["group_id"], **daemon.get(_base(args))}


def show_mapping(daemon, args: dict) -> dict:
    base = _base(args)
    mapping = daemon.get(f"{base}/mapping", member=args.get("member_tenant_id"))
    chart = daemon.get(f"{base}/chart")
    rules = sorted(mapping["rules"], key=lambda r: (r["status"] == "confirmed", float(r["confidence"] or 0)))
    mapped = {r["key"] for r in rules}
    without = [a for a in mapping["source_accounts"] if a["key"] not in mapped]
    confirmed = sum(r["status"] == "confirmed" for r in rules)
    counts = {"rules": len(rules), "confirmed": confirmed, "suggested": len(rules) - confirmed,
              "accounts": len(mapping["source_accounts"]), "accounts_without_rule": len(without)}
    rules, rules_cut = _cut(rules, args["max_rows"])
    without, without_cut = _cut(without, args["max_rows"])
    return {
        "tenant_id": args["group_id"], "chart_name": chart["name"],
        "chart": [{k: a[k] for k in ("code", "name", "section", "classification", "role")} for a in chart["accounts"]],
        "counts": counts, "rules": rules, "accounts_without_rule": without, "truncated": rules_cut or without_cut,
    }


def validate(daemon, args: dict) -> dict:
    report = daemon.get(f"{_base(args)}/mapping/validate", as_of=args.get("as_of"), basis=args["basis"],
                        include_suggested=str(args["include_suggested"]).lower())
    cut = False
    for name in ("unmapped", "awaiting_confirmation", "problems"):
        report[name], more = _cut(report[name], args["max_rows"])
        cut = cut or more
    return {"tenant_id": args["group_id"], "status": "ready" if report["ready"] else "not ready", **report,
            "truncated": cut}


# -- changing -----------------------------------------------------------------------------------------


def create_group(daemon, args: dict) -> dict:
    body = {"name": args["name"], "members": args["members"], "reporting_currency": args["reporting_currency"],
            "fiscal_year_start_month": args.get("fiscal_year_start_month") or 1}
    group = daemon.post("/api/v1/groups", body)
    members = ", ".join(m["tenant_id"] + (f" ({m['name']})" if m["name"] else "") for m in group["members"])
    return {"tenant_id": group["group_id"], "status": "created", "group": group,
            "did": f"Created consolidation group {group['group_id']} ({group['name']}) with members {members}, "
                   f"reporting in {group['reporting_currency']} on the standard chart {group['chart_name']}. "
                   "Next: suggest, to map every member account."}


def suggest(daemon, args: dict) -> dict:
    result = daemon.post(f"{_base(args)}/mapping/suggest")
    added, cut = _cut(result["added"], args["max_rows"])
    return {"tenant_id": args["group_id"], "status": "suggested", "added": added, "kept": result["kept"],
            "no_suggestion": result["no_suggestion"], "truncated": cut,
            "did": f"Added {len(result['added'])} suggested rule(s) to {args['group_id']}. {result['kept']} "
                   f"account(s) already had a rule and were left as they were; {len(result['no_suggestion'])} got "
                   "no suggestion. Suggestions are not used until a person confirms them."}


def set_rule(daemon, args: dict) -> dict:
    path = f"{_base(args)}/mapping/{_q(args['member_tenant_id'])}/{_q(args['account_id'])}"
    rule = daemon.put(path, {"standard_code": args["standard_code"],
                             "override_cross_class": args["override_cross_class"], "reason": args.get("reason")})
    across = " across classifications" if rule["cross_class_override"] else ""
    return {"tenant_id": args["group_id"], "status": "confirmed", "rule": rule,
            "did": f"Mapped {rule['member_tenant_id']} account {rule['account_name']} ({rule['account_id']}) to "
                   f"standard account {rule['standard_code']}{across}, as a confirmed rule by "
                   f"{rule['confirmed_by']}."}


def confirm(daemon, args: dict) -> dict:
    body: dict[str, Any] = {}
    if args.get("rules"):
        keys = []
        for item in args["rules"]:
            tenant, sep, account = str(item).partition("/")
            if not (sep and tenant and account):
                raise ToolError(f"rule {item!r}: give each as '<member_tenant_id>/<account_id>' (the rule's key)")
            keys.append({"member_tenant_id": tenant, "account_id": account})
        body["rules"] = keys
    elif args.get("min_confidence") is not None:
        body["min_confidence"] = args["min_confidence"]
    else:
        raise ToolError("confirm needs rules (keys from show_mapping) or min_confidence")
    confirmed = daemon.post(f"{_base(args)}/mapping/confirm", body)["confirmed"]
    shown, cut = _cut(confirmed, args["max_rows"])
    how = (f"{len(body['rules'])} named rule(s)" if "rules" in body
           else f"suggestions with confidence of at least {body['min_confidence']}")
    return {"tenant_id": args["group_id"], "status": "confirmed", "confirmed": shown, "truncated": cut,
            "did": f"Confirmed {len(confirmed)} suggested rule(s) in {args['group_id']} ({how}); "
                   "rules that were already confirmed are unchanged."}


def delete_rule(daemon, args: dict) -> dict:
    path = f"{_base(args)}/mapping/{_q(args['member_tenant_id'])}/{_q(args['account_id'])}"
    daemon.request("DELETE", path)
    return {"tenant_id": args["group_id"], "status": "deleted",
            "did": f"Removed the rule for {args['member_tenant_id']}/{args['account_id']} in {args['group_id']}. "
                   "The account has no rule now; the next suggest suggests one again."}


def set_fx_rate(daemon, args: dict) -> dict:
    rates = []
    for item in args["rates"]:
        if not isinstance(item, dict):
            raise ToolError("each rate is an object: from_currency, rate_type, end_date, start_date (average), rate")
        rates.append({k: (_text(v) if k == "rate" else v) for k, v in item.items()})
    stored = daemon.put(f"{_base(args)}/fx-rates", {"rates": rates})["set"]
    described = "; ".join(
        f"{r['rate_type']} {r['from_currency']}->{r['to_currency']} "
        f"{(r['start_date'] + '..') if r['start_date'] else ''}{r['end_date']} = {r['rate']}" for r in stored)
    return {"tenant_id": args["group_id"], "status": "set", "rates": stored,
            "did": f"Set {len(stored)} exchange rate(s) in {args['group_id']}: {described}."}


def add_elimination(daemon, args: dict) -> dict:
    lines = []
    for item in args["lines"]:
        if not isinstance(item, dict):
            raise ToolError("each line is an object: standard_code, and debit or credit")
        lines.append({k: (_text(v) if k in ("debit", "credit") else v) for k, v in item.items()})
    entry = daemon.post(f"{_base(args)}/eliminations", {"entry_date": args["entry_date"],
                                                       "description": args["description"], "lines": lines})
    return {"tenant_id": args["group_id"], "status": "added", "entry": entry,
            "did": f"Added elimination entry {entry['entry_id']} dated {entry['entry_date']} to {args['group_id']}: "
                   f"{entry['description']}, {len(entry['lines'])} lines in {entry['currency']}."}


def consolidate(daemon, args: dict) -> dict:
    result = daemon.post(f"{_base(args)}/consolidate", {"start": args["start"], "end": args["end"],
                                                         "basis": args["basis"],
                                                         "include_suggested": args["include_suggested"]})
    tb = result["trial_balance"]
    preview = ", a preview that used unconfirmed suggestions" if result["include_suggested"] else ""
    return {"tenant_id": args["group_id"], "snapshot_id": tb["snapshot_id"], "status": "consolidated", **result,
            "did": f"Consolidated {args['group_id']} for {result['start']}..{result['end']} ({result['basis']}"
                   f"{preview}) and stored the trial balance as of {tb['as_of']} (snapshot {tb['snapshot_id']}), "
                   f"the P&L by month and the balance sheet in {result['currency']}. Read them with "
                   f"sync_report(\"{args['group_id']}\", \"ProfitAndLoss\" or \"BalanceSheet\")."}


HANDLERS: dict[str, tuple[tuple[str, ...], Callable[[Any, dict], dict]]] = {
    "list_groups": ((), list_groups),
    "show_group": (("group_id",), show_group),
    "show_mapping": (("group_id",), show_mapping),
    "validate": (("group_id",), validate),
    "create_group": (("name", "members", "reporting_currency"), create_group),
    "suggest": (("group_id",), suggest),
    "set_rule": (("group_id", "member_tenant_id", "account_id", "standard_code"), set_rule),
    "confirm": (("group_id",), confirm),
    "delete_rule": (("group_id", "member_tenant_id", "account_id"), delete_rule),
    "set_fx_rate": (("group_id", "rates"), set_fx_rate),
    "add_elimination": (("group_id", "entry_date", "description", "lines"), add_elimination),
    "consolidate": (("group_id", "start", "end"), consolidate),
}


def run(daemon, action: str, args: dict) -> dict:
    """One ``sync_coa_map`` call: check what the action needs, call the daemon, describe a change."""
    if action not in HANDLERS:
        raise ToolError(f"unknown action {action!r}; one of {', '.join(HANDLERS)}")
    needed, handler = HANDLERS[action]
    _need(action, args, *needed)
    args = {**args, "max_rows": max(1, min(int(args.get("max_rows") or 200), 2000))}
    result = handler(daemon, args)
    result["action"] = action
    result["changed"] = action in CHANGE_ACTIONS
    return result
