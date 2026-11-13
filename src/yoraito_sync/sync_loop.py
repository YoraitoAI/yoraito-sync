"""The sync loop: keep each connected company's local copy current.

It works with any :class:`yoraito_core.connectors.base.Connector` (QuickBooks
Online, Xero, Zoho Books, TallyPrime, NetSuite and Sage Accounting today) and
never calls a provider directly.

A **full** sync pulls everything from ``history_start`` (default: the start of
the previous fiscal year) to the end of the current month. An **incremental**
sync asks the connector which ledger months changed since the last sync and
pulls those again, plus the current and previous month. Systems that cannot
tell what changed (``changed_months`` returns ``None``) get the last
``recent_months`` months pulled again instead.

A full sync happens on the first run, on request, once every
``full_refresh_days`` as a backstop, and whenever the connector raises
``FullSyncRequired`` (QuickBooks: last sync older than CDC's 30 days, or a CDC
list cut off at 1,000 objects).

State (non-secret) lives in ``~/.yoraito/sync/state/<tenant>.json``, every run
appends to ``~/.yoraito/sync/sync_log.jsonl``, and connected companies are
listed in ``~/.yoraito/sync/connections.json``.

Consolidation groups (``group-<name>``) sit in storage beside the companies but
have no accounting system behind them: their figures are computed from their
members'. The registry never lists one and the runner never syncs one.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from yoraito_core.connectors.base import Connector, FullSyncRequired, count_new_snapshots
from yoraito_core.connectors.quickbooks.pull import fiscal_year_start
from yoraito_core.consolidation.group import GROUP_PREFIX
from yoraito_core.storage import SnapshotStore

log = logging.getLogger(__name__)

_TENANT = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


def _check_tenant(tenant_id: str) -> str:
    if not _TENANT.match(tenant_id) or tenant_id in (".", ".."):
        raise ValueError(f"invalid tenant id: {tenant_id!r}")
    return tenant_id


def _is_group(tenant_id: str) -> bool:
    return tenant_id.startswith(GROUP_PREFIX)


def _not_group(tenant_id: str) -> str:
    if _is_group(tenant_id):
        raise ValueError(f"{tenant_id} is a consolidation group, not a company: it is consolidated from its "
                         "members, never connected or synced")
    return tenant_id


@dataclass
class SyncState:
    tenant_id: str
    history_start: str
    provider: str = ""
    basis: str = "Accrual"
    cdc_since: str | None = None  # when the last successful sync started (UTC, ISO)
    last_full_at: str | None = None


@dataclass
class SyncResult:
    tenant_id: str
    mode: str  # "full" or "incremental"
    started_at: str
    provider: str = ""
    finished_at: str = ""
    ok: bool = False
    reason: str = ""
    months: list[str] = field(default_factory=list)
    new_snapshots: int = 0
    notes: list[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class SyncStateStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def _path(self, tenant_id: str) -> Path:
        return self.root / "state" / f"{_check_tenant(tenant_id)}.json"

    def load(self, tenant_id: str) -> SyncState | None:
        path = self._path(tenant_id)
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        known = SyncState.__dataclass_fields__
        return SyncState(**{k: v for k, v in data.items() if k in known})

    def save(self, state: SyncState) -> None:
        path = self._path(state.tenant_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(state), indent=2), encoding="utf-8")
        tmp.replace(path)

    def remove(self, tenant_id: str) -> None:
        self._path(tenant_id).unlink(missing_ok=True)


class SyncLog:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def append(self, result: SyncResult) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(result.to_dict(), sort_keys=True) + "\n")

    def entries(self, tenant_id: str | None = None, limit: int = 50) -> list[dict]:
        if not self.path.exists():
            return []
        rows = [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if tenant_id:
            rows = [r for r in rows if r.get("tenant_id") == tenant_id]
        return rows[-limit:][::-1]


class ConnectionRegistry:
    """Connected companies, by tenant id: provider, the company's id in that
    system, and a label. No secrets; logins stay in the keychain."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def all(self) -> dict[str, dict]:
        if not self.path.exists():
            return {}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        # Before connectors, entries were keyed by QuickBooks realm id. A group is never a connection.
        return {(f"qbo-{k}" if k.isdigit() else k): ({"provider": "quickbooks", "account_id": k, **v}
                                                     if k.isdigit() else v)
                for k, v in data.items() if not _is_group(k)}

    def get(self, tenant_id: str) -> dict | None:
        return self.all().get(tenant_id)

    def add(self, tenant_id: str, provider: str, account_id: str, company_name: str = "", **extra) -> None:
        _not_group(_check_tenant(tenant_id))
        with self._lock:
            data = self.all()
            data[tenant_id] = {"provider": provider, "account_id": account_id, "company_name": company_name, **extra}
            self._write(data)

    def remove(self, tenant_id: str) -> None:
        with self._lock:
            data = self.all()
            data.pop(tenant_id, None)
            self._write(data)

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.path)


