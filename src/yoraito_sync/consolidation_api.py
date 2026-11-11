"""Daemon endpoints for chart-of-accounts mapping and multi-company consolidation.

An HTTP face on :mod:`yoraito_core.consolidation`. A group lives in its own
tenant (``group-<slug>``) beside its member companies, and every part of its
setup is a snapshot dataset there, so each change keeps its history.

``GET`` / ``POST /api/v1/groups``
    List the groups; create one (``name``, ``members``, ``reporting_currency``,
    optional ``slug`` and ``fiscal_year_start_month``). Members are companies
    yoraito-sync knows: connected, or with data on this computer.
``GET`` / ``PATCH /api/v1/groups/{group_id}``
    One group with a count of its rules, rates and eliminations and its last
    consolidation; change its name, members, currency or fiscal year start.
``GET`` / ``PUT .../chart``
    The standard chart; replace it with a custom one (validated first).
``GET .../mapping``
    Every rule and every member account (``?member=`` for one company).
``POST .../mapping/suggest``
    A suggested rule for every account without one; existing rules are kept.
``PUT`` / ``DELETE .../mapping/{tenant}/{account_id}``
    Map one account by hand (a confirmed rule), or remove its rule.
``POST .../mapping/confirm``
    Confirm suggestions: ``rules`` (``member_tenant_id`` and ``account_id``
    each) or every one at or above ``min_confidence``.
``GET .../mapping/validate``
    What stands between the mapping and a consolidation (``as_of``, ``basis``,
    ``include_suggested``).
``GET`` / ``PUT`` / ``DELETE .../fx-rates``, ``GET`` / ``POST .../eliminations``, ``DELETE .../eliminations/{entry_id}``
    Exchange rates (closing at a date, average for a period) and elimination
    entries in the reporting currency.
``POST .../consolidate``
    Consolidate whole months ``start``..``end``: the trial balance as of
    ``end``, what each line is made of, the P&L by month and the balance sheet,
    all stored in the group tenant. ``/api/v1/tenants/{group_id}/reports/...``
    then serve the reports like any company's.
``GET .../trial-balance``
    The consolidated trial balance with every amount behind each line: the last
    stored one, or with ``as_of`` one computed now and not stored.

Amounts and rates are exact decimal text. Errors are JSON ``{"error", "message"}``:
404 for an unknown group, rule or entry, 400 for a request the rules refuse,
409 when data or setup is missing (mapping incomplete, rates or a member's
trial balance missing; the body lists what).

Changes are recorded as made by the OS user running the daemon
(``Services.user_name``). The daemon is local and single-user; a name taken
from the request would let any caller sign as someone else.
"""

from __future__ import annotations

import re
import threading
from collections import defaultdict
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from yoraito_core import consolidation as cons
from yoraito_core.consolidation.chart import SECTION
from yoraito_core.consolidation.group import GROUP_PREFIX
from yoraito_core.mcp import jsonable
from yoraito_core.storage import SnapshotInfo, SnapshotStore

Basis = Literal["Accrual", "Cash"]
_GROUP = re.compile(r"^group-[a-z0-9][a-z0-9-]{0,99}$")
_TENANT = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
ZERO = Decimal(0)
CONTRIBUTION_FIELDS = ("contributor", "member_tenant_id", "source_system", "account_id", "account_code",
                       "account_name", "local_amount", "local_currency", "rate_type", "rate", "amount", "source_ref")


def is_group(tenant_id: str) -> bool:
    return tenant_id.startswith(GROUP_PREFIX)


def group_name(store: SnapshotStore, group_id: str) -> str:
    """The group's name; empty for a group tenant without its setup."""
    try:
        return cons.load_group(store, group_id).name
    except cons.ConsolidationError:
        return ""


class Refused(Exception):
    """An answer other than 200, as ``{"error": code, "message": ..., **extra}``."""

    def __init__(self, status: int, error: str, message: str, **extra) -> None:
        super().__init__(message)
        self.status, self.error, self.message, self.extra = status, error, message, extra


# -- request bodies -----------------------------------------------------------------------------


class MemberIn(BaseModel):
    tenant_id: str
    name: str | None = Field(default=None, max_length=200)


class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    members: list[str | MemberIn] = Field(min_length=1, max_length=100)
    reporting_currency: str
    slug: str | None = Field(default=None, max_length=100)
    fiscal_year_start_month: int = Field(default=1, ge=1, le=12)


class GroupPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    members: list[str | MemberIn] | None = Field(default=None, min_length=1, max_length=100)
    reporting_currency: str | None = None
    fiscal_year_start_month: int | None = Field(default=None, ge=1, le=12)


class ChartAccountIn(BaseModel):
    code: str
    name: str
    section: str
    keywords: list[str] = Field(default_factory=list)
    role: str | None = None
    classification: str | None = None  # taken from the section when left out


class ChartIn(BaseModel):
    name: str
    accounts: list[ChartAccountIn] = Field(min_length=1, max_length=5000)


class RuleIn(BaseModel):
    standard_code: str
    override_cross_class: bool = False
    reason: str | None = Field(default=None, max_length=500)


class RuleKey(BaseModel):
    member_tenant_id: str
    account_id: str


class ConfirmIn(BaseModel):
    rules: list[RuleKey] | None = Field(default=None, max_length=10_000)
    min_confidence: float | None = Field(default=None, ge=0, le=1)


class RateIn(BaseModel):
    from_currency: str
    to_currency: str | None = None  # the group's reporting currency when left out
    rate_type: Literal["closing", "average"]
    end_date: date
    start_date: date | None = None  # average rates only
    rate: Decimal  # 1 from_currency = rate to_currency; send it as text to keep every digit
    note: str | None = Field(default=None, max_length=500)


class RatesIn(BaseModel):
    rates: list[RateIn] = Field(min_length=1, max_length=1000)


class LineIn(BaseModel):
    standard_code: str
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    memo: str | None = Field(default=None, max_length=500)


class EntryIn(BaseModel):
    entry_date: date
    description: str = Field(max_length=500)
    lines: list[LineIn] = Field(max_length=500)
    entry_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.-]{1,64}$")  # replace this entry


class ConsolidateIn(BaseModel):
    start: date
    end: date
    basis: Basis = "Accrual"
    include_suggested: bool = False


# -- JSON shapes ---------------------------------------------------------------------------------


def account_json(a: cons.SourceAccount) -> dict:
    return {"key": f"{a.tenant_id}/{a.account_id}", "member_tenant_id": a.tenant_id,
            "source_system": a.source_system, "account_id": a.account_id, "account_code": a.account_code,
            "account_name": a.account_name, "account_type": a.account_type, "classification": a.classification}


def rule_json(r: cons.MappingRule) -> dict:
    return {"key": f"{r.member_tenant_id}/{r.account_id}", **r.to_dict()}


def balance_json(b: cons.AccountBalance) -> dict:
    return {**account_json(b.account), "balance": b.balance, "currency": b.currency,
            "suggested_code": b.suggested_code}


def report_json(r: cons.MappingReport, include_suggested: bool = False) -> dict:
    return {
        "as_of": r.as_of, "ready": r.ready(include_suggested), "summary": r.summary(), "rules": r.rules,
        "confirmed": r.confirmed, "unmapped": [balance_json(b) for b in r.unmapped],
        "awaiting_confirmation": [balance_json(b) for b in r.awaiting_confirmation],
        "problems": [{"problem": p.problem, "detail": p.detail, "rule": rule_json(p.rule) if p.rule else None,
                      "entry_id": p.entry_id} for p in r.problems],
        "missing_data": list(r.missing_data),
    }


def group_json(g: cons.ConsolidationGroup) -> dict:
    return {"group_id": g.group_id, "kind": "group", "name": g.name, "reporting_currency": g.reporting_currency,
            "fiscal_year_start_month": g.fiscal_year_start_month, "chart_name": g.chart_name,
            "members": [{"tenant_id": m.tenant_id, "name": m.name} for m in g.members],
            "created_by": g.created_by, "created_at": g.created_at, "updated_by": g.updated_by,
            "updated_at": g.updated_at}


def chart_json(chart: cons.StandardChart) -> dict:
    return {"name": chart.name, "accounts": [{
        "code": a.code, "name": a.name, "section": a.section,
        "section_title": SECTION[a.section].title if a.section in SECTION else None,
        "classification": a.classification, "statement": SECTION[a.section].statement if a.section in SECTION else None,
        "role": a.role, "keywords": list(a.keywords)} for a in chart.ordered()]}


def entry_json(e: cons.EliminationEntry) -> dict:
    return {"entry_id": e.entry_id, "entry_date": e.entry_date, "description": e.description, "currency": e.currency,
            "lines": [asdict(line) for line in e.lines], "created_by": e.created_by, "created_at": e.created_at}


def needed_json(n: cons.NeededRate) -> dict:
    return {**asdict(n), "description": n.describe()}


