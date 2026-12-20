"""Cloud client for Geely Galaxy home charging piles.

The protocol implemented here is used by the official Android app
(`com.geelygalaxy.customer` 2.0.0).  Every request is signed with the Aliyun
API gateway scheme used by the app:

    string_to_sign = METHOD \n accept \n content-md5 \n content-type \n
                     date \n [x-ca-appcode:...\n] x-ca-key:...\n
                     x-ca-nonce:...\n x-ca-timestamp:...\n path

The path is signed in the exact form it is requested, including a
lexicographically sorted query string.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import random
import time
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode

import aiohttp
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .const import (
    APP_ID,
    APP_VERSION,
    CHARGE_ACTION_START,
    CHARGE_ACTION_STOP,
    CHARGE_PRECHECK_PATH,
    CHARGE_START_PATH,
    CHARGING_DATA_PATH,
    GEE_TEST_VALIDATE_PATH,
    HAOHAN_API_BASE,
    HAOHAN_APP_ID,
    HAOHAN_BOOK_GET_PATH,
    HAOHAN_BOOK_SET_PATH,
    HAOHAN_CHANNEL_ID,
    HAOHAN_CHARGE_STATUS_PATH,
    HAOHAN_DISCHARGE_ORDERS_PATH,
    HAOHAN_DISCHARGE_START_PATH,
    HAOHAN_DISCHARGE_STOP_PATH,
    HAOHAN_EQUIPMENT_CONFIG_PATH,
    HAOHAN_EQUIPMENT_INFO_PATH,
    HAOHAN_EQUIPMENTS_PATH,
    HAOHAN_JWT_PATH,
    HAOHAN_PNC_CLOSE_PATH,
    HAOHAN_PNC_OPEN_PATH,
    HAOHAN_SDK_VERSION,
    HAOHAN_SOURCE_TYPE_KEY,
    HAOHAN_SYSTEM,
    HAOHAN_TOKEN_PATH,
    HAOHAN_VIN_ACTIVE_PATH,
    HAOHAN_VIN_BIND_PATH,
    HAOHAN_VIN_UNBIND_PATH,
    HAOHAN_VINS_PATH,
    LOGIN_APP_VERSION,
    LOGIN_AUTH_APP_CODE,
    LOGIN_AUTH_APP_KEY,
    LOGIN_AUTH_APP_SECRET,
    LOGIN_DEVICE_MODEL,
    LOGIN_PASSWORD_KEY,
    LOGIN_PASSWORD_PATH,
    LOGIN_SMS_PATH,
    LOGIN_SMS_SEND_PATH,
    OAUTH_CODE_PATH,
    OAUTH_CODE_QUERY,
    PILE_DETAIL_PATH,
    PILE_LIST_PATH,
    RECHARGE_API_BASE,
    RECHARGE_APP_KEY,
    RECHARGE_APP_SECRET,
    RECHARGE_AUTH_TOKEN_PATH,
    RECHARGE_CHANNEL_ID,
    RECHARGE_TOKEN_REFRESH_MARGIN,
    RECHARGE_USERINFO_PATH,
    REQUEST_TIMEOUT,
    SECURITY_CONFIG_PATH,
    TENANT_ID,
    USER_API_APP_CODE,
    USER_API_APP_KEY,
    USER_API_APP_SECRET,
    USER_API_BASE,
    USER_AGENT,
    USER_REFRESH_PATH,
    USER_TOKEN_REFRESH_SECONDS,
)
from .exceptions import (
    GalaxyApiError,
    GalaxyAuthError,
    GalaxyCaptchaRequired,
    GalaxyConnectionError,
)

_SENSITIVE_KEY_PARTS = ("token", "secret", "password", "authorization", "session", "cookie")

_UNSET = object()


# ---------------------------------------------------------------------------
# Pure signing helpers (unit tested without Home Assistant)


def utc_http_date(timestamp: float | None = None) -> str:
    """Return the RFC 1123 date header used by the gateway."""
    moment = datetime.fromtimestamp(time.time() if timestamp is None else timestamp, UTC)
    return moment.strftime("%a, %d %b %Y %H:%M:%S GMT")


def content_md5(body: bytes) -> str:
    """Return the base64 encoded MD5 digest of a request body."""
    return base64.b64encode(hashlib.md5(body).digest()).decode("ascii")


def sorted_query_path(path: str) -> str:
    """Sort query parameters because the gateway signs them in order."""
    if "?" not in path:
        return path
    base, query = path.split("?", 1)
    pairs = parse_qsl(query, keep_blank_values=True)
    return f"{base}?{urlencode(sorted(pairs))}"


def build_signature(
    *,
    method: str,
    accept: str,
    body_md5: str,
    request_content_type: str,
    date: str,
    app_key: int,
    app_secret: str,
    nonce: str,
    timestamp: int,
    path: str,
    appcode: str | None = None,
    extra_signed_headers: Mapping[str, str] | None = None,
) -> str:
    """Build the base64 HMAC-SHA256 signature for one request."""
    parts = [
        method.upper(),
        accept,
        body_md5,
        request_content_type,
        date,
    ]
    signed = {"x-ca-key": str(app_key), "x-ca-nonce": nonce, "x-ca-timestamp": str(timestamp)}
    if appcode:
        signed["x-ca-appcode"] = appcode
    if extra_signed_headers:
        signed.update(extra_signed_headers)
    parts.extend(f"{name}:{signed[name]}" for name in sorted(signed))
    parts.append(path)
    string_to_sign = "\n".join(parts)
    digest = hmac.new(app_secret.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha256)
    return base64.b64encode(digest.digest()).decode("ascii")


def encrypt_login_password(password: str) -> str:
    """Reproduce the client-side password value sent to `pwdLogin`.

    The official client encrypts the plaintext with AES-128-CBC (PKCS7
    padding) using a fixed client constant as both key and IV, and sends the
    lowercase hex digest.  Verified against three known request values.
    """
    padder = padding.PKCS7(128).padder()
    padded = padder.update(password.encode("utf-8")) + padder.finalize()
    encryptor = Cipher(
        algorithms.AES(LOGIN_PASSWORD_KEY), modes.CBC(LOGIN_PASSWORD_KEY)
    ).encryptor()
    return (encryptor.update(padded) + encryptor.finalize()).hex()



H5_ACCEPT = "application/json; charset=utf-8"
H5_CONTENT_TYPE = "application/json; charset=UTF-8"


def h5_common_headers(device_code: str) -> dict[str, str]:
    """Headers sent by the official home-pile H5 SDK."""
    return {
        "appId": HAOHAN_APP_ID,
        "channelId": HAOHAN_CHANNEL_ID,
        "system": HAOHAN_SYSTEM,
        "version": LOGIN_APP_VERSION,
        "sdkVersion": HAOHAN_SDK_VERSION,
        "sourceCode": "1",
        "appUser": "C",
        "network": "WIFI",
        "deviceType": "H5-ANDROID",
        "device": "Google Pixel 7",
        "deviceCode": device_code,
        "dataTheme": "light",
        "operator": "",
    }


def h5_signed_request(
    *,
    path: str,
    body_data: dict[str, Any] | None,
    authorization: str | None,
    ctoken: str | None,
    device_code: str,
    method: str = "post",
    accept: str = H5_ACCEPT,
    content_type: str = H5_CONTENT_TYPE,
    random1: int | None = None,
    random2: int | None = None,
    timestamp: str | None = None,
    nonce: str | None = None,
) -> tuple[dict[str, str], bytes]:
    """Reproduce the H5 request signature (HmacSHA256 over ordered values)."""
    body = b""
    body_md5 = ""
    if body_data is not None:
        body = json.dumps(
            body_data, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        if method.upper() == "POST" and "application/json" in content_type:
            body_md5 = base64.b64encode(hashlib.md5(body).digest()).decode("ascii")

    stamp = timestamp if timestamp is not None else str(int(time.time() * 1000))
    r1 = random1 if random1 is not None else random.randint(0, 99)
    r2 = random2 if random2 is not None else random.randint(8, 24)
    if ctoken:
        start = 1 if r1 & 1 else r2
        key = ctoken[start : start + r2]
    else:
        key = stamp

    values = (
        method.upper(),
        "HmacSHA256",
        accept,
        body_md5,
        path,
        authorization,
        ctoken,
        r1,
        r2,
        nonce or str(uuid.uuid4()),
        stamp,
    )
    message = "".join(
        "undefined" if value is None else str(value) for value in values
    )
    signature = base64.b64encode(
        hmac.new(key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).digest()
    ).decode("ascii")

    headers = h5_common_headers(device_code)
    headers.update(
        {
            "sign-method": "HmacSHA256",
            "accept": accept,
            "content-md5": body_md5,
            "random1": str(r1),
            "random2": str(r2),
            "nonce": values[9],
            "timestamp": stamp,
            "signature": signature,
            "Content-Type": content_type,
        }
    )
    if authorization:
        headers["Authorization"] = authorization
    if ctoken:
        headers["ctoken"] = ctoken
    return headers, body


def _jwt_expires_at(authorization: str) -> float:
    """Read the expiry of a Bearer JWT, falling back to one hour."""
    token = authorization.removeprefix("Bearer ").strip()
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload))
        return float(data["exp"])
    except (IndexError, KeyError, ValueError, TypeError):
        return time.time() + 3600


def _find_dict(payload: Any, key: str) -> dict[str, Any] | None:
    if isinstance(payload, dict):
        value = payload.get(key)
        if isinstance(value, dict):
            return value
        for item in payload.values():
            found = _find_dict(item, key)
            if found is not None:
                return found
    elif isinstance(payload, list):
        for item in payload:
            found = _find_dict(item, key)
            if found is not None:
                return found
    return None


def redact(value: Any) -> Any:
    """Recursively hide credential-looking values in diagnostic output."""
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if isinstance(key, str) and any(part in key.lower() for part in _SENSITIVE_KEY_PARTS):
                result[key] = "**redacted**"
            else:
                result[key] = redact(item)
        return result
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def _user_success(code: Any) -> bool:
    """Success codes used by galaxy-user-api (`"success"`)."""
    return code in ("success", "SUCCESS", "000")


def _recharge_success(code: Any) -> bool:
    """Success code used by api-recharge (`1`)."""
    return code in (1, "1", True)


def _normalise_json(payload: Any) -> Any:
    """Decode responses that are nested inside a JSON string."""
    if isinstance(payload, str):
        try:
            return json.loads(payload)
        except ValueError:
            return payload
    if isinstance(payload, dict):
        for key in ("data", "result"):
            nested = payload.get(key)
            if isinstance(nested, str) and nested[:1] in ("{", "["):
                try:
                    payload[key] = json.loads(nested)
                except ValueError:
                    pass
    return payload


def _as_list(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        return [value]
    return []


def _first_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        try:
            return int(float(value))
        except ValueError:
            return None
    return None


_AUTH_MARKERS = ("登录", "token", "auth", "过期", "expired", "失效", "invalid", "无效")
_CAPTCHA_MARKERS = ("Slid_Check_Error", "人机校验", "captcha", "验证码校验")


def _find_value(payload: Any, key: str) -> Any:
    """Find the first value for `key` anywhere in a nested response."""
    target = key.lower()
    if isinstance(payload, dict):
        for name, value in payload.items():
            if isinstance(name, str) and name.lower() == target and value not in (None, ""):
                return value
        for value in payload.values():
            found = _find_value(value, key)
            if found not in (None, ""):
                return found
    elif isinstance(payload, list):
        for item in payload:
            found = _find_value(item, key)
            if found not in (None, ""):
                return found
    return None


def _raise_login_error(payload: dict[str, Any], what: str) -> None:
    """Translate a login failure, keeping captcha challenges distinguishable."""
    code = str(payload.get("code") or "")
    message = str(payload.get("message") or payload.get("msg") or code)
    if code == "Slid_Check_Error" or any(m in message for m in _CAPTCHA_MARKERS):
        raise GalaxyCaptchaRequired(message)
    if any(marker in message for marker in ("验证码错误", "密码错误", "账号或密码", "账号不存在")):
        raise GalaxyAuthError(message)
    raise GalaxyApiError(f"{what}: {message}", code=payload.get("code"))


def _raise_recharge_error(payload: dict[str, Any], what: str) -> None:
    """Translate a recharge business failure into a domain exception."""
    message = str(payload.get("message") or payload.get("msg") or payload.get("code"))
    lowered = message.lower()
    if any(marker in lowered for marker in _AUTH_MARKERS):
        raise GalaxyAuthError(f"{what}: {message}")
    raise GalaxyApiError(f"{what}: {message}", code=payload.get("code"))


class GalaxyChargingApi:
    """Signed HTTP client for the recharge cloud."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        refresh_token: str,
        device_sn: str,
        gl_user_id: str | None = None,
        app_version: str = APP_VERSION,
        tokens_updated_callback=None,
    ) -> None:
        self._session = session
        self._refresh_token = refresh_token
        self._device_sn = device_sn
        self._app_version = app_version
        self._tokens_updated = tokens_updated_callback

        self._user_token: str | None = None
        self._user_token_at = 0.0
        self._recharge_token: str | None = None
        self._recharge_expires_at = 0.0
        self._user_id: str | None = None
        self._gl_user_id: str | None = gl_user_id
        self._h5_authorization: str | None = None
        self._h5_ctoken: str | None = None
        self._h5_expires_at = 0.0
        self._h5_device_code = base64.b64encode(uuid.uuid4().bytes).decode("ascii")
        self._h5_providers: dict[str, str] = {}
        self._last_payload: dict[str, Any] | None = None

    # -- properties -----------------------------------------------------
    @property
    def refresh_token(self) -> str:
        return self._refresh_token

    @property
    def user_id(self) -> str | None:
        return self._user_id

    @property
    def gl_user_id(self) -> str | None:
        return self._gl_user_id

    @property
    def last_payload(self) -> dict[str, Any] | None:
        """Business payload of the most recent request (for diagnostics)."""
        return self._last_payload

    # -- low level ------------------------------------------------------
    async def _request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        body: bytes | None = None,
    ) -> dict[str, Any]:
        try:
            async with self._session.request(
                method,
                url,
                headers=headers,
                data=body,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as response:
                text = await response.text()
                if response.status in (401, 403):
                    raise GalaxyAuthError(f"HTTP {response.status} for {url.split('?')[0]}")
                if response.status >= 500:
                    raise GalaxyConnectionError(f"HTTP {response.status} for {url.split('?')[0]}")
                try:
                    payload = json.loads(text)
                except ValueError as err:
                    raise GalaxyApiError(
                        f"Non-JSON response (HTTP {response.status})", code=response.status
                    ) from err
        except aiohttp.ClientError as err:
            raise GalaxyConnectionError(str(err)) from err
        except TimeoutError as err:
            raise GalaxyConnectionError("request timed out") from err

        payload = _normalise_json(payload)
        if not isinstance(payload, dict):
            raise GalaxyApiError("Unexpected response shape")
        self._last_payload = payload
        return payload

    def _gateway_headers(
        self,
        *,
        method: str,
        path: str,
        body: bytes,
        app_key: int,
        app_secret: str,
        token: str | None,
        content_type: str,
        appcode: str | None = None,
        extra_signed_headers: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        signed_path = sorted_query_path(path)
        date = utc_http_date()
        timestamp = int(time.time() * 1000)
        nonce = str(uuid.uuid4())
        body_md5 = content_md5(body) if body else ""
        accept = "application/json; charset=utf-8"

        headers = {
            "date": date,
            "x-ca-key": str(app_key),
            "x-ca-nonce": nonce,
            "x-ca-timestamp": str(timestamp),
            "x-ca-signature": build_signature(
                method=method,
                accept=accept,
                body_md5=body_md5,
                request_content_type=content_type,
                date=date,
                app_key=app_key,
                app_secret=app_secret,
                nonce=nonce,
                timestamp=timestamp,
                path=signed_path,
                appcode=appcode,
                extra_signed_headers=extra_signed_headers,
            ),
            "ca_version": "1",
            "accept": accept,
            "usetoken": "1",
            "content-type": content_type,
            "user-agent": USER_AGENT,
            "Cache-Control": "no-cache",
        }
        if body:
            headers["content-md5"] = body_md5
        if appcode:
            headers["x-ca-appcode"] = appcode
        signed_names = {
            "x-ca-key",
            "x-ca-nonce",
            "x-ca-timestamp",
        }
        if appcode:
            signed_names.add("x-ca-appcode")
        if extra_signed_headers:
            headers.update(extra_signed_headers)
            signed_names.update(extra_signed_headers)
        headers["x-ca-signature-headers"] = ",".join(sorted(signed_names))
        if token:
            headers["token"] = token
        return headers

    # -- authentication -------------------------------------------------
    def _user_headers(
        self,
        *,
        method: str,
        path: str,
        body: bytes,
        content_type: str = "application/json; charset=utf-8",
        appcode: str | None = None,
        token: str | None = None,
    ) -> dict[str, str]:
        """Headers used by galaxy-user-api (login, refresh and OAuth)."""
        headers = self._gateway_headers(
            method=method,
            path=path,
            body=body,
            app_key=USER_API_APP_KEY,
            app_secret=USER_API_APP_SECRET,
            token=token,
            content_type=content_type,
            appcode=appcode,
        )
        headers.update(
            {
                "usetoken": "true",
                "deviceSN": self._device_sn,
                "taenantid": TENANT_ID,
                "svcsid": "",
                "txCookie": "",
                "appId": APP_ID,
                "appVersion": self._app_version,
                "platform": "Android",
            }
        )
        return headers

    def _login_tokens(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Normalise a login response and locate its refresh token."""
        code = payload.get("code")
        if not _user_success(code) and code not in (0, "0"):
            _raise_login_error(payload, "login rejected")

        info = _find_dict(payload, "centerUserInfoDto")
        if info is not None and info.get("id") not in (None, ""):
            self._gl_user_id = str(info["id"])
        refresh = _find_value(payload, "refreshToken")
        device = _find_value(payload, "hardwareDeviceId") or _find_value(payload, "deviceSN")
        token = _find_value(payload, "token")
        if not refresh:
            raise GalaxyApiError("login response did not contain a refreshToken")
        return {
            "refresh_token": str(refresh),
            "device_sn": str(device) if device else None,
            "token": str(token) if token else None,
        }

    def _login_auth_headers(
        self,
        *,
        method: str,
        path: str,
        body: bytes,
        content_type: str = "application/json; charset=utf-8",
    ) -> dict[str, str]:
        """Headers for the login/captcha gateway (app key 204925390)."""
        headers = self._gateway_headers(
            method=method,
            path=path,
            body=body,
            app_key=LOGIN_AUTH_APP_KEY,
            app_secret=LOGIN_AUTH_APP_SECRET,
            token=None,
            content_type=content_type,
            appcode=LOGIN_AUTH_APP_CODE,
        )
        headers.update(
            {
                "usetoken": "true",
                "deviceSN": self._device_sn,
                "tenantid": TENANT_ID,
                "txCookie": "",
                "appId": APP_ID,
                "appVersion": LOGIN_APP_VERSION,
                "platform": "Android",
            }
        )
        return headers

    async def async_get_security_config(self) -> dict[str, Any]:
        """Fetch the GeeTest v4 configuration for this app."""
        path = f"{SECURITY_CONFIG_PATH}?type=GEE_TEST_V4"
        headers = self._login_auth_headers(
            method="GET",
            path=path,
            body=b"",
            content_type="application/x-www-form-urlencoded; charset=utf-8",
        )
        payload = await self._request("GET", f"{USER_API_BASE}{path}", headers=headers)
        data = payload.get("data")
        if not _user_success(payload.get("code")) or not isinstance(data, dict):
            _raise_login_error(payload, "security config rejected")
        return data

    async def async_validate_captcha(self, result: dict[str, Any]) -> str:
        """Exchange a solved GeeTest challenge for a certifyId."""
        body = json.dumps(
            {
                "passToken": result.get("pass_token") or result.get("passToken"),
                "lotNumber": result.get("lot_number") or result.get("lotNumber"),
                "genTime": result.get("gen_time") or result.get("genTime"),
                "captchaOutput": result.get("captcha_output") or result.get("captchaOutput"),
            },
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        headers = self._login_auth_headers(
            method="POST", path=GEE_TEST_VALIDATE_PATH, body=body
        )
        payload = await self._request(
            "POST", f"{USER_API_BASE}{GEE_TEST_VALIDATE_PATH}", headers=headers, body=body
        )
        data = payload.get("data")
        if not _user_success(payload.get("code")) or not isinstance(data, dict):
            _raise_login_error(payload, "captcha validation rejected")
        certify_id = data.get("certifyId")
        if not certify_id or data.get("pass") is False:
            _raise_login_error(payload, "captcha validation failed")
        return str(certify_id)

    async def async_login_password(
        self, mobile: str, password: str, certify_id: str, device_id: str
    ) -> dict[str, Any]:
        """Log in with phone number and the plaintext password."""
        body = json.dumps(
            {
                "deviceType": "android",
                "appVersion": LOGIN_APP_VERSION,
                "password": encrypt_login_password(password),
                "mobile": mobile,
                "deviceModel": LOGIN_DEVICE_MODEL,
                "deviceId": device_id,
                "certifyId": certify_id,
            },
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        headers = self._login_auth_headers(
            method="POST", path=LOGIN_PASSWORD_PATH, body=body
        )
        payload = await self._request(
            "POST", f"{USER_API_BASE}{LOGIN_PASSWORD_PATH}", headers=headers, body=body
        )
        return self._login_tokens(payload)

    async def async_send_login_sms(
        self, mobile: str, certify_id: str, device_id: str
    ) -> None:
        """Ask the cloud to send an SMS login code."""
        body = json.dumps(
            {
                "deviceType": "android",
                "appVersion": LOGIN_APP_VERSION,
                "mobile": mobile,
                "deviceModel": LOGIN_DEVICE_MODEL,
                "deviceId": device_id,
                "certifyId": certify_id,
            },
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        headers = self._login_auth_headers(
            method="POST", path=LOGIN_SMS_SEND_PATH, body=body
        )
        payload = await self._request(
            "POST", f"{USER_API_BASE}{LOGIN_SMS_SEND_PATH}", headers=headers, body=body
        )
        if not _user_success(payload.get("code")) and payload.get("code") not in (0, "0"):
            _raise_login_error(payload, "sms send rejected")

    async def async_login_sms(
        self, mobile: str, verification_code: str, device_id: str
    ) -> dict[str, Any]:
        """Log in with a phone number and the SMS code."""
        path = sorted_query_path(
            f"{LOGIN_SMS_PATH}?"
            f"{urlencode({'mobile': mobile, 'verificationCode': verification_code, 'deviceId': device_id})}"
        )
        headers = self._login_auth_headers(
            method="POST",
            path=path,
            body=b"",
            content_type="application/x-www-form-urlencoded; charset=utf-8",
        )
        payload = await self._request("POST", f"{USER_API_BASE}{path}", headers=headers)
        return self._login_tokens(payload)

    async def async_refresh_user_token(self) -> None:
        """Exchange the long lived refresh token for a user API token."""
        path = f"{USER_REFRESH_PATH}?{urlencode({'refreshToken': self._refresh_token})}"
        headers = self._user_headers(
            method="GET",
            path=path,
            body=b"",
            content_type="application/x-www-form-urlencoded; charset=utf-8",
        )
        payload = await self._request("GET", f"{USER_API_BASE}{path}", headers=headers)

        data = payload.get("data")
        if isinstance(data, list):
            data = data[0] if data else {}
        if not isinstance(data, dict):
            data = {}
        center = data.get("centerTokenDto") if isinstance(data.get("centerTokenDto"), dict) else data
        info = data.get("centerUserInfoDto")
        if isinstance(info, dict) and info.get("id") not in (None, ""):
            self._gl_user_id = str(info["id"])

        token = center.get("token") or data.get("token")
        if not _user_success(payload.get("code")) or not token:
            raise GalaxyAuthError(
                f"user token refresh rejected: {payload.get('message') or payload.get('code')}"
            )

        self._user_token = str(token)
        self._user_token_at = time.monotonic()
        new_refresh = center.get("refreshToken") or data.get("refreshToken")
        if isinstance(new_refresh, str) and new_refresh and new_refresh != self._refresh_token:
            self._refresh_token = new_refresh
            if self._tokens_updated is not None:
                await self._tokens_updated(self._refresh_token)

    async def async_fetch_oauth_code(self) -> str:
        """Ask the user cloud for a short lived OAuth code."""
        path = sorted_query_path(f"{OAUTH_CODE_PATH}?{OAUTH_CODE_QUERY}")
        headers = self._user_headers(
            method="GET",
            path=path,
            body=b"",
            content_type="application/x-www-form-urlencoded; charset=utf-8",
            appcode=USER_API_APP_CODE,
            token=self._user_token,
        )
        payload = await self._request("GET", f"{USER_API_BASE}{path}", headers=headers)
        data = payload.get("data")
        if isinstance(data, list):
            data = data[0] if data else {}
        code = data.get("code") if isinstance(data, dict) else None
        if not _user_success(payload.get("code")) or not code:
            raise GalaxyAuthError("oauth code request rejected")
        return str(code)


    # -- home-pile v2 (haohan H5 API) ------------------------------------
    def _login_oauth_headers(self, path: str, *, user_token: str) -> dict[str, str]:
        headers = self._gateway_headers(
            method="GET",
            path=path,
            body=b"",
            app_key=LOGIN_AUTH_APP_KEY,
            app_secret=LOGIN_AUTH_APP_SECRET,
            token=user_token,
            content_type="application/x-www-form-urlencoded; charset=utf-8",
            appcode=LOGIN_AUTH_APP_CODE,
            extra_signed_headers={
                "gl_user_id": str(self._gl_user_id),
                "token": user_token,
            },
        )
        headers.update(
            {
                "usetoken": "true",
                "deviceSN": self._device_sn,
                "tenantid": TENANT_ID,
                "txCookie": "",
                "appid": APP_ID,
                "appVersion": LOGIN_APP_VERSION,
                "platform": "Android",
            }
        )
        return headers

    async def async_fetch_oauth_code_h5(self) -> str:
        """Fetch a Geely OAuth code for the haohan home-pile service."""
        token_stale = (
            not self._user_token
            or not self._gl_user_id
            or time.monotonic() - self._user_token_at > USER_TOKEN_REFRESH_SECONDS - 60
        )
        if token_stale:
            await self.async_refresh_user_token()
        if not self._user_token or not self._gl_user_id:
            raise GalaxyAuthError("home-pile OAuth requires a user token")

        path = sorted_query_path(f"{OAUTH_CODE_PATH}?{OAUTH_CODE_QUERY}")
        headers = self._login_oauth_headers(path, user_token=self._user_token)
        payload = await self._request("GET", f"{USER_API_BASE}{path}", headers=headers)
        data = payload.get("data")
        code = data.get("code") if isinstance(data, dict) else None
        if not _user_success(payload.get("code")) or not code:
            _raise_login_error(payload, "home-pile OAuth rejected")
        return str(code)

    async def async_ensure_h5_auth(self) -> None:
        """Make sure a usable haohan JWT and ctoken exist."""
        if self._h5_authorization and time.time() < self._h5_expires_at - 60:
            return
        code = await self.async_fetch_oauth_code_h5()
        token_data = await self._haohan_post(
            HAOHAN_TOKEN_PATH,
            {"code": code, "sourceTypeKey": HAOHAN_SOURCE_TYPE_KEY},
            auth=False,
        )
        auth_token = (token_data or {}).get("authToken")
        if not auth_token:
            raise GalaxyAuthError("home-pile token exchange rejected")

        jwt_data = await self._haohan_post(
            HAOHAN_JWT_PATH,
            {"token": auth_token, "sourceTypeKey": HAOHAN_SOURCE_TYPE_KEY},
            auth=False,
        )
        authorization = (jwt_data or {}).get("authorization")
        ctoken = (jwt_data or {}).get("ctoken")
        if not authorization or not ctoken:
            raise GalaxyAuthError("home-pile JWT exchange rejected")
        self._h5_authorization = str(authorization)
        self._h5_ctoken = str(ctoken)
        self._h5_expires_at = _jwt_expires_at(self._h5_authorization)

    async def _haohan_post(
        self,
        path: str,
        body: dict[str, Any],
        *,
        auth: bool = True,
        empty_codes: tuple[str, ...] = (),
    ) -> Any:
        if auth:
            await self.async_ensure_h5_auth()
        headers, raw = h5_signed_request(
            path=path,
            body_data=body,
            authorization=self._h5_authorization if auth else None,
            ctoken=self._h5_ctoken if auth else None,
            device_code=self._h5_device_code,
        )
        payload = await self._request("POST", f"{HAOHAN_API_BASE}{path}", headers=headers, body=raw)
        code = str(payload.get("code"))
        if code == "0":
            return payload.get("data")
        if code in empty_codes:
            return None
        message = str(payload.get("message") or code)
        auth_message = "登录" in message or "token" in message.lower()
        if code == "401" or (code == "403" and auth_message):
            raise GalaxyAuthError(f"{path}: {message}")
        raise GalaxyApiError(f"{path}: {message}", code=code)

    async def async_h5_equipments(self) -> list[dict[str, Any]]:
        data = await self._haohan_post(
            HAOHAN_EQUIPMENTS_PATH, {"sourceTypeKey": HAOHAN_SOURCE_TYPE_KEY}
        )
        items = data.get("resultList") if isinstance(data, dict) else data
        result = _as_list(items)
        for item in result:
            equipment = item.get("equipmentId")
            provider = item.get("providerNo")
            if equipment and provider:
                self._h5_providers[str(equipment)] = str(provider)
        return result

    async def _h5_provider(self, equipment_id: str) -> str:
        if equipment_id not in self._h5_providers:
            await self.async_h5_equipments()
        provider = self._h5_providers.get(equipment_id)
        if not provider:
            raise GalaxyApiError(f"equipment {equipment_id} is not in this account")
        return provider

    async def async_h5_equipment_info(self, equipment_id: str) -> dict[str, Any]:
        provider = await self._h5_provider(equipment_id)
        data = await self._haohan_post(
            HAOHAN_EQUIPMENT_INFO_PATH,
            {"providerNo": provider, "equipmentId": equipment_id},
        )
        return data if isinstance(data, dict) else {}

    async def async_h5_equipment_config(self, equipment_id: str) -> dict[str, Any]:
        provider = await self._h5_provider(equipment_id)
        data = await self._haohan_post(
            HAOHAN_EQUIPMENT_CONFIG_PATH,
            {
                "sourceTypeKey": HAOHAN_SOURCE_TYPE_KEY,
                "providerNo": provider,
                "equipmentId": equipment_id,
            },
        )
        return data if isinstance(data, dict) else {}

    async def async_h5_booking(self, equipment_id: str) -> dict[str, Any] | None:
        provider = await self._h5_provider(equipment_id)
        data = await self._haohan_post(
            HAOHAN_BOOK_GET_PATH,
            {"providerNo": provider, "equipmentId": equipment_id},
            empty_codes=("1200",),
        )
        return data if isinstance(data, dict) else None

    async def async_h5_set_booking(
        self,
        equipment_id: str,
        *,
        enabled: bool,
        start_time: str,
        end_time: str,
    ) -> None:
        provider = await self._h5_provider(equipment_id)
        await self._haohan_post(
            HAOHAN_BOOK_SET_PATH,
            {
                "providerNo": provider,
                "equipmentId": equipment_id,
                "status": 1 if enabled else 0,
                "startTime": start_time,
                "endTime": end_time,
            },
        )

    async def async_h5_vins(self, equipment_id: str) -> dict[str, Any]:
        provider = await self._h5_provider(equipment_id)
        data = await self._haohan_post(
            HAOHAN_VINS_PATH,
            {"providerNo": provider, "equipmentId": equipment_id},
        )
        return data if isinstance(data, dict) else {}

    async def async_h5_set_pnc(self, equipment_id: str, enabled: bool) -> None:
        provider = await self._h5_provider(equipment_id)
        await self._haohan_post(
            HAOHAN_PNC_OPEN_PATH if enabled else HAOHAN_PNC_CLOSE_PATH,
            {"providerNo": provider, "equipmentId": equipment_id},
        )

    async def async_h5_bind_vin(
        self, equipment_id: str, vin: str, car_name: str = ""
    ) -> None:
        provider = await self._h5_provider(equipment_id)
        await self._haohan_post(
            HAOHAN_VIN_BIND_PATH,
            {
                "providerNo": provider,
                "equipmentId": equipment_id,
                "vin": vin,
                "carName": car_name,
            },
        )

    async def async_h5_activate_vin(self, equipment_id: str, vin: str) -> None:
        provider = await self._h5_provider(equipment_id)
        await self._haohan_post(
            HAOHAN_VIN_ACTIVE_PATH,
            {"providerNo": provider, "equipmentId": equipment_id, "vin": vin},
        )

    async def async_h5_unbind_vin(self, equipment_id: str, vin: str) -> None:
        provider = await self._h5_provider(equipment_id)
        await self._haohan_post(
            HAOHAN_VIN_UNBIND_PATH,
            {"providerNo": provider, "equipmentId": equipment_id, "vin": vin},
        )

    async def async_h5_charge_status(self, equipment_id: str) -> dict[str, Any] | None:
        provider = await self._h5_provider(equipment_id)
        data = await self._haohan_post(
            HAOHAN_CHARGE_STATUS_PATH,
            {"providerNo": provider, "equipmentId": equipment_id},
            empty_codes=("1200",),
        )
        return data if isinstance(data, dict) else None

    async def async_h5_discharge_orders(
        self, equipment_id: str, *, page: int = 1, page_size: int = 10
    ) -> list[dict[str, Any]]:
        provider = await self._h5_provider(equipment_id)
        data = await self._haohan_post(
            HAOHAN_DISCHARGE_ORDERS_PATH,
            {
                "providerNo": provider,
                "equipmentId": equipment_id,
                "pageNum": page,
                "pageSize": page_size,
            },
        )
        items = data.get("resultList") if isinstance(data, dict) else data
        return _as_list(items)

    async def async_h5_start_discharge(self, equipment_id: str) -> None:
        provider = await self._h5_provider(equipment_id)
        await self._haohan_post(
            HAOHAN_DISCHARGE_START_PATH,
            {"providerNo": provider, "equipmentId": equipment_id},
        )

    async def async_h5_stop_discharge(self, equipment_id: str) -> None:
        provider = await self._h5_provider(equipment_id)
        await self._haohan_post(
            HAOHAN_DISCHARGE_STOP_PATH,
            {"providerNo": provider, "equipmentId": equipment_id},
        )

    async def async_refresh_recharge_token(self) -> None:
        """Exchange an OAuth code for a recharge module token."""
        code = await self.async_fetch_oauth_code()
        path = f"{RECHARGE_AUTH_TOKEN_PATH}?{urlencode({'code': code})}"
        headers = self._recharge_headers(method="GET", path=path, body=b"", token=None)
        payload = await self._request("GET", f"{RECHARGE_API_BASE}{path}", headers=headers)

        data = _as_list(payload.get("data"))
        item = data[0] if data else {}
        auth_token = item.get("authToken") or item.get("token")
        if not _recharge_success(payload.get("code")) or not auth_token:
            raise GalaxyAuthError("recharge token exchange rejected")

        self._recharge_token = str(auth_token)
        expires_at = _first_int(item.get("expireAt"))
        self._recharge_expires_at = (
            float(expires_at) if expires_at and expires_at > 1_000_000_000 else time.time() + 1799
        )

    async def async_fetch_user_id(self) -> str:
        """Read the recharge module user id."""
        path = RECHARGE_USERINFO_PATH
        headers = self._recharge_headers(method="GET", path=path, body=b"")
        payload = await self._request("GET", f"{RECHARGE_API_BASE}{path}", headers=headers)
        data = _as_list(payload.get("data"))
        item = data[0] if data else {}
        user_id = item.get("userId") or item.get("id")
        if not _recharge_success(payload.get("code")) or user_id in (None, ""):
            raise GalaxyAuthError("recharge user info rejected")
        self._user_id = str(user_id)
        return self._user_id

    async def async_ensure_auth(self, *, force: bool = False) -> None:
        """Make sure a usable user token, recharge token and user id exist."""
        now = time.monotonic()
        user_stale = force or not self._user_token or (
            now - self._user_token_at > USER_TOKEN_REFRESH_SECONDS
        )
        if user_stale:
            await self.async_refresh_user_token()

        recharge_stale = (
            force
            or not self._recharge_token
            or time.time() > self._recharge_expires_at - RECHARGE_TOKEN_REFRESH_MARGIN
        )
        if recharge_stale:
            await self.async_refresh_recharge_token()
            # A new recharge token may belong to a fresh session.
            self._user_id = None

        if not self._user_id:
            await self.async_fetch_user_id()

    # -- recharge requests ----------------------------------------------
    def _recharge_headers(
        self, *, method: str, path: str, body: bytes, token: str | None | object = _UNSET
    ) -> dict[str, str]:
        headers = self._gateway_headers(
            method=method,
            path=path,
            body=body,
            app_key=RECHARGE_APP_KEY,
            app_secret=RECHARGE_APP_SECRET,
            token=self._recharge_token if token is _UNSET else token,
            content_type=(
                "application/json; charset=UTF-8" if body else "application/x-www-form-urlencoded; charset=utf-8"
            ),
        )
        headers["channelid"] = RECHARGE_CHANNEL_ID
        headers.setdefault("token", self._recharge_token or "")
        return headers

    async def _async_recharge_post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        raw = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        headers = self._recharge_headers(method="POST", path=path, body=raw)
        return await self._request("POST", f"{RECHARGE_API_BASE}{path}", headers=headers, body=raw)

    async def _with_auth_retry(self, func, *args, **kwargs):
        try:
            return await func(*args, **kwargs)
        except GalaxyAuthError:
            await self.async_ensure_auth(force=True)
            return await func(*args, **kwargs)

    async def async_get_piles(self) -> list[dict[str, Any]]:
        """Return the piles bound to the account."""
        if not self._user_id:
            await self.async_ensure_auth()

        async def _call() -> list[dict[str, Any]]:
            payload = await self._async_recharge_post(PILE_LIST_PATH, {"userId": self._user_id})
            if not _recharge_success(payload.get("code")):
                _raise_recharge_error(payload, "pile list rejected")
            return _as_list(payload.get("data"))

        return await self._with_auth_retry(_call)

    async def async_get_pile_detail(self, pilings_code: str) -> dict[str, Any]:
        """Return the latest detail block for one pile."""
        payload = await self._with_auth_retry(
            self._async_recharge_post, PILE_DETAIL_PATH, {"pilingsCode": pilings_code}
        )
        if not _recharge_success(payload.get("code")):
            _raise_recharge_error(payload, "pile detail rejected")
        data = _as_list(payload.get("data"))
        return data[0] if data else {}

    async def async_get_charging_data(self, equipment_id: str) -> dict[str, Any]:
        """Return live charging measurements for one pile."""
        payload = await self._with_auth_retry(
            self._async_recharge_post, CHARGING_DATA_PATH, {"equipmentId": equipment_id}
        )
        if not _recharge_success(payload.get("code")):
            _raise_recharge_error(payload, "charging data rejected")
        model = payload.get("model")
        if not isinstance(model, dict):
            model = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        return model if isinstance(model, dict) else {}

    async def async_charge_action(self, pilings_code: str, action: str) -> dict[str, Any]:
        """Run the pre-check and then start or stop a charging session."""
        if not self._recharge_token or time.time() > self._recharge_expires_at:
            await self.async_ensure_auth()

        body = {"type": action, "pilingsCode": pilings_code}
        precheck = await self._with_auth_retry(self._async_recharge_post, CHARGE_PRECHECK_PATH, body)
        model = precheck.get("model")
        if not isinstance(model, dict):
            model = precheck.get("data") if isinstance(precheck.get("data"), dict) else {}
        if not _recharge_success(precheck.get("code")):
            _raise_recharge_error(precheck, "pre-check rejected")
        # `model.code` is the business result of the pre-check ("0" is success).
        if str(model.get("code", "0")) not in ("0", "success", "SUCCESS"):
            raise GalaxyApiError(
                f"pre-check failed: {model.get('msg') or model.get('code')}",
                code=model.get("code"),
            )

        start_body = {
            "type": action,
            "pilingsCode": pilings_code,
            "reqId": model.get("reqId", ""),
        }
        result = await self._with_auth_retry(self._async_recharge_post, CHARGE_START_PATH, start_body)
        if not _recharge_success(result.get("code")):
            _raise_recharge_error(result, "charge command rejected")
        model = result.get("model")
        if not isinstance(model, dict):
            model = result.get("data")
        return model if isinstance(model, dict) else {}

    async def async_start_charge(self, pilings_code: str) -> dict[str, Any]:
        return await self.async_charge_action(pilings_code, CHARGE_ACTION_START)

    async def async_stop_charge(self, pilings_code: str) -> dict[str, Any]:
        return await self.async_charge_action(pilings_code, CHARGE_ACTION_STOP)