class TenantRecords:
    """A small JSON file of non-secret records by tenant id: the Excel for the web workbook of
    each company, the Google Sheet chosen for it."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def _all(self) -> dict[str, dict]:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    def get(self, tenant_id: str) -> dict:
        """A copy of the company's record; {} when there is none."""
        with self._lock:
            return json.loads(json.dumps(self._all().get(tenant_id, {})))

    def put(self, tenant_id: str, record: dict) -> None:
        _check_tenant(tenant_id)
        with self._lock:
            data = self._all()
            data[tenant_id] = record
            self._write(data)

    def remove(self, tenant_id: str) -> None:
        with self._lock:
            data = self._all()
            if data.pop(tenant_id, None) is not None:
                self._write(data)

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.path)


def default_history_start(today: date, fiscal_start_month: int) -> date:
    """Start of the previous fiscal year: enough for this-year-versus-last templates."""
    this_year = fiscal_year_start(today, fiscal_start_month)
    return date(this_year.year - 1, this_year.month, 1)


def month_end(day: date) -> date:
    return date(day.year + day.month // 12, day.month % 12 + 1, 1) - timedelta(days=1)


def month_key(day: date) -> str:
    return f"{day:%Y-%m}"


def months_back(today: date, count: int) -> set[str]:
    """``count`` months ending with ``today``'s month."""
    keys, cursor = set(), today.replace(day=1)
    for _ in range(max(count, 1)):
        keys.add(month_key(cursor))
        cursor = (cursor - timedelta(days=1)).replace(day=1)
    return keys


def run_sync(connector: Connector, store: SnapshotStore, states: SyncStateStore, sync_log: SyncLog, *,
             mode: str = "auto", today: date | None = None, now: datetime | None = None,
             full_refresh_days: int = 7, recent_months: int = 3, history_start: date | None = None) -> SyncResult:
    """One sync of one company. Never raises: the outcome is in the result and the log."""
    now = now or datetime.now(timezone.utc)
    today = today or now.date()
    tenant = connector.tenant_id
    result = SyncResult(tenant_id=tenant, provider=connector.provider, mode="full", started_at=now.isoformat())
    created = 0
    try:
        settings = connector.company_settings()
        state = states.load(tenant)
        if state is None:
            start = history_start or default_history_start(today, settings.fiscal_year_start_month)
            # A connector whose company keeps its books on one basis says which (Sage: accrual or
            # cash, its own setting); asking it for the other basis would fail every sync.
            own_basis = getattr(connector, "basis", None)
            state = SyncState(tenant_id=tenant, provider=connector.provider, history_start=start.isoformat(),
                              basis=own_basis() if callable(own_basis) else "Accrual")
        end = month_end(today)
        history = date.fromisoformat(state.history_start)

        full_reason = ""
        if mode == "full":
            full_reason = "requested"
        elif state.cdc_since is None:
            full_reason = "first sync"
        elif state.last_full_at and now - datetime.fromisoformat(state.last_full_at) >= timedelta(days=full_refresh_days):
            full_reason = f"weekly full refresh ({full_refresh_days} days)"

        months: set[str] | None = set()
        if not full_reason:
            try:
                months = connector.changed_months(store, datetime.fromisoformat(state.cdc_since), now)
            except FullSyncRequired as exc:
                full_reason = str(exc)

        if full_reason:
            result.mode, result.reason = "full", full_reason
            pulled = connector.pull_all(store, history, end, state.basis)
            state.last_full_at = now.isoformat()
        else:
            result.mode = "incremental"
            if months is None:
                months = months_back(today, recent_months)
                result.reason = f"{connector.provider} cannot list changes; last {recent_months} months"
            else:
                # QuickBooks (and others) re-cost some postings without changing the transaction.
                months |= months_back(today, 2)
                result.reason = f"{len(months)} month(s) changed or recent"
            months = {m for m in months if month_end(date(int(m[:4]), int(m[5:7]), 1)) >= history}
            pulled = connector.pull_recent(store, sorted(months), history, end, today, state.basis)
        created = count_new_snapshots({k: v for k, v in pulled.items() if k not in ("settings", "notes")})
        result.notes = list(pulled.get("notes") or [])
        result.months = sorted(pulled.get("general_ledger", {}))
        # Changes made while this sync ran are picked up next time.
        state.cdc_since = now.isoformat()
        states.save(state)
        result.ok = True
    except Exception as exc:  # the scheduler must keep running
        log.warning("sync of %s failed: %s", tenant, exc)
        result.error = f"{type(exc).__name__}: {exc}"
        log.debug("%s", traceback.format_exc())
    result.new_snapshots = created
    result.finished_at = datetime.now(timezone.utc).isoformat()
    sync_log.append(result)
    return result


class SyncRunner:
    """Runs syncs in background threads, one at a time per company, and on a schedule."""

    def __init__(self, make_connector: Callable[[str], Connector], store: SnapshotStore, states: SyncStateStore,
                 sync_log: SyncLog, registry: ConnectionRegistry, interval_minutes: int = 60,
                 provider_intervals: dict[str, int] | None = None) -> None:
        self.make_connector = make_connector
        self.store = store
        self.states = states
        self.sync_log = sync_log
        self.registry = registry
        self.interval_minutes = interval_minutes
        # Some systems allow fewer calls a day (Xero: 1,000 per organisation on its free tier).
        self.provider_intervals = provider_intervals or {}
        self._running: set[str] = set()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def is_running(self, tenant_id: str) -> bool:
        with self._lock:
            return tenant_id in self._running

    def run_now(self, tenant_id: str, mode: str = "auto", wait: bool = False) -> bool:
        """Start a sync. False when one is already running for this company; ValueError for a group."""
        _not_group(tenant_id)
        with self._lock:
            if tenant_id in self._running:
                return False
            self._running.add(tenant_id)

        def job():
            try:
                run_sync(self.make_connector(tenant_id), self.store, self.states, self.sync_log, mode=mode)
            except Exception as exc:  # making the connector failed (e.g. login expired)
                stamp = datetime.now(timezone.utc).isoformat()
                provider = (self.registry.get(tenant_id) or {}).get("provider", "")
                self.sync_log.append(SyncResult(tenant_id=tenant_id, provider=provider, mode=mode, started_at=stamp,
                                                finished_at=stamp, error=f"{type(exc).__name__}: {exc}"))
            finally:
                with self._lock:
                    self._running.discard(tenant_id)

        if wait:
            job()
        else:
            threading.Thread(target=job, name=f"sync-{tenant_id}", daemon=True).start()
        return True

    def start_schedule(self) -> None:
        if self.interval_minutes <= 0 or self._thread is not None:
            return

        def loop():
            # The interval can change while this runs (PUT /api/v1/sync/schedule). Zero means off:
            # wait a minute and sync nothing, rather than wait(0) and start syncs back to back.
            while not self._stop.wait(max(self.interval_minutes, 1) * 60):
                if self.interval_minutes <= 0:
                    continue
                for tenant_id in self.due(datetime.now(timezone.utc)):
                    self.run_now(tenant_id)

        self._thread = threading.Thread(target=loop, name="sync-schedule", daemon=True)
        self._thread.start()

    def due(self, now: datetime) -> list[str]:
        """Connected companies whose provider's interval has passed since their last sync."""
        due = []
        for tenant_id, info in self.registry.all().items():
            if _is_group(tenant_id):  # the registry leaves groups out already; never sync one regardless
                continue
            minutes = self.provider_intervals.get(info.get("provider", ""), self.interval_minutes)
            last = self.sync_log.entries(tenant_id, limit=1)
            started = datetime.fromisoformat(last[0]["started_at"]) if last else None
            if started is None or now - started >= timedelta(minutes=minutes) - timedelta(seconds=30):
                due.append(tenant_id)
        return due

    def stop(self) -> None:
        self._stop.set()


def wait_until_idle(runner: SyncRunner, tenant_id: str, timeout: float = 30.0) -> None:
    """Test helper: block until the company's sync finishes."""
    deadline = time.monotonic() + timeout
    while runner.is_running(tenant_id) and time.monotonic() < deadline:
        time.sleep(0.02)