def translation_json(m: cons.MemberTranslation) -> dict:
    return {"tenant_id": m.member.tenant_id, "name": m.member.label, "currency": m.currency,
            "trial_balance_snapshot_id": m.snapshot_id, "closing_rate": m.closing_rate,
            "average_rate": m.average_rate, "cta": m.cta}


def contribution_json(item: cons.Contribution) -> dict:
    return {"contributor": item.kind, **{f: getattr(item, f) for f in CONTRIBUTION_FIELDS[1:]}}


def line_json(code: str, name: str, section: str | None, classification: str | None, debit: Decimal,
              credit: Decimal, contributions: list[dict]) -> dict:
    """A consolidated trial balance line with what it is made of: each member's total (translated, CTA
    included) and the eliminations, from the contributions themselves."""
    by_member: dict[str, Decimal] = {}
    eliminations = ZERO
    for item in contributions:
        if item["contributor"] == "elimination":
            eliminations += item["amount"]
        else:
            by_member[item["member_tenant_id"]] = by_member.get(item["member_tenant_id"], ZERO) + item["amount"]
    return {"code": code, "name": name, "section": section, "classification": classification, "debit": debit,
            "credit": credit, "net": debit - credit, "by_member": by_member, "eliminations": eliminations,
            "contributions": contributions}


def error_body(exc: cons.ConsolidationError) -> tuple[int, dict]:
    if isinstance(exc, cons.MappingIncompleteError):
        return 409, {"error": "mapping_incomplete", "message": str(exc), "report": report_json(exc.report)}
    if isinstance(exc, cons.MissingRateError):
        return 409, {"error": "missing_rates", "message": str(exc), "missing": [needed_json(m) for m in exc.missing]}
    if isinstance(exc, cons.MissingDataError):
        return 409, {"error": "missing_data", "message": str(exc)}
    if isinstance(exc, cons.ChartError):
        return 400, {"error": "invalid_chart", "message": str(exc), "problems": exc.problems}
    if isinstance(exc, cons.MappingError):
        return 400, {"error": "mapping_refused", "message": str(exc)}
    return 400, {"error": "consolidation_refused", "message": str(exc)}


def detail_for(store: SnapshotStore, group_id: str, info: SnapshotInfo) -> SnapshotInfo | None:
    """The ``consolidation_detail`` snapshot written with a stored group trial balance: same
    parameters, written with it or just after it."""
    found = [i for i in store.snapshots(group_id, "consolidation_detail")
             if i.params == info.params and i.created_at >= info.created_at]
    return min(found, key=lambda i: i.created_at) if found else None


def stored_contributions(store: SnapshotStore, group_id: str, info: SnapshotInfo) -> tuple[SnapshotInfo | None,
                                                                                            dict[str, list[dict]]]:
    """Every amount behind each line of a stored group trial balance, by standard code."""
    detail = detail_for(store, group_id, info)
    by_code: dict[str, list[dict]] = defaultdict(list)
    if detail is not None:
        _, table = store.read(group_id, "consolidation_detail", detail.snapshot_id)
        for row in table.to_pylist():
            by_code[row["standard_code"]].append({f: row[f] for f in CONTRIBUTION_FIELDS})
    return detail, by_code


# -- routes ----------------------------------------------------------------------------------------


