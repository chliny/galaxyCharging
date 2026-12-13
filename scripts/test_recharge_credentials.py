#!/usr/bin/env python3
"""Read-only credential diagnostic for the Geely Galaxy charging pile cloud.

Nothing is written anywhere and no state-changing endpoint is called.  The
script walks the authentication chain stage by stage and reports business
codes, response shapes and redacted fields so a Home Assistant problem can be
separated from a credential or protocol problem.

Usage:
    GALAXY_REFRESH_TOKEN='...' GALAXY_DEVICE_SN='...' \
        python scripts/test_recharge_credentials.py

No credentials are needed for a signature sanity check:
    python scripts/test_recharge_credentials.py --signature-check

Login and slider verification are performed from the Home Assistant config flow.

Optional:
    GALAXY_API_DEBUG=1   print redacted payloads for every stage
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import aiohttp

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from custom_components.galaxy_charging.api import (  # noqa: E402
    GalaxyChargingApi,
    redact,
)
from custom_components.galaxy_charging.const import (  # noqa: E402
    RECHARGE_API_BASE,
    USER_API_APP_KEY,
    USER_API_APP_SECRET,
    USER_API_BASE,
)

DEBUG = os.environ.get("GALAXY_API_DEBUG") == "1"


def mask(value: Any) -> str:
    """Show only that a value exists and its rough length."""
    if value in (None, ""):
        return "<empty>"
    text = str(value)
    if len(text) <= 6:
        return "*" * len(text)
    return f"{text[:2]}***{text[-2:]} (len={len(text)})"


def show(stage: str, payload: Any, **extra: Any) -> None:
    code = payload.get("code") if isinstance(payload, dict) else None
    message = payload.get("message") if isinstance(payload, dict) else None
    print(f"[{stage}] business_code={code!r} message={message!r}")
    for key, value in extra.items():
        print(f"    {key}: {value}")
    if DEBUG:
        print("    payload:", json.dumps(redact(payload), ensure_ascii=False)[:4000])


async def signature_check() -> int:
    """Prove the signing scheme against the live gateways without credentials.

    A correctly signed request is answered with a business error ("not logged
    in"); a wrong signature is rejected by the Aliyun gateway with HTTP 401.
    """
    async with aiohttp.ClientSession() as session:
        api = GalaxyChargingApi(
            session, refresh_token="example", device_sn="dummy-device"
        )

        headers = api._recharge_headers(
            method="GET", path="/login/userinfo", body=b"", token=None
        )
        async with session.get(f"{RECHARGE_API_BASE}/login/userinfo", headers=headers) as resp:
            body = await resp.text()
        print(f"recharge gateway: HTTP {resp.status} {body[:200]}")
        if resp.status == 401:
            print("  signature rejected")
            return 1
        print("  signature accepted (business error expected)")

        path = f"/api/v1/login/refresh?{urlencode({'refreshToken': 'example'})}"
        headers = api._gateway_headers(
            method="GET",
            path=path,
            body=b"",
            app_key=USER_API_APP_KEY,
            app_secret=USER_API_APP_SECRET,
            token=None,
            content_type="application/x-www-form-urlencoded; charset=utf-8",
        )
        headers.update(
            {
                "usetoken": "true",
                "deviceSN": "dummy-device",
                "taenantid": "569001701001",
                "svcsid": "",
                "txCookie": "",
                "appId": "galaxy-app",
                "appVersion": "1.39.0",
                "platform": "Android",
            }
        )
        async with session.get(f"{USER_API_BASE}{path}", headers=headers) as resp:
            body = await resp.text()
        print(f"user gateway: HTTP {resp.status} {body[:200]}")
        if resp.status == 401:
            print("  signature rejected")
            return 1
        print("  signature accepted (business error expected)")
    return 0


async def main() -> int:
    if "--signature-check" in sys.argv[1:]:
        return await signature_check()

    refresh_token = os.environ.get("GALAXY_REFRESH_TOKEN", "").strip()
    device_sn = os.environ.get("GALAXY_DEVICE_SN", "").strip()
    if not refresh_token or not device_sn:
        print("GALAXY_REFRESH_TOKEN and GALAXY_DEVICE_SN must be set", file=sys.stderr)
        return 2

    async with aiohttp.ClientSession() as session:
        client = GalaxyChargingApi(
            session, refresh_token=refresh_token, device_sn=device_sn
        )

        # Stage 1: user cloud refresh token -> user token.
        await client.async_refresh_user_token()
        show("1/6 user token", client.last_payload)
        print(f"      user token acquired: {bool(client._user_token)}")
        print(f"      refresh token rotated: {client.refresh_token != refresh_token}")

        # Stage 2: OAuth code.
        code = await client.async_fetch_oauth_code()
        show("2/6 oauth code", client.last_payload)
        print(f"      oauth code acquired: {mask(code)}")

        # Stage 3: recharge token.
        await client.async_refresh_recharge_token()
        show("3/6 recharge token", client.last_payload)
        print(
            "      recharge token acquired:",
            bool(client._recharge_token),
            f"expires_at={int(client._recharge_expires_at)}",
        )

        # Stage 4: recharge user info.
        user_id = await client.async_fetch_user_id()
        show("4/6 recharge userinfo", client.last_payload)
        print(f"      recharge user id: {mask(user_id)}")

        # Stage 5: pile list.
        piles = await client.async_get_piles()
        show("5/6 pile list", client.last_payload)
        print(f"      piles found: {len(piles)}")
        for index, item in enumerate(piles):
            print(
                f"      pile[{index}] keys={sorted(item)} "
                f"name={item.get('name')!r} status={item.get('status')!r} "
                f"isOnline={item.get('isOnline')!r} code={mask(item.get('pilingsCode'))}"
            )

        if not piles:
            print("[6/6] skipped: no pile to inspect")
            return 0

        first = str(piles[0].get("pilingsCode", ""))
        detail = await client.async_get_pile_detail(first)
        print(f"[6/6] detail keys={sorted(detail)}")

        if detail.get("status") == 2:
            charging = await client.async_get_charging_data(first)
            print(f"      live charging keys={sorted(charging)}")
        else:
            print("      live charging skipped: pile is not charging")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
