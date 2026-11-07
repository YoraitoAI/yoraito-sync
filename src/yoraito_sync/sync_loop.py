"""The sync loop: keep each connected QuickBooks company's local copy current.

A **full** sync pulls everything from ``history_start`` to the end of the
current month (``yoraito_core...pull_all``). An **incremental** sync asks
QuickBooks' change data capture (CDC) what changed since the last sync and
pulls the general ledger again only for the months those changes touch:

* the month of each changed transaction's date;
* every month the stored ledger already holds that transaction in, so a
  transaction whose date moved, or that was deleted, leaves its old month too;
* always the current and previous month, because QuickBooks re-costs some
  postings (inventory cost of goods sold) without changing the transaction
  that carries them.

Master data, budgets, the standard reports and the trial balance are pulled
on every sync; they are a handful of requests.

A full sync happens on the first run, on request, when the last sync is older
than CDC's 30 days, when CDC cut a list off at 1,000 objects (it cannot be
paged), and once every ``full_refresh_days`` as a backstop.

State (non-secret) lives in ``~/.yoraito/sync/state/<realm>.json`` and every
run appends to ``~/.yoraito/sync/sync_log.jsonl``.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import traceback
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from yoraito_core.connectors.quickbooks.client import CdcWindowExpired, QboClient
from yoraito_core.connectors.quickbooks.pull import (
    company_settings,
    fiscal_year_start,
    pull_all,
    pull_budgets,
    pull_general_ledger,
    pull_master_data,
    pull_reports,
    pull_trial_balance,
    tenant_id_for,
)
from yoraito_core.storage import SnapshotStore

log = logging.getLogger(__name__)

# Transactions that post to the general ledger and that CDC covers.
TRANSACTION_ENTITIES = [
    "JournalEntry", "Invoice", "SalesReceipt", "CreditMemo", "RefundReceipt", "Payment",
    "Bill", "BillPayment", "VendorCredit", "Purchase", "Deposit", "Transfer",
]


@dataclass
class SyncState:
    realm_id: str
    history_start: str
    basis: str = "Accrual"
    cdc_since: str | None = None  # when the last successful sync started (UTC, ISO)
    last_full_at: str | None = None


@dataclass
class SyncResult:
    realm_id: str
    mode: str  # "full" or "incremental"
    started_at: str
    finished_at: str = ""
    ok: bool = False
    reason: str = ""
    months: list[str] = field(default_factory=list)
    new_snapshots: int = 0
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class SyncStateStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def _path(self, realm_id: str) -> Path:
        if not realm_id.isdigit():
            raise ValueError("realm id must be numeric")
        return self.root / "state" / f"{realm_id}.json"

    def load(self, realm_id: str) -> SyncState | None:
        path = self._path(realm_id)
        return SyncState(**json.loads(path.read_text(encoding="utf-8"))) if path.exists() else None

    def save(self, state: SyncState) -> None:
        path = self._path(state.realm_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(state), indent=2), encoding="utf-8")
        tmp.replace(path)


class SyncLog:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def append(self, result: SyncResult) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(result.to_dict(), sort_keys=True) + "\n")

    def entries(self, realm_id: str | None = None, limit: int = 50) -> list[dict]:
        if not self.path.exists():
            return []
        rows = [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if realm_id:
            rows = [r for r in rows if r["realm_id"] == realm_id]
        return rows[-limit:][::-1]


class ConnectionRegistry:
    """Which QuickBooks companies are connected (non-secret; tokens stay in the keychain)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def all(self) -> dict[str, dict]:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    def add(self, realm_id: str, environment: str, company_name: str = "") -> None:
        with self._lock:
            data = self.all()
            data[realm_id] = {"environment": environment, "company_name": company_name}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def remove(self, realm_id: str) -> None:
        with self._lock:
            data = self.all()
            data.pop(realm_id, None)
            self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def default_history_start(today: date, fiscal_start_month: int) -> date:
    """Start of the previous fiscal year: enough for this-year-versus-last templates."""
    this_year = fiscal_year_start(today, fiscal_start_month)
    return date(this_year.year - 1, this_year.month, 1)


