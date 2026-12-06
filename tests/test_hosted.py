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
