"""Offline tests for the signed request layer.

Expected signatures were produced independently with the OpenSSL CLI
(`openssl dgst -sha256 -hmac ... -binary | base64`).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from custom_components.galaxy_charging.api import (  # noqa: E402
    build_signature,
    content_md5,
    h5_signed_request,
    sorted_query_path,
    utc_http_date,
)
from custom_components.galaxy_charging.const import (  # noqa: E402
    RECHARGE_APP_KEY,
    RECHARGE_APP_SECRET,
    USER_API_APP_CODE,
    USER_API_APP_KEY,
    USER_API_APP_SECRET,
)
from custom_components.galaxy_charging.models import Pile  # noqa: E402

DATE = "Sat, 13 Dec 2026 08:00:00 GMT"
TS = 1765612800000
NONCE = "00000000-0000-4000-8000-000000000000"


def test_http_date_is_rfc1123() -> None:
    assert utc_http_date(0) == "Thu, 01 Jan 1970 00:00:00 GMT"


def test_content_md5_matches_body() -> None:
    body = b'{"type":"0","pilingsCode":"123"}'
    assert content_md5(body) == "pqVwf6G/6lEXdauBaiokWg=="


def test_recharge_post_signature() -> None:
    body = json.dumps({"type": "0", "pilingsCode": "123"}, separators=(",", ":")).encode()
    signature = build_signature(
        method="POST",
        accept="application/json; charset=utf-8",
        body_md5=content_md5(body),
        request_content_type="application/json; charset=UTF-8",
        date=DATE,
        app_key=RECHARGE_APP_KEY,
        app_secret=RECHARGE_APP_SECRET,
        nonce=NONCE,
        timestamp=TS,
        path="/app/hcharger/chargePreCheck",
    )
    assert signature == "MyJGZbuoiP1Ve0XpwUNUMWcmYvw1xFWxKjUUqeSU2tw="


def test_user_get_signature() -> None:
    path = "/api/v1/login/refresh?refreshToken=abc"
    signature = build_signature(
        method="GET",
        accept="application/json; charset=utf-8",
        body_md5="",
        request_content_type="application/x-www-form-urlencoded; charset=utf-8",
        date=DATE,
        app_key=USER_API_APP_KEY,
        app_secret=USER_API_APP_SECRET,
        nonce=NONCE,
        timestamp=TS,
        path=path,
    )
    assert signature == "g1PN2TbScQt9qzoOilmNYQykweM+HYN7W5jK2hoFI8I="


def test_oauth_signature_with_appcode_and_sorted_query() -> None:
    query = "scope=snsapiUserinfo&response_type=code&isDestruction=false&state=1&client_id=30000023"
    path = sorted_query_path(f"/api/v1/oauth2/code?{query}")
    assert path == (
        "/api/v1/oauth2/code?client_id=30000023&isDestruction=false"
        "&response_type=code&scope=snsapiUserinfo&state=1"
    )
    signature = build_signature(
        method="GET",
        accept="application/json; charset=utf-8",
        body_md5="",
        request_content_type="application/x-www-form-urlencoded; charset=utf-8",
        date=DATE,
        app_key=USER_API_APP_KEY,
        app_secret=USER_API_APP_SECRET,
        nonce=NONCE,
        timestamp=TS,
        path=path,
        appcode=USER_API_APP_CODE,
    )
    assert signature == "xe0/EOxqL3MOL6yreYfBz8ljtr+Thccf7urOdy5VO1k="


def test_h5_signature_matches_official_sdk() -> None:
    ctoken = "0123456789abcdef" * 4
    headers, body = h5_signed_request(
        path="/app/equipment/v2/manage/getEquipmentExt",
        body_data={"providerNo": "DIRECT_WDZ", "equipmentId": "12345678901"},
        authorization="Bearer abc",
        ctoken=ctoken,
        device_code="device",
        random1=88,
        random2=14,
        timestamp="1797208272018",
        nonce="bd2a0ca6-dd53-4a01-af59-9b6f308ea19f",
    )
    assert body == b'{"providerNo":"DIRECT_WDZ","equipmentId":"12345678901"}'
    assert headers["content-md5"] == "HWZ4NcUjlGK/+rv/zuPLuQ=="
    assert headers["signature"] == "JdFwBSS2AYz8ny4bQ+I0Hih0m3eks9gCRix2XvGJ3u4="


def test_pile_status_zero_survives_detail_merge() -> None:
    pile = Pile.from_list_item(
        {"pilingsCode": "123", "name": "Home", "status": 0, "isOnline": 1}, "u1"
    )
    assert pile.status == 0
    # A detail block without a status must not erase the list status.
    pile.apply_detail({"name": "Home pile"})
    assert pile.status == 0
    assert pile.name == "Home pile"
    assert pile.online is True
    assert pile.status_label == "idle"


def test_pile_measurement_derivation() -> None:
    pile = Pile.from_list_item({"pilingsCode": "123", "status": 2}, "u1")
    pile.apply_charging(
        {"voltageA": 230, "currentA": 10, "lastChargeTotalPower": 4.5, "lastChargeHours": 1.2}
    )
    assert pile.power_kw == 2.3
    assert pile.session_energy == 4.5
    assert pile.session_hours == 1.2
    assert pile.is_charging is True