def month_end(day: date) -> date:
    return date(day.year + day.month // 12, day.month % 12 + 1, 1) - timedelta(days=1)


def _month_key(day: date) -> str:
    return f"{day:%Y-%m}"


def _month_range(key: str) -> tuple[date, date]:
    start = date(int(key[:4]), int(key[5:7]), 1)
    return start, month_end(start)


class NeedsFullSync(Exception):
    pass


def affected_months(client: QboClient, store: SnapshotStore, since: datetime, now: datetime) -> set[str]:
    """Months (``YYYY-MM``) whose general ledger changed since ``since``."""
    result = client.cdc(TRANSACTION_ENTITIES, since, now=now)
    if result.truncated:
        raise NeedsFullSync(f"CDC cut off {sorted(result.truncated)} at 1,000 objects")
    months: set[str] = set()
    ids: set[str] = set()
    for objects in result.changed.values():
        for obj in objects:
            ids.add(str(obj.get("Id")))
            if obj.get("TxnDate"):
                months.add(obj["TxnDate"][:7])
    for gone in result.deleted.values():
        ids.update(str(i) for i in gone)
    if ids:
        months |= stored_months(store, tenant_id_for(client.realm_id), ids)
    return months


def stored_months(store: SnapshotStore, tenant_id: str, transaction_ids: Iterable[str]) -> set[str]:
    """Months the stored ledger holds these transactions in."""
    ids = sorted(set(transaction_ids))
    if not ids or not store.current(tenant_id, "general_ledger"):
        return set()
    placeholders = ",".join("?" for _ in ids)
    table = store.sql(
        tenant_id,
        f"SELECT DISTINCT strftime(transaction_date, '%Y-%m') AS m FROM general_ledger "
        f"WHERE transaction_id IN ({placeholders})",
        ids,
    )
    return set(table.column("m").to_pylist())


def run_sync(client: QboClient, store: SnapshotStore, states: SyncStateStore, sync_log: SyncLog, *,
             mode: str = "auto", today: date | None = None, now: datetime | None = None,
             full_refresh_days: int = 7, history_start: date | None = None) -> SyncResult:
    """One sync of one company. Never raises: the outcome is in the result and the log."""
    now = now or datetime.now(timezone.utc)
    today = today or now.date()
    realm = client.realm_id
    result = SyncResult(realm_id=realm, mode="full", started_at=now.isoformat())
    created = 0

    def count(pairs) -> int:
        if isinstance(pairs, tuple):
            return int(pairs[1])
        if isinstance(pairs, dict):
            return sum(count(v) for v in pairs.values())
        return 0

    try:
        settings = company_settings(client)
        state = states.load(realm)
        if state is None:
            start = history_start or default_history_start(today, settings.fiscal_year_start_month)
            state = SyncState(realm_id=realm, history_start=start.isoformat())
        end = month_end(today)

        full_reason = ""
        if mode == "full":
            full_reason = "requested"
        elif state.cdc_since is None:
            full_reason = "first sync"
        elif state.last_full_at and now - datetime.fromisoformat(state.last_full_at) >= timedelta(days=full_refresh_days):
            full_reason = f"weekly full refresh ({full_refresh_days} days)"

        months: set[str] = set()
        if not full_reason:
            try:
                months = affected_months(client, store, datetime.fromisoformat(state.cdc_since), now)
            except CdcWindowExpired:
                full_reason = "last sync is older than CDC's 30 days"
            except NeedsFullSync as exc:
                full_reason = str(exc)

        history = date.fromisoformat(state.history_start)
        if full_reason:
            result.mode, result.reason = "full", full_reason
            pulled = pull_all(client, store, history, end, state.basis)
            created = count({k: v for k, v in pulled.items() if k != "settings"})
            result.months = sorted(pulled["general_ledger"])
            state.last_full_at = now.isoformat()
        else:
            result.mode = "incremental"
            months |= {_month_key(today), _month_key(today.replace(day=1) - timedelta(days=1))}
            months = {m for m in months if _month_range(m)[1] >= history}
            result.reason = f"{len(months)} month(s) changed or recent"
            master = pull_master_data(client, store)
            created += count(master)
            _, accounts_table = store.read(tenant_id_for(realm), "master_data", partition="Account")
            accounts = {r["entity_id"]: json.loads(r["record_json"]) for r in accounts_table.to_pylist()}
            for key in sorted(months):
                start, stop = _month_range(key)
                pulled = pull_general_ledger(client, store, start, stop, state.basis, settings, accounts)
                created += count(pulled)
                result.months.extend(pulled)
            created += count(pull_budgets(client, store))
            created += count(pull_reports(client, store, history, end, state.basis))
            created += count(pull_trial_balance(client, store, today, state.basis,
                                                settings.fiscal_year_start_month, accounts))
        # Changes made while this sync ran are picked up next time.
        state.cdc_since = now.isoformat()
        states.save(state)
        result.ok = True
    except Exception as exc:  # the scheduler must keep running
        log.warning("sync of %s failed: %s", realm, exc)
        result.error = f"{type(exc).__name__}: {exc}"
        log.debug("%s", traceback.format_exc())
    result.new_snapshots = created
    result.finished_at = datetime.now(timezone.utc).isoformat()
    sync_log.append(result)
    return result


class SyncRunner:
    """Runs syncs in background threads, one at a time per company, and on a schedule."""

    def __init__(self, make_client: Callable[[str], QboClient], store: SnapshotStore, states: SyncStateStore,
                 sync_log: SyncLog, registry: ConnectionRegistry, interval_minutes: int = 60) -> None:
        self.make_client = make_client
        self.store = store
        self.states = states
        self.sync_log = sync_log
        self.registry = registry
        self.interval_minutes = interval_minutes
        self._running: set[str] = set()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def is_running(self, realm_id: str) -> bool:
        with self._lock:
            return realm_id in self._running

    def run_now(self, realm_id: str, mode: str = "auto", wait: bool = False) -> bool:
        """Start a sync. False when one is already running for this company."""
        with self._lock:
            if realm_id in self._running:
                return False
            self._running.add(realm_id)

        def job():
            try:
                run_sync(self.make_client(realm_id), self.store, self.states, self.sync_log, mode=mode)
            except Exception as exc:  # make_client failed (e.g. login expired)
                self.sync_log.append(SyncResult(realm_id=realm_id, mode=mode, started_at=datetime.now(timezone.utc)
                                                .isoformat(), finished_at=datetime.now(timezone.utc).isoformat(),
                                                error=f"{type(exc).__name__}: {exc}"))
            finally:
                with self._lock:
                    self._running.discard(realm_id)

        if wait:
            job()
        else:
            threading.Thread(target=job, name=f"sync-{realm_id}", daemon=True).start()
        return True

    def start_schedule(self) -> None:
        if self.interval_minutes <= 0 or self._thread is not None:
            return

        def loop():
            while not self._stop.wait(self.interval_minutes * 60):
                for realm_id in self.registry.all():
                    self.run_now(realm_id)

        self._thread = threading.Thread(target=loop, name="sync-schedule", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()


def wait_until_idle(runner: SyncRunner, realm_id: str, timeout: float = 30.0) -> None:
    """Test helper: block until the company's sync finishes."""
    deadline = time.monotonic() + timeout
    while runner.is_running(realm_id) and time.monotonic() < deadline:
        time.sleep(0.02)
