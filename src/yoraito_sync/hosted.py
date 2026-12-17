"""Hosted token exchange for the providers that need a client secret.

The Yoraito auth service holds the app secrets. These adapters keep the existing
token stores and expiry handling in yoraito-core, and replace only the HTTP call
that trades a code or refresh token. No secret is written to the desktop.
"""

from __future__ import annotations

import json
from urllib.parse import urlencode

import httpx

from yoraito_core.connectors.netsuite import auth as netsuite_auth
from yoraito_core.connectors.sage import auth as sage_auth
from yoraito_core.connectors.xero import auth as xero_auth
from yoraito_core.connectors.zoho import auth as zoho_auth
from yoraito_core.secretstore import SecretStore

from . import graph, sheets


class HostedServiceError(Exception):
    """The auth service could not complete the request. The message is safe to show."""


class HostedService:
    def __init__(self, base_url: str, http: httpx.Client):
        self.base_url = base_url.rstrip("/")
        self.http = http
        self._config: dict | None = None

    def _post(self, path: str, payload: dict) -> dict:
        try:
            response = self.http.post(f"{self.base_url}{path}", json=payload, timeout=30.0)
        except httpx.HTTPError:
            raise HostedServiceError("The Yoraito sign-in service could not be reached.") from None
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status_code != 200 or not isinstance(body, dict):
            detail = body.get("detail") if isinstance(body, dict) else None
            raise HostedServiceError(str(detail or "The Yoraito sign-in service refused the request."))
        return body

    def config(self) -> dict:
        if self._config is None:
            try:
                response = self.http.get(f"{self.base_url}/config", timeout=10.0)
                body = response.json()
            except (httpx.HTTPError, ValueError):
                raise HostedServiceError("The Yoraito sign-in service is not reachable.") from None
            if response.status_code != 200 or not isinstance(body, dict):
                raise HostedServiceError("The Yoraito sign-in service is not configured.")
            self._config = body.get("providers") or {}
        return self._config

    def client_id(self, provider: str) -> str:
        client_id = (self.config().get(provider) or {}).get("client_id")
        if not client_id:
            raise HostedServiceError(f"The Yoraito sign-in service has no {provider} app.")
        return str(client_id)

    def token(self, provider: str, payload: dict) -> dict:
        return self._post(f"/token/{provider}", payload)

    def refresh(self, provider: str, payload: dict) -> dict:
        return self._post(f"/refresh/{provider}", payload)

    def revoke(self, provider: str, payload: dict) -> dict:
        return self._post(f"/revoke/{provider}", payload)


class HostedXeroAuth(xero_auth.XeroAuth):
    def __init__(self, client_id: str, service: HostedService, store: SecretStore, http: httpx.Client):
        super().__init__(client_id, store, http)
        self.service = service

    def _post_token(self, data: dict) -> dict:
        try:
            if data.get("grant_type") == "authorization_code":
                return self.service.token("xero", {"code": data["code"], "redirect_uri": data["redirect_uri"]})
            return self.service.refresh("xero", {"refresh_token": data["refresh_token"]})
        except HostedServiceError as exc:
            raise xero_auth.XeroAuthError(str(exc)) from None

    def revoke(self, auth_id: str) -> None:
        login = self.login(auth_id)
        if login is not None:
            try:
                self.service.revoke("xero", {"token": login.refresh_token})
            except HostedServiceError:
                pass
        self.store.delete(self._entry(auth_id))
        self._access.pop(auth_id, None)


class HostedZohoAuth(zoho_auth.ZohoAuth):
    def __init__(self, client_id: str, service: HostedService, store: SecretStore, http: httpx.Client):
        super().__init__(client_id, "", store, http)
        self.service = service

    def _post_token(self, server: str, data: dict) -> dict:
        try:
            if data.get("grant_type") == "authorization_code":
                return self.service.token("zoho", {"code": data["code"], "redirect_uri": data["redirect_uri"],
                                                   "server": server})
            return self.service.refresh("zoho", {"refresh_token": data["refresh_token"], "server": server})
        except HostedServiceError as exc:
            raise zoho_auth.ZohoAuthError(str(exc)) from None

    def revoke(self, auth_id: str) -> None:
        login = self.login(auth_id)
        if login is not None:
            try:
                self.service.revoke("zoho", {"token": login.refresh_token, "server": login.accounts_server})
            except HostedServiceError:
                pass
        self.store.delete(self._entry(auth_id))
        self._access.pop(auth_id, None)


class HostedSageExchanger:
    mode = "hosted"

    def __init__(self, client_id: str, service: HostedService):
        self.client_id = client_id
        self.service = service

    def token(self, form: dict) -> dict:
        try:
            if form.get("grant_type") == "authorization_code":
                payload = {"code": form["code"], "redirect_uri": form["redirect_uri"]}
                if form.get("code_verifier"):
                    payload["code_verifier"] = form["code_verifier"]
                return self.service.token("sage", payload)
            return self.service.refresh("sage", {"refresh_token": form["refresh_token"]})
        except HostedServiceError as exc:
            raise sage_auth.SageAuthError(str(exc)) from None

    def revoke(self, token: str) -> None:
        try:
            self.service.revoke("sage", {"token": token})
        except HostedServiceError:
            pass


