"""Daemon settings, from ``~/.yoraito/sync/settings.json`` with environment overrides.

Nothing here is secret. Client secrets and tokens live in the keychain.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields

from yoraito_core.paths import app_dir

from . import APP


DEFAULT_AUTH_SERVICE_URL = "https://auth.yoraito.ai"
# Public Intuit client id for Yoraito's QuickBooks app. The secret is only in the auth service.
DEFAULT_QBO_CLIENT_ID = "ABIB5oaEIoQHP0aIPU45jZa7fWz9UclJvDaCP732aun10ThRlc"


def apply_packaged_defaults() -> None:
    """A built installer uses Yoraito's auth service without asking the user for app keys.

    Source installs and tests keep the old behaviour: they can set the environment
    or settings.json themselves. The PyInstaller app is frozen, so this runs only there.
    """
    if not getattr(sys, "frozen", False):
        return
    os.environ.setdefault("YORAITO_SYNC_AUTH_SERVICE_URL", DEFAULT_AUTH_SERVICE_URL)
    os.environ.setdefault("YORAITO_SYNC_QBO_HOSTED_EXCHANGE_URL", DEFAULT_AUTH_SERVICE_URL)
    os.environ.setdefault("YORAITO_SYNC_QBO_HOSTED_CLIENT_ID", DEFAULT_QBO_CLIENT_ID)


class SettingsError(Exception):
    """settings.json (or a ``YORAITO_SYNC_*`` variable) cannot be read. The message says where and what to do."""


@dataclass
class Settings:
    port: int = 8765
    # QuickBooks, hosted mode: Yoraito's Intuit app (the client id is public).
    qbo_hosted_exchange_url: str = ""
    qbo_hosted_client_id: str = ""
    # Yoraito auth service for Xero/Zoho/Sage/NetSuite token exchange (and the QBO hosted login).
    auth_service_url: str = ""
    # QuickBooks, bring-your-own mode: the redirect URI registered in the
    # user's Intuit app. A relay page for production, or
    # http://localhost:<port>/oauth/qbo/callback for sandbox.
    qbo_byo_redirect_uri: str = ""
    # How "Connect QuickBooks" (the window, and `qbo connect` without flags) logs in:
    # "hosted", "byo", or "" for whichever of the two is configured, hosted first.
    qbo_mode: str = ""
    # "production" or "sandbox" (an Intuit developer sandbox company).
    qbo_environment: str = "production"
    # Google desktop OAuth client. For desktop clients Google treats the
    # secret as not confidential; it is still sent on the token request.
    google_client_id: str = ""
    google_client_secret: str = ""
    # Google Picker, to choose an existing sheet: an API key restricted to the Picker API and
    # the Cloud project number (the "app id"), both from the project that holds google_client_id.
    # The key is a browser key: Google's Picker runs in the browser and needs it there.
    google_api_key: str = ""
    google_app_id: str = ""
    # Microsoft (Excel for the web, through Microsoft Graph): the app registration's client id
    # (a public client: PKCE, no secret) and who may sign in: "common", "organizations",
    # "consumers" or one tenant's id or domain.
    ms_client_id: str = ""
    ms_tenant: str = "common"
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
    # TallyPrime has no login. The daemon only sends Tally requests to this computer and the
    # private network (see tally_host.py); hosts listed here are allowed as well, for example a
    # TallyPrime reached over a VPN on a public address.
    tally_allowed_hosts: list[str] = field(default_factory=list)
    # Tally has no API limit, but it answers one request at a time and someone is usually working
    # in it. It cannot list changes either, so every sync reads every master and the Day Book of
    # the last three months again. Every 2 hours keeps those pauses rare.
    tally_sync_interval_minutes: int = 120
    # NetSuite: the integration record's client id (and its secret, unless it is a public client)
    # live in the keychain (`yoraito-sync netsuite set-app`). NetSuite refuses http:// redirect
    # URIs, so this is the https address of the relay page (relay/netsuite.html) that is
    # registered on the integration record and forwards the login to this daemon. Yoraito hosts
    # it (YoraitoAI/netsuite-relay on GitHub Pages); a firm can host its own copy and set this.
    netsuite_redirect_uri: str = "https://yoraitoai.github.io/netsuite-relay/"
    # NetSuite sets no daily limit for REST web services, but every query holds one of the
    # account's concurrency slots (5 on the Standard tier), which the customer's other
    # integrations share. The client keeps at most two in flight; every 2 hours keeps
    # yoraito-sync's share of the pool small.
    netsuite_sync_interval_minutes: int = 120
    # Sage Accounting: the app's client id and secret live in the keychain (`yoraito-sync sage
    # set-app`). Sage allows 1,296,000 calls a day and 150 at once per app and user; a sync costs
    # tens of calls, so hourly stays far inside that.
    sage_sync_interval_minutes: int = 60

    @classmethod
    def load(cls) -> Settings:
        """The settings file with environment overrides; :class:`SettingsError` when the file is not valid JSON."""
        path = app_dir(APP) / "settings.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
        except json.JSONDecodeError as exc:
            raise SettingsError(f"settings.json is not valid JSON at line {exc.lineno} ({exc.msg}); fix or delete "
                                f"it. It is {path}") from None
        except UnicodeDecodeError:
            raise SettingsError(f"settings.json is not UTF-8 text; fix or delete it. It is {path}") from None
        if not isinstance(data, dict):
            raise SettingsError(f"settings.json must hold one JSON object ({{...}}); fix or delete it. It is {path}")
        known = {f.name: f for f in fields(cls)}
        settings = cls(**{k: v for k, v in data.items() if k in known})
        for name, spec in known.items():
            env = os.environ.get(f"YORAITO_SYNC_{name.upper()}")
            if env is not None:
                if spec.type in (int, "int"):
                    try:
                        value = int(env)
                    except ValueError:
                        raise SettingsError(f"YORAITO_SYNC_{name.upper()} must be a whole number, not {env!r}") from None
                elif spec.type in (bool, "bool"):
                    value = env.strip().lower() in ("1", "true", "yes", "on")
                elif spec.type == "list[str]":  # comma-separated
                    value = [item.strip() for item in env.split(",") if item.strip()]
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

    def qbo_login(self, mode: str | None = None, environment: str | None = None) -> dict:
        """The body for ``POST /api/v1/qbo/connect``; arguments override the settings."""
        if not mode:
            hosted = bool(self.qbo_hosted_exchange_url and self.qbo_hosted_client_id)
            mode = self.qbo_mode or ("byo" if self.qbo_byo_redirect_uri and not hosted else "hosted")
        return {"mode": mode, "environment": environment or self.qbo_environment}