def register(api: FastAPI, s) -> None:
    """Add the routes to the daemon's app; ``s`` is the daemon's ``Services``."""
    # Each change reads a dataset, edits it and writes it back: one at a time, or two could lose an edit.
    lock = threading.Lock()
    prefix = "/api/v1/groups/{group_id}"

    @api.exception_handler(Refused)
    async def refused(request: Request, exc: Refused):
        return JSONResponse(jsonable({"error": exc.error, "message": exc.message, **exc.extra}),
                            status_code=exc.status)

    @api.exception_handler(cons.ConsolidationError)
    async def consolidation_error(request: Request, exc: cons.ConsolidationError):
        status, body = error_body(exc)
        return JSONResponse(jsonable(body), status_code=status)

    def load(group_id: str) -> cons.ConsolidationGroup:
        if not _GROUP.match(group_id):
            raise Refused(404, "unknown_group", f"{group_id!r} is not a group id (they look like group-<name>)")
        try:
            return cons.load_group(s.store, group_id)
        except cons.ConsolidationError:
            raise Refused(404, "unknown_group", f"there is no consolidation group {group_id}") from None

    def companies() -> dict[str, str]:
        """Companies a group can hold, with their names: connected ones and any with data here (the demo)."""
        names = {t: info.get("company_name") or "" for t, info in s.registry.all().items()}
        for tenant in s.store.tenants():
            if not is_group(tenant):
                names.setdefault(tenant, "")
        return names

    def members(items: list[str | MemberIn]) -> list[cons.Member]:
        known = companies()
        out = []
        for item in items:
            tenant_id, name = (item, None) if isinstance(item, str) else (item.tenant_id, item.name)
            if is_group(tenant_id):
                raise Refused(400, "group_as_member", f"{tenant_id} is a group; a group's members are companies")
            if not _TENANT.match(tenant_id) or tenant_id not in known:
                listed = ", ".join(sorted(known)) or "none yet"
                raise Refused(400, "unknown_company", f"{tenant_id} is not a connected company (companies: {listed})")
            out.append(cons.Member(tenant_id, name or known[tenant_id] or None))
        return out

    def unknown_member(group: cons.ConsolidationGroup, tenant_id: str) -> Refused:
        return Refused(404, "unknown_member", f"{tenant_id} is not a member of {group.group_id} "
                                              f"(members: {', '.join(group.member_ids)})")

    # -- groups ------------------------------------------------------------------------------------

    @api.get("/api/v1/groups")
    def list_groups():
        return jsonable({"groups": [group_json(g) for g in cons.list_groups(s.store)]})

    @api.post("/api/v1/groups", status_code=201)
    def create_group(body: GroupIn):
        chosen = members(body.members)
        with lock:
            group_id = cons.group_tenant_id(body.slug or body.name)
            if s.store.latest(group_id, "consolidation_group") is not None:
                raise Refused(409, "group_exists", f"{group_id} already exists; choose another name or slug")
            group = cons.create_group(s.store, body.name, chosen, body.reporting_currency, created_by=s.user_name,
                                      slug=body.slug, fiscal_year_start_month=body.fiscal_year_start_month)
        return jsonable(group_json(group))

    @api.get(prefix)
    def show_group(group_id: str):
        group = load(group_id)
        rules = cons.load_mapping(s.store, group_id)
        confirmed = sum(r.confirmed for r in rules)
        tb = s.store.latest(group_id, "trial_balance")
        last = None if tb is None else {
            "trial_balance_snapshot_id": tb.snapshot_id, "created_at": tb.created_at, "as_of": tb.params.get("as_of"),
            "basis": tb.params.get("accounting_method"), "include_suggested": tb.params.get("include_suggested"),
            "members": tb.params.get("members")}
        return jsonable({
            **group_json(group),
            "setup": {"rules": len(rules), "confirmed": confirmed, "suggested": len(rules) - confirmed,
                      "fx_rates": len(cons.load_fx_rates(s.store, group_id)),
                      "eliminations": len(cons.load_eliminations(s.store, group_id))},
            "last_consolidation": last,
            "reports": [{"report": i.params.get("report"), "report_key": i.partition, "snapshot_id": i.snapshot_id,
                         "created_at": i.created_at} for i in s.store.current(group_id, "report_cells")],
        })

    @api.patch(prefix)
    def update_group(group_id: str, body: GroupPatch):
        load(group_id)
        chosen = members(body.members) if body.members is not None else None
        with lock:
            group = cons.update_group(s.store, group_id, updated_by=s.user_name, name=body.name, members=chosen,
                                      reporting_currency=body.reporting_currency,
                                      fiscal_year_start_month=body.fiscal_year_start_month)
        return jsonable(group_json(group))

    # -- the standard chart -------------------------------------------------------------------------

    @api.get(prefix + "/chart")
    def get_chart(group_id: str):
        load(group_id)
        return jsonable({"group_id": group_id, **chart_json(cons.load_chart(s.store, group_id))})

    @api.put(prefix + "/chart")
    def put_chart(group_id: str, body: ChartIn):
        load(group_id)
        chart = cons.StandardChart(body.name, tuple(
            cons.StandardAccount(a.code, a.name, a.section, tuple(a.keywords), a.role, a.classification)
            for a in body.accounts))
        with lock:
            chart = cons.set_chart(s.store, group_id, chart, updated_by=s.user_name)
        return jsonable({"group_id": group_id, **chart_json(chart)})

    # -- mapping rules ------------------------------------------------------------------------------

    @api.get(prefix + "/mapping")
    def get_mapping(group_id: str, member: str | None = None):
        group = load(group_id)
        if member is not None and member not in group.member_ids:
            raise unknown_member(group, member)
        rules = [r for r in cons.load_mapping(s.store, group_id) if member is None or r.member_tenant_id == member]
        accounts = [a for t in ([member] if member else group.member_ids) for a in cons.source_accounts(s.store, t)]
        return jsonable({"group_id": group_id, "chart_name": group.chart_name, "rules": [rule_json(r) for r in rules],
                         "source_accounts": [account_json(a) for a in accounts]})

    @api.post(prefix + "/mapping/suggest")
    def suggest(group_id: str):
        load(group_id)
        with lock:
            result = cons.suggest_mappings(s.store, group_id)
        return jsonable({"group_id": group_id, "added": [rule_json(r) for r in result.added], "kept": result.kept,
                         "no_suggestion": [account_json(a) for a in result.no_suggestion]})

    @api.post(prefix + "/mapping/confirm")
    def confirm(group_id: str, body: ConfirmIn):
        load(group_id)
        keys = None if body.rules is None else [(k.member_tenant_id, k.account_id) for k in body.rules]
        with lock:
            confirmed = cons.confirm_rules(s.store, group_id, confirmed_by=s.user_name, keys=keys,
                                           min_confidence=body.min_confidence)
        return jsonable({"group_id": group_id, "confirmed": [rule_json(r) for r in confirmed]})

    @api.get(prefix + "/mapping/validate")
    def validate(group_id: str, as_of: date | None = None, basis: Basis = "Accrual", include_suggested: bool = False):
        load(group_id)
        report = cons.validate_mapping(s.store, group_id, as_of, basis, include_suggested)
        return jsonable({"group_id": group_id, **report_json(report, include_suggested)})

    @api.put(prefix + "/mapping/{tenant_id}/{account_id:path}")
    def set_rule(group_id: str, tenant_id: str, account_id: str, body: RuleIn):
        load(group_id)
        with lock:
            rule = cons.set_rule(s.store, group_id, tenant_id, account_id, body.standard_code,
                                 confirmed_by=s.user_name, override_cross_class=body.override_cross_class,
                                 reason=body.reason)
        return jsonable(rule_json(rule))

    @api.delete(prefix + "/mapping/{tenant_id}/{account_id:path}")
    def delete_rule(group_id: str, tenant_id: str, account_id: str):
        load(group_id)
        with lock:
            deleted = cons.delete_rule(s.store, group_id, tenant_id, account_id)
        if not deleted:
            raise Refused(404, "no_rule", f"{tenant_id}/{account_id} has no rule in {group_id}")
        return {"group_id": group_id, "deleted": f"{tenant_id}/{account_id}"}

    # -- exchange rates and eliminations ------------------------------------------------------------

    @api.get(prefix + "/fx-rates")
    def get_rates(group_id: str):
        group = load(group_id)
        return jsonable({"group_id": group_id, "reporting_currency": group.reporting_currency,
                         "rates": [asdict(r) for r in cons.load_fx_rates(s.store, group_id)]})

    @api.put(prefix + "/fx-rates")
    def put_rates(group_id: str, body: RatesIn):
        group = load(group_id)
        rates = [cons.FxRate(r.from_currency, r.to_currency or group.reporting_currency, r.rate_type, r.end_date,
                             r.rate, r.start_date, r.note) for r in body.rates]
        with lock:
            stored = cons.set_fx_rates(s.store, group_id, rates, entered_by=s.user_name)
        return jsonable({"group_id": group_id, "set": [asdict(r) for r in stored]})

    @api.delete(prefix + "/fx-rates")
    def delete_rate(group_id: str, from_currency: str, rate_type: Literal["closing", "average"], end_date: date,
                    to_currency: str | None = None, start_date: date | None = None):
        group = load(group_id)
        to_currency = to_currency or group.reporting_currency
        with lock:
            deleted = cons.delete_fx_rate(s.store, group_id, from_currency, to_currency, rate_type, end_date,
                                          start_date)
        if not deleted:
            raise Refused(404, "no_rate", f"no {rate_type} {from_currency}->{to_currency} rate for "
                                          f"{start_date.isoformat() + '..' if start_date else ''}{end_date.isoformat()}")
        return {"group_id": group_id, "deleted": True}

    @api.get(prefix + "/eliminations")
    def get_eliminations(group_id: str):
        group = load(group_id)
        return jsonable({"group_id": group_id, "currency": group.reporting_currency,
                         "entries": [entry_json(e) for e in cons.load_eliminations(s.store, group_id)]})

    @api.post(prefix + "/eliminations", status_code=201)
    def add_elimination(group_id: str, body: EntryIn):
        load(group_id)
        lines = [cons.EliminationLine(line.standard_code, line.debit, line.credit, line.memo) for line in body.lines]
        with lock:
            entry = cons.add_elimination(s.store, group_id, body.entry_date, body.description, lines,
                                         created_by=s.user_name, entry_id=body.entry_id)
        return jsonable({"group_id": group_id, **entry_json(entry)})

    @api.delete(prefix + "/eliminations/{entry_id}")
    def delete_elimination(group_id: str, entry_id: str):
        load(group_id)
        with lock:
            deleted = cons.delete_elimination(s.store, group_id, entry_id)
        if not deleted:
            raise Refused(404, "no_entry", f"{group_id} has no elimination entry {entry_id}")
        return {"group_id": group_id, "deleted": entry_id}

    # -- consolidation ------------------------------------------------------------------------------

    @api.post(prefix + "/consolidate")
    def consolidate(group_id: str, body: ConsolidateIn):
        load(group_id)
        with lock:
            out = cons.write_consolidation(s.store, group_id, body.start, body.end, body.basis,
                                           body.include_suggested)
        tb, pnl = out["consolidated_trial_balance"], out["consolidated_profit_and_loss"]
        debit, credit = tb.totals()
        (tb_info, tb_created), (detail_info, detail_created) = out["trial_balance"], out["consolidation_detail"]
        return jsonable({
            "group_id": group_id, "start": body.start, "end": body.end, "basis": body.basis, "currency": tb.currency,
            "include_suggested": body.include_suggested,
            "trial_balance": {"snapshot_id": tb_info.snapshot_id, "created": tb_created, "as_of": tb.as_of,
                              "period_start": tb.period_start, "lines": len(tb.lines), "debit": debit,
                              "credit": credit, "balanced": debit == credit},
            "consolidation_detail": {"snapshot_id": detail_info.snapshot_id, "created": detail_created,
                                     "rows": detail_info.row_count},
            "reports": {name: {"snapshot_id": info.snapshot_id, "created": created, "report_key": info.partition}
                        for name, (info, created) in out["reports"].items()},
            "members": [translation_json(m) for m in tb.members],
            "pnl_sources": {f"{t}/{m}": source for (t, m), source in sorted(pnl.sources.items())},
        })

    @api.get(prefix + "/trial-balance")
    def group_trial_balance(group_id: str, as_of: date | None = None, basis: Basis = "Accrual",
                            include_suggested: bool = False):
        load(group_id)
        if as_of is not None:
            tb = cons.consolidated_trial_balance(s.store, group_id, as_of, basis, include_suggested)
            debit, credit = tb.totals()
            return jsonable({
                "group_id": group_id, "stored": False, "as_of": tb.as_of, "period_start": tb.period_start,
                "currency": tb.currency, "basis": basis, "include_suggested": include_suggested,
                "debit": debit, "credit": credit, "balanced": debit == credit,
                "members": [translation_json(m) for m in tb.members],
                "lines": [line_json(line.code, line.account.name, line.account.section, line.account.classification,
                                    line.debit, line.credit, [contribution_json(c) for c in line.contributions])
                          for line in tb.lines],
            })
        try:
            info, table = s.store.read(group_id, "trial_balance")
        except KeyError:
            raise Refused(404, "not_consolidated", f"{group_id} has not been consolidated yet: run consolidate, "
                                                   "or pass as_of to compute a trial balance without storing it") from None
        rows = table.to_pylist()
        detail, by_code = stored_contributions(s.store, group_id, info)
        debit = sum((r["debit"] for r in rows), ZERO)
        credit = sum((r["credit"] for r in rows), ZERO)
        return jsonable({
            "group_id": group_id, "stored": True, "snapshot_id": info.snapshot_id,
            "detail_snapshot_id": detail.snapshot_id if detail else None, "created_at": info.created_at,
            "as_of": info.params.get("as_of"), "currency": rows[0]["currency"] if rows else None,
            "basis": info.params.get("accounting_method"), "include_suggested": info.params.get("include_suggested"),
            "debit": debit, "credit": credit, "balanced": debit == credit,
            "members": [{"tenant_id": t, "trial_balance_snapshot_id": snapshot}
                        for t, snapshot in (info.params.get("members") or {}).items()],
            "lines": [line_json(r["account_code"], r["account_name"], r["account_type"], r["classification"],
                                r["debit"], r["credit"], by_code.get(r["account_code"], [])) for r in rows],
        })
