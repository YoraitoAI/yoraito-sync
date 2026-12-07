"""Daemon endpoints for AI clients (the MCP server) and other programmatic callers.

``POST /api/v1/tenants/{tenant}/query``
    Read-only SQL over a company's datasets (``general_ledger``,
    ``trial_balance``, ``master_data``, ``documents``, ``budget``, ``report_cells``), through
    ``SnapshotStore.sql_readonly``: one SELECT, no file access, a row limit and a
    timeout. Numbers come back as exact decimal text.
``GET /api/v1/tenants/{tenant}/lineage/trial-balance/{account_id}``
    Where a trial balance figure came from: the stored snapshot and its source
    reference, the account's ledger lines by month, the largest lines, and how
    the stored ledger compares with the balance. For a consolidation group
    (``account_id`` a standard code): every member account, elimination and
    translation adjustment behind the consolidated line.
``GET`` / ``PUT /api/v1/sync/schedule``
    Read or change how often every company is synced.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

import duckdb
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from yoraito_core.ledger import DATASETS
from yoraito_core.mcp import jsonable

from .consolidation_api import is_group, stored_contributions

# Income-statement classifications: their trial balance figure is the fiscal
# year to date; balance-sheet accounts carry everything since the books began.
PNL_CLASSES = {"Revenue", "Income", "Expense", "Expenses", "Cost of Sales"}


class QueryBody(BaseModel):
    sql: str = Field(min_length=1, max_length=20_000)
    params: list[str | int | float | bool | None] = Field(default_factory=list, max_length=100)
    limit: int = Field(default=500, ge=1, le=10_000)


class ScheduleBody(BaseModel):
    interval_minutes: int = Field(ge=0, le=10_080)  # 0 turns the schedule off; at most a week


def _datasets_named(sql: str) -> list[str]:
    return [d for d in DATASETS if re.search(rf"\b{d}\b", sql, re.IGNORECASE)]


def _error_text(exc: Exception) -> str:
    return str(exc).strip().splitlines()[0][:300] if str(exc).strip() else type(exc).__name__


def register(api: FastAPI, s) -> None:
    """Add the routes to the daemon's app; ``s`` is the daemon's ``Services``."""

    def known_tenant(tenant_id: str) -> None:
        try:
            known = tenant_id in s.store.tenants() or s.registry.get(tenant_id) is not None
        except ValueError:
            known = False
        if not known:
            raise HTTPException(404, "unknown_tenant")

    @api.post("/api/v1/tenants/{tenant_id}/query")
    def query(tenant_id: str, body: QueryBody):
        known_tenant(tenant_id)
        try:
            result = s.store.sql_readonly(tenant_id, body.sql, body.params, limit=body.limit, timeout_seconds=30)
        except TimeoutError as exc:
            raise HTTPException(400, f"query_timeout: {exc}") from None
        except (ValueError, duckdb.Error) as exc:
            raise HTTPException(400, f"query_refused: {_error_text(exc)}") from None
        datasets = {}
        for name in _datasets_named(body.sql):
            current = s.store.current(tenant_id, name)
            datasets[name] = {
                "snapshots": len(current),
                "latest_snapshot_id": max((i.snapshot_id for i in current), default=None),
                "pulled_at": max((i.created_at for i in current), default=None),
            }
        return {
            "tenant_id": tenant_id,
            "columns": result.columns,
            "rows": [jsonable(list(r)) for r in result.rows],
            "truncated": result.truncated,
            "datasets": datasets,
        }

    @api.get("/api/v1/tenants/{tenant_id}/lineage/trial-balance/{account_id}")
    def trial_balance_lineage(tenant_id: str, account_id: str, snapshot: str | None = None, max_lines: int = 20):
        known_tenant(tenant_id)
        try:
            info, table = s.store.read(tenant_id, "trial_balance", snapshot)
        except (KeyError, ValueError):
            raise HTTPException(404, "no_trial_balance") from None
        row = next((r for r in table.to_pylist() if r["account_id"] == account_id), None)
        if row is None:
            raise HTTPException(404, "unknown_account")
        balance = (row["debit"] or Decimal(0)) - (row["credit"] or Decimal(0))
        as_of: date = row["as_of"]
        result = {
            "tenant_id": tenant_id,
            "account": {k: row.get(k) for k in ("account_id", "account_code", "account_name", "account_type",
                                                "classification")},
            "trial_balance": {"as_of": as_of, "debit": row["debit"], "credit": row["credit"], "net": balance,
                              "currency": row["currency"], "snapshot_id": info.snapshot_id,
                              "pulled_at": info.created_at, "source_ref": row["source_ref"]},
            "ledger": None,
        }
        if is_group(tenant_id):
            detail, by_code = stored_contributions(s.store, tenant_id, info)
            result["consolidation"] = {"detail_snapshot_id": detail.snapshot_id if detail else None,
                                       "contributions": by_code.get(account_id, [])}
            result["note"] = ("A consolidated line: each contribution is a member company's account translated into "
                              "the group's currency, an elimination entry, or a member's currency translation "
                              "adjustment, and together they make up the balance. Use sync_lineage on a member's "
                              "account for its ledger lines.")
            return jsonable(result)
        if not s.store.current(tenant_id, "general_ledger"):
            result["note"] = "No general ledger is stored for this company yet, so the balance cannot be traced to lines."
            return jsonable(result)

        state = s.states.load(tenant_id)
        fiscal_month = date.fromisoformat(state.history_start).month if state else 1
        fy_start = date(as_of.year if as_of.month >= fiscal_month else as_of.year - 1, fiscal_month, 1)
        is_pnl = (row.get("classification") or "") in PNL_CLASSES
        start = fy_start if is_pnl else None
        where = "account_id = ? AND transaction_date <= ?" + (" AND transaction_date >= ?" if start else "")
        params = [account_id, as_of] + ([start] if start else [])
        months = s.store.sql(tenant_id, f"""
            SELECT strftime(transaction_date, '%Y-%m') AS month, sum(debit) AS debit, sum(credit) AS credit,
                   sum(debit) - sum(credit) AS net, count(*) AS lines
            FROM general_ledger WHERE {where} GROUP BY 1 ORDER BY 1""", params).to_pylist()
        top = s.store.sql(tenant_id, f"""
            SELECT transaction_id, transaction_type, transaction_date, doc_number, contact_name, memo,
                   debit, credit, source_ref
            FROM general_ledger WHERE {where}
            ORDER BY abs(amount) DESC, transaction_date DESC LIMIT ?""", params + [max(1, min(max_lines, 200))]
                          ).to_pylist()
        span = s.store.sql(tenant_id, "SELECT min(transaction_date) AS first, max(transaction_date) AS last "
                                      "FROM general_ledger").to_pylist()[0]
        ledger_net = sum((m["net"] for m in months), Decimal(0))
        ledger = {
            "covers": {"from": span["first"], "to": span["last"]},
            "period": {"from": start, "to": as_of},
            "net": ledger_net,
            "months": months,
            "largest_lines": top,
        }
        if is_pnl:
            ledger["difference_from_trial_balance"] = balance - ledger_net
            result["note"] = ("An income or expense account: the trial balance is the fiscal year to date, so the "
                              "ledger lines from the fiscal year start should add up to it.")
        else:
            result["note"] = ("A balance-sheet account: its balance includes everything before the stored ledger "
                              "starts, so the ledger lines explain the movement, not the whole balance.")
        result["ledger"] = ledger
        return jsonable(result)

    @api.get("/api/v1/sync/schedule")
    def get_schedule():
        return {"interval_minutes": s.settings.sync_interval_minutes, "on": s.settings.sync_interval_minutes > 0}

    @api.put("/api/v1/sync/schedule")
    def set_schedule(body: ScheduleBody):
        s.settings.sync_interval_minutes = body.interval_minutes
        s.settings.save()
        s.runner.interval_minutes = body.interval_minutes
        if body.interval_minutes > 0:
            s.runner.start_schedule()
        return {"interval_minutes": body.interval_minutes, "on": body.interval_minutes > 0}
