"""End-to-end request-shape tests with a fake HTTP session."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from custom_components.galaxy_charging.api import (  # noqa: E402
    GalaxyChargingApi,
    build_signature,
    content_md5,
    encrypt_login_password,
)
from custom_components.galaxy_charging.const import (  # noqa: E402
    LOGIN_AUTH_APP_KEY,
    LOGIN_AUTH_APP_SECRET,
    RECHARGE_APP_KEY,
    RECHARGE_APP_SECRET,
    USER_API_APP_SECRET,
)
from custom_components.galaxy_charging.exceptions import (  # noqa: E402
    GalaxyApiError,
    GalaxyCaptchaRequired,
)


class FakeResponse:
    def __init__(self, payload, status: int = 200) -> None:
        self._payload = payload
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    async def text(self) -> str:
        return json.dumps(self._payload)


class FakeSession:
    def __init__(self, responses) -> None:
        self.responses = list(responses)
        self.requests: list[dict] = []

    def request(self, method, url, *, headers, data=None, timeout=None):
        self.requests.append(
            {"method": method, "url": url, "headers": dict(headers), "body": data}
        )
        return FakeResponse(self.responses.pop(0))


def verify_signature(request: dict) -> None:
    """Recompute the signature from the exact bytes that were sent."""
    headers = request["headers"]
    path = urlparse(request["url"]).path
    query = urlparse(request["url"]).query
    signed_path = f"{path}?{query}" if query else path
    key = int(headers["x-ca-key"])
    if key == RECHARGE_APP_KEY:
        secret = RECHARGE_APP_SECRET
    elif key == LOGIN_AUTH_APP_KEY:
        secret = LOGIN_AUTH_APP_SECRET
    else:
        secret = USER_API_APP_SECRET
    expected = build_signature(
        method=request["method"],
        accept=headers["accept"],
        body_md5=content_md5(request["body"]) if request["body"] else "",
        request_content_type=headers["content-type"],
        date=headers["date"],
        app_key=int(headers["x-ca-key"]),
        app_secret=secret,
        nonce=headers["x-ca-nonce"],
        timestamp=int(headers["x-ca-timestamp"]),
        path=signed_path,
        appcode=headers.get("x-ca-appcode"),
        extra_signed_headers={
            name: headers[name]
            for name in headers.get("x-ca-signature-headers", "").split(",")
            if name
            not in {"x-ca-key", "x-ca-nonce", "x-ca-timestamp", "x-ca-appcode"}
        }
        or None,
    )
    assert headers["x-ca-signature"] == expected


def run_flow() -> FakeSession:
    session = FakeSession(
        [
            {
                "code": "success",
                "data": {
                    "centerTokenDto": {"token": "user-token", "refreshToken": "rotated"}
                },
            },
            {"code": "success", "data": {"code": "oauth-code"}},
            {
                "code": 1,
                "data": [{"authToken": "recharge-token", "expireAt": 1893456000}],
            },
            {"code": 1, "data": [{"userId": "user-42"}]},
            {
                "code": 1,
                "data": [
                    {
                        "pilingsCode": "P1",
                        "name": "Home pile",
                        "status": 2,
                        "isOnline": 1,
                    }
                ],
            },
            {"code": 1, "model": {"code": "0", "reqId": "req-1"}},
            {"code": 1, "model": {"startChargeSeq": "seq-1"}},
        ]
    )

    async def scenario() -> None:
        api = GalaxyChargingApi(
            session, refresh_token="example", device_sn="device-sn"
        )
        await api.async_ensure_auth()
        assert api.user_id == "user-42"
        assert api.refresh_token == "rotated"

        piles = await api.async_get_piles()
        assert piles[0]["pilingsCode"] == "P1"

        result = await api.async_start_charge("P1")
        assert result["startChargeSeq"] == "seq-1"

    asyncio.run(scenario())
    return session


def test_auth_chain_and_charging_flow() -> None:
    session = run_flow()
    assert len(session.requests) == 7

    refresh, oauth, auth_token, userinfo, piles, precheck, start = session.requests

    # 1. User refresh is a GET with a refreshToken query and no token header.
    parsed = urlparse(refresh["url"])
    assert parsed.path == "/api/v1/login/refresh"
    assert parse_qs(parsed.query) == {"refreshToken": ["example"]}
    assert "token" not in refresh["headers"]

    # 2. OAuth query is sent in canonical (sorted) order.
    oauth_query = urlparse(oauth["url"]).query
    assert oauth_query == (
        "client_id=30000023&isDestruction=false&response_type=code"
        "&scope=snsapiUserinfo&state=1"
    )
    assert oauth["headers"]["x-ca-appcode"] == "galaxy-app-user"

    # 3. Recharge auth token uses the recharge key and an empty token header.
    assert auth_token["headers"]["token"] == ""
    assert auth_token["headers"]["channelid"] == "01701001"

    # 4. User info and pile list.
    assert userinfo["url"].endswith("/login/userinfo")
    assert json.loads(piles["body"]) == {"userId": "user-42"}
    assert piles["headers"]["token"] == "recharge-token"
    assert piles["headers"]["content-md5"] == content_md5(piles["body"])

    # 5. Pre-check and start bodies.
    assert json.loads(precheck["body"]) == {"type": "0", "pilingsCode": "P1"}
    assert json.loads(start["body"]) == {
        "type": "0",
        "pilingsCode": "P1",
        "reqId": "req-1",
    }

    for request in session.requests:
        verify_signature(request)


def test_recharge_zero_code_is_not_success() -> None:
    session = FakeSession(
        [
            {
                "code": "success",
                "data": {"centerTokenDto": {"token": "user-token"}},
            },
            {"code": "success", "data": {"code": "oauth-code"}},
            {"code": 1, "data": [{"authToken": "recharge-token", "expireAt": 1893456000}]},
            {"code": 1, "data": [{"userId": "user-42"}]},
            {"code": 0, "message": "denied"},
        ]
    )

    async def scenario() -> None:
        api = GalaxyChargingApi(session, refresh_token="example", device_sn="sn")
        await api.async_ensure_auth()
        try:
            await api.async_get_piles()
        except GalaxyApiError as err:
            assert "denied" in str(err)
        else:  # pragma: no cover
            raise AssertionError("code 0 must not be treated as success")

    asyncio.run(scenario())


def test_login_password_transform_matches_known_values() -> None:
    """The fixed AES key/IV must reproduce the expected password values."""
    assert encrypt_login_password("abcdefgh") == "4037510a1ae1640bc557a8f1fbee57c8"
    assert encrypt_login_password("Test123456s") == "23c7c485cb63384003d770cc0307f113"
    assert encrypt_login_password("Test123456a") == "b18165653910c2194b865729da269f62"


def test_password_login_request_and_token_extraction() -> None:
    session = FakeSession(
        [
            {
                "code": "success",
                "data": {
                    "centerTokenDto": {"token": "user-token", "refreshToken": "refresh-2"},
                    "hardwareDeviceId": "hw-device-1",
                },
            }
        ]
    )

    async def scenario() -> dict:
        api = GalaxyChargingApi(session, refresh_token="", device_sn="")
        return await api.async_login_password("13800000000", "Test123456s", "cert-1", "dev-1")

    tokens = asyncio.run(scenario())
    assert tokens == {
        "refresh_token": "refresh-2",
        "device_sn": "hw-device-1",
        "token": "user-token",
    }

    request = session.requests[0]
    assert urlparse(request["url"]).path == "/api/v1/login/pwdLogin"
    assert json.loads(request["body"]) == {"deviceType":"android","appVersion":"2.0.0","password":"23c7c485cb63384003d770cc0307f113","mobile":"13800000000","deviceModel":"Pixel 7","deviceId":"dev-1","certifyId":"cert-1"}
    assert request["headers"]["content-type"] == "application/json; charset=utf-8"
    verify_signature(request)


def test_sms_login_uses_query_parameters() -> None:
    session = FakeSession(
        [
            {
                "code": "success",
                "data": {"refreshToken": "refresh-sms", "hardwareDeviceId": "hw-sms"},
            }
        ]
    )

    async def scenario() -> dict:
        api = GalaxyChargingApi(session, refresh_token="", device_sn="")
        return await api.async_login_sms("13800000000", "123456", "dev-1")

    tokens = asyncio.run(scenario())
    assert tokens["refresh_token"] == "refresh-sms"
    assert tokens["device_sn"] == "hw-sms"

    request = session.requests[0]
    parsed = urlparse(request["url"])
    assert parsed.path == "/api/v1/login/mobileCodeLogin"
    assert parse_qs(parsed.query) == {
        "mobile": ["13800000000"],
        "verificationCode": ["123456"],
        "deviceId": ["dev-1"],
    }
    assert request["body"] is None
    verify_signature(request)


def test_send_sms_request() -> None:
    session = FakeSession([{"code": "success", "data": None}])

    async def scenario() -> None:
        api = GalaxyChargingApi(session, refresh_token="", device_sn="")
        await api.async_send_login_sms("13800000000", "cert-1", "dev-1")

    asyncio.run(scenario())
    request = session.requests[0]
    assert urlparse(request["url"]).path == "/api/v1/login/sendSms"
    assert json.loads(request["body"])["mobile"] == "13800000000"
    verify_signature(request)


def test_h5_oauth_keeps_gl_user_id_across_refresh() -> None:
    session = FakeSession(
        [
            {
                "code": "success",
                "data": {
                    "centerTokenDto": {
                        "token": "user-token",
                        "refreshToken": "rotated",
                    },
                    "centerUserInfoDto": None,
                },
            },
            {"code": "success", "data": {"code": "oauth-code"}},
        ]
    )

    async def scenario() -> str:
        api = GalaxyChargingApi(
            session,
            refresh_token="example",
            device_sn="device-sn",
            gl_user_id="gl-42",
        )
        return await api.async_fetch_oauth_code_h5()

    assert asyncio.run(scenario()) == "oauth-code"
    _, oauth = session.requests
    assert oauth["headers"]["gl_user_id"] == "gl-42"
    assert oauth["headers"]["token"] == "user-token"
    assert parse_qs(urlparse(oauth["url"]).query) == {
        "scope": ["snsapiUserinfo"],
        "response_type": ["code"],
        "isDestruction": ["false"],
        "state": ["1"],
        "client_id": ["30000023"],
    }
    verify_signature(oauth)


def test_captcha_challenge_is_typed() -> None:
    session = FakeSession(
        [{"code": "Slid_Check_Error", "data": None, "message": "人机校验失败"}]
    )

    async def scenario() -> None:
        api = GalaxyChargingApi(session, refresh_token="", device_sn="")
        await api.async_login_password("13800000000", "Test123456s", "cert-1", "dev-1")

    try:
        asyncio.run(scenario())
    except GalaxyCaptchaRequired:
        pass
    else:  # pragma: no cover
        raise AssertionError("captcha challenge must raise GalaxyCaptchaRequired")


def test_login_token_extraction_handles_nested_lists() -> None:
    api = GalaxyChargingApi(FakeSession([]), refresh_token="", device_sn="")
    tokens = api._login_tokens(
        {
            "code": "success",
            "data": [
                {
                    "auth": {"refreshToken": "r-1"},
                    "hardwareDeviceId": "dev-1",
                    "token": "t-1",
                }
            ],
        }
    )
    assert tokens == {"refresh_token": "r-1", "device_sn": "dev-1", "token": "t-1"}
