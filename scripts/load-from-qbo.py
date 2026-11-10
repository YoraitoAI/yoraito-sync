#!/usr/bin/env python3
"""Load demo data from a real QuickBooks sandbox company.

Usage:
    python scripts/load-from-qbo.py --realm 123456789 --as-of 2026-10-31

This pulls real data from a QBO sandbox company and stores it as a demo tenant.
Useful for testing and demo purposes.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, "src")

from yoraito_core.connectors.quickbooks.client import QboClient
from yoraito_core.connectors.quickbooks.pull import pull_trial_balance, tenant_id_for
from yoraito_core.secretstore import SecretStore
from yoraito_core.storage import SnapshotStore
from yoraito_sync.settings import Settings

def main():
    parser = argparse.ArgumentParser(description="Load demo data from QBO sandbox")
    parser.add_argument("--realm", required=True, help="QBO realm ID")
    parser.add_argument("--as-of", required=True, help="As-of date (YYYY-MM-DD)")
    parser.add_argument("--environment", default="sandbox", choices=["sandbox", "production"])
    args = parser.parse_args()

    # Load settings
    settings = Settings.load()
    if not settings.qbo_hosted_client_id:
        print("Error: QBO hosted client ID not configured. Set YORAITO_SYNC_QBO_HOSTED_CLIENT_ID")
        sys.exit(1)

    # Create client
    from datetime import date
    as_of = date.fromisoformat(args.as_of)

    # Note: This requires a valid access token. In practice, you'd run
    # 'yoraito-sync qbo connect' first to get tokens, then run this script.
    print(f"Loading demo data from QBO realm {args.realm} as of {as_of}")
    print("Note: Requires valid QBO tokens in keychain. Run 'yoraito-sync qbo connect' first.")
    print("This script is a template — implement the token retrieval and pull logic.")

if __name__ == "__main__":
    main()