class HostedNetSuiteAuth(netsuite_auth.NetSuiteAuth):
    def __init__(self, client_id: str, service: HostedService, store: SecretStore, http: httpx.Client,
                 client_secret: str | None = None):
        super().__init__(client_id, store, http, client_secret=client_secret)
        self.service = service

    def _payload(self, data: dict) -> dict:
        payload = dict(data)
        payload["client_id"] = self.client_id
        if self._client_secret:
            payload["client_secret"] = self._client_secret
        return payload

    def _post_token(self, account_id: str, data: dict) -> dict:
        payload = self._payload({**data, "account_id": account_id})
        try:
            if data.get("grant_type") == "authorization_code":
                return self.service.token("netsuite", payload)
            return self.service.refresh("netsuite", payload)
        except HostedServiceError as exc:
            raise netsuite_auth.NetSuiteAuthError(str(exc)) from None

    def revoke(self, account_id: str) -> None:
        account = netsuite_auth.normalize_account_id(account_id)
        login = self.login(account)
        if login is not None:
            try:
                self.service.revoke("netsuite", self._payload({"token": login.refresh_token, "account_id": account}))
            except HostedServiceError:
                pass
        self.store.delete(self._entry(account))
        self._access.pop(account, None)


def xero_authorize_url(client_id: str, redirect_uri: str, state: str, scopes: str) -> str:
    """A Xero authorize URL for a confidential app, without PKCE."""
    return xero_auth.AUTHORIZE_URL + "?" + urlencode({
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scopes,
        "state": state,
    })

class HostedGoogleAuth(sheets.GoogleAuth):
    """Google Sheets login whose code exchange and refresh stay in the auth service."""

    def __init__(self, client_id: str, service: HostedService, store: SecretStore, http: httpx.Client):
        super().__init__(client_id, "", store, http)
        self.service = service

    def store_token_payload(self, body: dict) -> None:
        if "refresh_token" not in body:
            raise sheets.GoogleError("Google returned no refresh token")
        granted = set(body.get("scope", sheets.SCOPE).split())
        if sheets.SCOPE not in granted:
            raise sheets.GoogleError("drive.file access was not granted")
        self.store.set(sheets.SECRET_ENTRY, json.dumps({"refresh_token": body["refresh_token"]}))
        self._access = (body["access_token"], self.clock() + float(body.get("expires_in", 3600)))

    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> None:
        try:
            body = self.service.token("google", {"code": code, "redirect_uri": redirect_uri})
        except HostedServiceError as exc:
            raise sheets.GoogleError(str(exc)) from None
        self.store_token_payload(body)

    def access_token(self) -> str:
        with self._lock:
            if self._access and self._access[1] - 120 > self.clock():
                return self._access[0]
            raw = self.store.get(sheets.SECRET_ENTRY)
            if raw is None:
                raise sheets.GoogleError("Google is not connected")
            try:
                body = self.service.refresh("google", {"refresh_token": json.loads(raw)["refresh_token"]})
            except HostedServiceError as exc:
                raise sheets.GoogleError(f"{exc}; connect Google again") from None
            self._access = (body["access_token"], self.clock() + float(body.get("expires_in", 3600)))
            return self._access[0]


class HostedMicrosoftAuth(graph.MicrosoftAuth):
    """Microsoft Graph login whose code exchange and refresh stay in the auth service."""

    def __init__(self, client_id: str, tenant: str, service: HostedService, store: SecretStore, http: httpx.Client):
        super().__init__(client_id, tenant, store, http)
        self.service = service

    def store_token_payload(self, body: dict) -> str:
        if not body.get("refresh_token"):
            raise graph.MicrosoftError("Microsoft returned no refresh token, so the connection would end within the hour")
        if not graph._granted(body.get("scope"), "Files.ReadWrite"):
            raise graph.MicrosoftError("Files.ReadWrite was not granted, so yoraito-sync could not write the workbook")
        account = self._who(body["access_token"])
        with self._lock:
            self.store.set(graph.SECRET_ENTRY, json.dumps({"refresh_token": body["refresh_token"], "tenant": self.tenant,
                                                           "account": account}))
            self._access = (body["access_token"], self.clock() + float(body.get("expires_in", 3600)))
        return account

    def _token(self, tenant: str, form: dict) -> dict:
        try:
            if form.get("grant_type") == "authorization_code":
                return self.service.token("microsoft", {"code": form["code"], "redirect_uri": form["redirect_uri"]})
            return self.service.refresh("microsoft", {"refresh_token": form["refresh_token"]})
        except HostedServiceError as exc:
            raise graph.MicrosoftError(str(exc)) from None

    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> str:
        try:
            body = self.service.token("microsoft", {"code": code, "redirect_uri": redirect_uri})
        except HostedServiceError as exc:
            raise graph.MicrosoftError(str(exc)) from None
        return self.store_token_payload(body)
