"""Entry point for the Yoraito Claude Desktop extension.

One process serves the Model Diff and Sync packs through yoraito-mcp's shared
server. Model Diff runs inside this process. Sync tools talk to the running
Yoraito Sync app on 127.0.0.1; without it they return the app's start hint.
"""

from __future__ import annotations

import logging
import sys

from yoraito_core.mcp import ToolAudit
from yoraito_core.paths import app_dir
from yoraito_mcp.registry import PackSpec, load
from yoraito_mcp.server import build_server
from yoraito_model_diff import __version__ as model_diff_version
from yoraito_model_diff.mcp_server import register as register_model_diff
from yoraito_sync import APP
from yoraito_sync import __version__ as sync_version
from yoraito_sync.mcp_server import register as register_sync

PACKS = [
    PackSpec.from_function(
        "modeldiff", register_model_diff, name="yoraito-model-diff", version=model_diff_version,
        summary="Diff two Excel/CSV financial models and show what changed.",
    ),
    PackSpec.from_function(
        "sync", register_sync, name="yoraito-sync", version=sync_version,
        summary="Read a local, dated copy of a company's books, trace figures to the ledger and export workbooks.",
    ),
]

# The suite grows by adding an installed pack here. A public Sync-only build skips the packs it does not have.
for prefix, module, version_module, summary in (
    ("reporting", "yoraito_reporting.mcp_server", "yoraito_reporting",
     "KPIs, variance, statements, board packs and MIS workbooks from a local reporting lake."),
    ("tax", "yoraito_tax.mcp_server", "yoraito_tax",
     "US individual tax preparation: documents, Form 1040, schedules and an evidence trail."),
    ("recon", "yoraito_recon.mcp_server", "yoraito_recon",
     "Match GL, bank, subledger and processor files; review exceptions and export an Excel reconciliation."),
    ("captable", "yoraito_captable.mcp_server", "yoraito_captable",
     "Cap table, grants, vesting, SAFEs, rounds, 409A and compliance checks."),
    ("expenses", "yoraito_expenses.mcp_server", "yoraito_expenses",
     "Capture receipts, read expenses and budgets, and record proposals for a person to approve."),
):
    try:
        package = __import__(version_module, fromlist=["__version__"])
        register = __import__(module, fromlist=["register"]).register
    except ImportError as exc:
        print(f"yoraito suite: pack {prefix} not installed ({exc})", file=sys.stderr)
        continue
    except Exception as exc:  # a broken optional pack must not stop the other tools
        print(f"yoraito suite: pack {prefix} could not load ({type(exc).__name__}: {exc})", file=sys.stderr)
        continue
    PACKS.append(PackSpec.from_function(prefix, register, name=f"yoraito-{prefix}",
                                        version=getattr(package, "__version__", ""), summary=summary))


def main() -> None:
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    # Use Sync's own audit log, so ``yoraito-sync mcp log`` shows extension calls too.
    loaded = load(PACKS, ToolAudit(app_dir(APP) / "mcp_tool_calls.jsonl"))
    build_server(loaded).run("stdio")


if __name__ == "__main__":
    main()
