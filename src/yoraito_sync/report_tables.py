"""Stored reports reshaped for spreadsheets.

``report_cells`` holds a report in long form (one row per report row and
column). Spreadsheet templates want it back in the report's own layout: one
row per line in QuickBooks' order, one column per period or aging bucket.
Doing that here keeps the Power Query in the workbook generic and small.

Columns of the shaped table, in order:

``Line``
    The row label, indented two spaces per section level, as QuickBooks lays
    it out. Total rows sit at their section's level.
one column per report column
    Titled as QuickBooks titles them (``Oct 2026``, ``Total``, ``1 - 30``).
    Money columns are numbers; blank stays blank.
``Key``
    The source system's id on the row (account, customer or vendor), empty
    for totals. Stable across refreshes, so sheets can look values up by it
    (``XLOOKUP``/``SUMIFS``) instead of by cell position.
``Section``, ``Kind``
    The section path and ``data``/``summary``; templates use ``Kind`` to bold
    totals and hide both.
"""

from __future__ import annotations

from collections import OrderedDict
from decimal import Decimal

from yoraito_core.storage import SnapshotInfo, SnapshotStore

HELPER_COLUMNS = ("Key", "Section", "Kind")


def report_partitions(store: SnapshotStore, tenant_id: str) -> list[SnapshotInfo]:
    return store.current(tenant_id, "report_cells")


def latest_report(store: SnapshotStore, tenant_id: str, report_name: str) -> SnapshotInfo | None:
    """The most recently pulled run of a report, whatever its parameters."""
    runs = [i for i in report_partitions(store, tenant_id) if i.params.get("report") == report_name]
    return max(runs, key=lambda i: i.created_at) if runs else None


def _unique(title: str, taken: set[str]) -> str:
    name, n = title, 2
    while name in taken or name in ("Line", *HELPER_COLUMNS):
        name = f"{title} ({n})"
        n += 1
    taken.add(name)
    return name


def report_table(store: SnapshotStore, tenant_id: str, report_name: str) -> dict | None:
    info = latest_report(store, tenant_id, report_name)
    if info is None:
        return None
    _, table = store.read(tenant_id, "report_cells", info.snapshot_id)
    cells = table.to_pylist()

    # Columns in report order, typed money when any cell in them has an amount.
    columns: OrderedDict[int, dict] = OrderedDict()
    for c in sorted(cells, key=lambda c: c["column_index"]):
        col = columns.setdefault(c["column_index"], {"title": c["column_title"] or c["column_key"] or "",
                                                     "money": False, "start": c["column_start"],
                                                     "end": c["column_end"]})
        col["money"] = col["money"] or c["value_amount"] is not None
    taken: set[str] = set()
    for col in columns.values():
        col["name"] = _unique(col["title"] or f"Column {len(taken) + 1}", taken)

    rows: OrderedDict[int, dict] = OrderedDict()
    for c in sorted(cells, key=lambda c: (c["row_index"], c["column_index"])):
        row = rows.get(c["row_index"])
        if row is None:
            depth = len((c["row_path"] or "").split(" > ")) if c["row_path"] else 0
            if c["row_kind"] == "summary":
                depth = max(depth - 1, 0)
            row = {"Line": "  " * depth + (c["row_label"] or ""), "Key": c["row_ref"] or "",
                   "Section": c["row_path"] or "", "Kind": c["row_kind"]}
            rows[c["row_index"]] = row
        col = columns[c["column_index"]]
        if col["money"]:
            amount = c["value_amount"]
            row[col["name"]] = float(amount) if isinstance(amount, Decimal) else amount
        else:
            row[col["name"]] = c["value_text"] or ""

    first = cells[0] if cells else {}
    shaped = _with_section_headings(list(rows.values()), [c["name"] for c in columns.values()])
    return {
        "tenant_id": tenant_id,
        "report_name": report_name,
        "report_key": info.partition,
        "snapshot_id": info.snapshot_id,
        "created_at": info.created_at,
        "start_date": first.get("start_date").isoformat() if first.get("start_date") else None,
        "end_date": first.get("end_date").isoformat() if first.get("end_date") else None,
        "basis": first.get("basis"),
        "currency": first.get("currency"),
        "columns": [{"name": "Line", "type": "text"}]
        + [{"name": c["name"], "type": "money" if c["money"] else "text",
            "start": c["start"].isoformat() if c["start"] else None,
            "end": c["end"].isoformat() if c["end"] else None} for c in columns.values()]
        + [{"name": h, "type": "text"} for h in HELPER_COLUMNS],
        "rows": shaped,
    }


def _with_section_headings(rows: list[dict], value_columns: list[str]) -> list[dict]:
    """Put back the section heading lines QuickBooks prints ("Income",
    "Current Assets"); stored cells only keep the section path on each row.
    A heading opens when a row enters a section; a total row closes it."""
    out: list[dict] = []
    open_path: list[str] = []
    for row in rows:
        path = row["Section"].split(" > ") if row["Section"] else []
        common = 0
        while common < min(len(open_path), len(path)) and open_path[common] == path[common]:
            common += 1
        for depth in range(common, len(path)):
            heading = {"Line": "  " * depth + path[depth], "Key": "", "Section": " > ".join(path[:depth + 1]),
                       "Kind": "header"}
            heading.update({name: None for name in value_columns})
            out.append(heading)
        out.append(row)
        open_path = path[:-1] if row["Kind"] == "summary" else path
    return out
