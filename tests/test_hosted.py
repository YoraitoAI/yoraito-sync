"""The desktop wrappers call the Yoraito auth service, not the provider directly."""

from __future__ import annotations

import json
from base64 import urlsafe_b64encode

import httpx

from yoraito_core.secretstore import MemorySecretStore
from yoraito_sync import hosted


def _jwt(claims: dict) -> str:
    part = urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"x.{part}.y"


def service(handler) -> hosted.HostedService:
    return hosted.HostedService("https://auth.example", httpx.Client(transport=httpx.MockTransport(handler)))


def test_xero_uses_the_auth_service_and_ignores_the_verifier():
    seen = []

    def handler(request: httpx.Request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"access_token": _jwt({"xero_userid": "u1"}), "refresh_token": "r1",
                                         "expires_in": 1800})

    auth = hosted.HostedXeroAuth("xid", service(handler), MemorySecretStore(), httpx.Client())
    login = auth.exchange_code("code", "verifier", "http://localhost/cb")
    assert login.auth_id == "u1"
    assert seen == [("/token/xero", {"code": "code", "redirect_uri": "http://localhost/cb"})]


def test_zoho_uses_the_auth_service():
    seen = []

    def handler(request: httpx.Request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"access_token": "a", "refresh_token": "r",
                                         "api_domain": "https://www.zohoapis.in"})

    auth = hosted.HostedZohoAuth("zid", service(handler), MemorySecretStore(), httpx.Client())
    login = auth.exchange_code("code", "http://localhost/cb", "https://accounts.zoho.in")
    assert login.api_domain == "https://www.zohoapis.in"
    assert seen == [("/token/zoho", {"code": "code", "redirect_uri": "http://localhost/cb",
                                     "server": "https://accounts.zoho.in"})]


def test_sage_uses_the_auth_service():
    seen = []

    def handler(request: httpx.Request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"access_token": "a", "refresh_token": "r", "expires_in": 300})

    ex = hosted.HostedSageExchanger("sid", service(handler))
    body = ex.token({"grant_type": "authorization_code", "code": "c", "redirect_uri": "http://localhost/cb"})
    assert body["access_token"] == "a"
    assert seen == [("/token/sage", {"code": "c", "redirect_uri": "http://localhost/cb"})]


def test_netsuite_public_client_sends_its_own_id():
    seen = []

    def handler(request: httpx.Request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"access_token": _jwt({"sub": "3;7"}),
                                         "refresh_token": _jwt({"exp": 9999999999})})

    auth = hosted.HostedNetSuiteAuth("ns-client", service(handler), MemorySecretStore(), httpx.Client())
    login = auth.exchange_code("123456", "code", "verifier", "https://relay.example/netsuite.html")
    assert login.account_id == "123456"
    assert seen[0][0] == "/token/netsuite"
    assert seen[0][1]["account_id"] == "123456"
    assert seen[0][1]["client_id"] == "ns-client"
    assert seen[0][1]["code_verifier"] == "verifier"


def test_hosted_xero_authorize_url_has_no_pkce():
    from urllib.parse import parse_qs, urlparse

    url = hosted.xero_authorize_url("xid", "http://localhost/cb", "state", "offline_access")
    query = parse_qs(urlparse(url).query)
    assert query["client_id"] == ["xid"]
    assert "code_challenge" not in query


def test_google_uses_the_auth_service_for_exchange_and_refresh():
    seen = []

    def handler(request: httpx.Request):
        seen.append((request.url.path, json.loads(request.content)))
        if request.url.path == "/token/google":
            return httpx.Response(200, json={"access_token": "a1", "refresh_token": "r1", "expires_in": 3600,
                                             "scope": "https://www.googleapis.com/auth/drive.file"})
        return httpx.Response(200, json={"access_token": "a2", "expires_in": 3600})

    store = MemorySecretStore()
    auth = hosted.HostedGoogleAuth("gid", service(handler), store, httpx.Client())
    auth.exchange_code("code", "verifier", "https://auth.example/oauth/callback/google")
    assert json.loads(store.get("google:connection"))["refresh_token"] == "r1"
    auth._access = None
    assert auth.access_token() == "a2"
    assert seen[0] == ("/token/google", {"code": "code", "redirect_uri": "https://auth.example/oauth/callback/google"})
    assert seen[1] == ("/refresh/google", {"refresh_token": "r1"})


def test_microsoft_uses_the_auth_service_for_exchange_and_refresh():
    seen = []

    def handler(request: httpx.Request):
        seen.append((request.url.path, json.loads(request.content) if request.content else None))
        if request.url.path == "/token/microsoft":
            return httpx.Response(200, json={"access_token": "a1", "refresh_token": "r1", "expires_in": 3600,
                                             "scope": "Files.ReadWrite User.Read offline_access"})
        if request.url.path.startswith("/v1.0/me"):
            return httpx.Response(200, json={"displayName": "Ada", "userPrincipalName": "ada@example.com"})
        return httpx.Response(200, json={"access_token": "a2", "refresh_token": "r2", "expires_in": 3600})

    store = MemorySecretStore()
    auth = hosted.HostedMicrosoftAuth("mid", "common", service(handler), store, httpx.Client(transport=httpx.MockTransport(handler)))
    account = auth.exchange_code("code", "verifier", "https://auth.example/oauth/callback/microsoft")
    assert account == "Ada <ada@example.com>"
    saved = json.loads(store.get("microsoft:connection"))
    assert saved["refresh_token"] == "r1" and saved["account"] == "Ada <ada@example.com>"
    auth._access = None
    assert auth.access_token() == "a2"
    assert seen[0] == ("/token/microsoft", {"code": "code", "redirect_uri": "https://auth.example/oauth/callback/microsoft"})
    assert seen[-1] == ("/refresh/microsoft", {"refresh_token": "r1"})
