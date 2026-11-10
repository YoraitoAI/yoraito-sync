"""Daemon settings, from ``~/.yoraito/sync/settings.json`` with environment overrides.

Nothing here is secret. Client secrets and tokens live in the keychain.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields

from yoraito_core.paths import app_dir

from . import APP


@dataclass
class Settings:
    port: int = 8765
    # QuickBooks, hosted mode: Yoraito's Intuit app (the client id is public).
    qbo_hosted_exchange_url: str = ""
    qbo_hosted_client_id: str = ""
    # QuickBooks, bring-your-own mode: the redirect URI registered in the
    # user's Intuit app. A relay page for production, or
    # http://localhost:<port>/oauth/qbo/callback for sandbox.
    qbo_byo_redirect_uri: str = ""
    # Google desktop OAuth client. For desktop clients Google treats the
    # secret as not confidential; it is still sent on the token request.
    google_client_id: str = ""
    google_client_secret: str = ""
    # Sync: every N minutes for every connected company (0 turns the schedule off),
    # and a full sync right after a company is connected.
    sync_interval_minutes: int = 60
    sync_on_connect: bool = True
    # Xero: the app's client id (PKCE, no secret), and a longer schedule because
    # Xero allows 1,000 calls a day per organisation on its free app tier.
    xero_client_id: str = ""
    xero_sync_interval_minutes: int = 240
    # Zoho Books: the app's client id and secret live in the keychain
    # (`yoraito-sync zoho set-app`). Zoho's Free plan allows 1,000 calls a day per
    # organisation and a sync costs about one call per account plus 15, so Zoho
    # companies sync every 6 hours by default.
    zoho_sync_interval_minutes: int = 360

    @classmethod
    def load(cls) -> Settings:
        path = app_dir(APP) / "settings.json"
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        known = {f.name: f for f in fields(cls)}
        settings = cls(**{k: v for k, v in data.items() if k in known})
        for name, field in known.items():
            env = os.environ.get(f"YORAITO_SYNC_{name.upper()}")
            if env is not None:
                if field.type in (int, "int"):
                    value = int(env)
                elif field.type in (bool, "bool"):
                    value = env.strip().lower() in ("1", "true", "yes", "on")
                else:
                    value = env
                setattr(settings, name, value)
        return settings

    def save(self) -> None:
        path = app_dir(APP) / "settings.json"
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"
