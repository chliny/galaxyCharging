"""Config and options flow for Geely Galaxy charging piles."""

from __future__ import annotations

import json
import logging
import secrets
import uuid
from typing import Any
from urllib.parse import urlencode

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .api import GalaxyChargingApi
from .captcha import async_register_views
from .const import (
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .exceptions import (
    GalaxyApiError,
    GalaxyAuthError,
    GalaxyCaptchaRequired,
    GalaxyConnectionError,
)

_LOGGER = logging.getLogger(__name__)

MOBILE_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.TEL)
)
PASSWORD_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)
TEXT_SELECTOR = selector.TextSelector()

SMS_SCHEMA = vol.Schema({vol.Required("mobile"): MOBILE_SELECTOR})
SMS_CODE_SCHEMA = vol.Schema({vol.Required("verification_code"): TEXT_SELECTOR})
PASSWORD_SCHEMA = vol.Schema(
    {
        vol.Required("mobile"): MOBILE_SELECTOR,
        vol.Required("password"): PASSWORD_SELECTOR,
    }
)


async def _validate(
    hass, data: dict[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run the full read-only authentication chain once."""
    client = GalaxyChargingApi(
        async_get_clientsession(hass),
        refresh_token=data["refresh_token"],
        device_sn=data["device_sn"],
        gl_user_id=data.get("gl_user_id"),
    )
    await client.async_ensure_auth()
    piles = await client.async_get_piles()
    result = {**data, "refresh_token": client.refresh_token}
    if client.gl_user_id:
        result["gl_user_id"] = client.gl_user_id
    return piles, result


class GalaxyChargingConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the initial setup and re-authentication."""

    VERSION = 1

    def __init__(self) -> None:
        self._sms_mobile: str | None = None
        self._device_sn = uuid.uuid4().hex
        self._pending: dict[str, Any] | None = None
        self._captcha_token: str | None = None
        self._captcha_url: str | None = None
        self._captcha_input: dict[str, Any] | None = None
        self._reauth_entry: config_entries.ConfigEntry | None = None
        self._client: GalaxyChargingApi | None = None

    # -- helpers --------------------------------------------------------
    async def _api(self) -> GalaxyChargingApi:
        if self._client is None:
            self._client = GalaxyChargingApi(
                async_get_clientsession(self.hass),
                refresh_token="",
                device_sn=self._device_sn,
            )
        return self._client

    async def _start_captcha(self) -> ConfigFlowResult:
        # The view is needed before the entry exists, so it cannot rely on
        # async_setup(); registering here is idempotent.
        async_register_views(self.hass)
        client = await self._api()
        config = await client.async_get_security_config()
        self._captcha_token = secrets.token_urlsafe(16)
        self.hass.data.setdefault(DOMAIN, {}).setdefault("captcha_tokens", {})[
            self.flow_id
        ] = self._captcha_token
        try:
            base = get_url(self.hass)
        except NoURLAvailableError:
            return self.async_abort(reason="no_ha_url")
        data = {
            "displayArea": "center",
            "protocol": "https://",
            "captchaId": config.get("captchaId"),
            "challenge": str(uuid.uuid4()),
            "debug": False,
            "language": "zh-cn",
            "apiServers": [config.get("apiServer")],
            "staticServers": [config.get("staticServer")],
            "timeout": 5000,
            "clientVersion": "1.8.9",
            "clientType": "android",
            "mask": {"outside": True},
            "mi": {
                "geeid": {
                    "bd": "$unknown",
                    "d": "$unknown",
                    "e": "$unknown",
                    "fp": uuid.uuid4().hex.upper(),
                    "ts": str(int(__import__("time").time() * 1000)),
                    "ver": "1.0.0",
                    "client_type": "android",
                },
                "packageName": "com.geelygalaxy.customer",
                "displayName": "吉利银河",
                "appVer": "2.0.0",
                "build": "200000118",
                "clientVersion": "1.8.9",
            },
            "displayMode": 1,
        }
        self._captcha_url = (
            f"{base}/api/galaxy_charging/captcha?"
            + urlencode(
                {
                    "data": json.dumps(data, separators=(",", ":")),
                    "flow_id": self.flow_id,
                    "token": self._captcha_token,
                }
            )
        )
        return self.async_external_step(step_id="captcha", url=self._captcha_url)

    async def _finish(self, tokens: dict[str, Any]) -> ConfigFlowResult:
        refresh_token = tokens.get("refresh_token")
        if not refresh_token:
            return self.async_abort(reason="login_no_token")
        data = {
            "refresh_token": str(refresh_token),
            "device_sn": str(tokens.get("device_sn") or self._device_sn),
        }
        gl_user_id = self._client.gl_user_id if self._client is not None else None
        if not gl_user_id and self._reauth_entry is not None:
            gl_user_id = self._reauth_entry.data.get("gl_user_id")
        if gl_user_id:
            data["gl_user_id"] = gl_user_id
        try:
            piles, data = await _validate(self.hass, data)
        except GalaxyAuthError:
            return self.async_abort(reason="login_not_authorized")
        except (GalaxyConnectionError, GalaxyApiError):
            piles, data = [], data

        if self._reauth_entry is not None:
            self.hass.config_entries.async_update_entry(self._reauth_entry, data=data)
            await self.hass.config_entries.async_reload(self._reauth_entry.entry_id)
            return self.async_abort(reason="reauth_successful")

        await self.async_set_unique_id(data["device_sn"])
        self._abort_if_unique_id_configured()
        title = "吉利银河充电桩"
        if piles and isinstance(piles[0].get("name"), str) and piles[0]["name"]:
            title = f"吉利银河 · {piles[0]['name']}"
        return self.async_create_entry(title=title, data=data)

    def _error_form(self, error: str) -> ConfigFlowResult:
        form = (self._pending or {}).get("form", "sms")
        schema = PASSWORD_SCHEMA if form == "password" else (
            SMS_CODE_SCHEMA if form == "sms_code" else SMS_SCHEMA
        )
        return self.async_show_form(
            step_id=form,
            data_schema=schema,
            errors={"base": error},
            description_placeholders={"mobile": self._sms_mobile or ""},
        )

    async def _captcha_or_finish(self, coro) -> ConfigFlowResult:
        try:
            tokens = await coro
        except GalaxyCaptchaRequired:
            return await self._start_captcha()
        except GalaxyAuthError:
            return self._error_form("invalid_auth")
        except GalaxyConnectionError:
            return self._error_form("cannot_connect")
        except GalaxyApiError:
            return self._error_form("unknown")
        return await self._finish(tokens)

    # -- menu -----------------------------------------------------------
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["sms", "password"])

    # -- SMS ------------------------------------------------------------
    async def async_step_sms(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="sms", data_schema=SMS_SCHEMA)

        mobile = user_input["mobile"].strip()
        if not mobile:
            return self.async_show_form(
                step_id="sms", data_schema=SMS_SCHEMA, errors={"base": "invalid_input"}
            )

        self._pending = {"form": "sms", "kind": "sms_send", "mobile": mobile}
        return await self._start_captcha()

    async def async_step_sms_code(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if self._sms_mobile is None:
            return await self.async_step_sms()
        if user_input is None:
            return self.async_show_form(
                step_id="sms_code",
                data_schema=SMS_CODE_SCHEMA,
                description_placeholders={"mobile": self._sms_mobile},
            )
        code = user_input["verification_code"].strip()
        if not code:
            return self.async_show_form(
                step_id="sms_code",
                data_schema=SMS_CODE_SCHEMA,
                errors={"base": "invalid_input"},
                description_placeholders={"mobile": self._sms_mobile},
            )
        client = await self._api()
        self._pending = {
            "form": "sms_code",
            "kind": "sms_login",
            "mobile": self._sms_mobile,
            "code": code,
        }
        return await self._captcha_or_finish(
            client.async_login_sms(self._sms_mobile, code, self._device_sn)
        )

    # -- password -------------------------------------------------------
    async def async_step_password(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="password", data_schema=PASSWORD_SCHEMA)
        mobile = user_input["mobile"].strip()
        password = user_input["password"]
        if not mobile or not password:
            return self.async_show_form(
                step_id="password",
                data_schema=PASSWORD_SCHEMA,
                errors={"base": "invalid_input"},
            )
        self._pending = {
            "form": "password",
            "kind": "password",
            "mobile": mobile,
            "password": password,
        }
        return await self._start_captcha()

    # -- captcha --------------------------------------------------------
    async def async_step_captcha(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is None:
            if not self._captcha_url:
                return self.async_abort(reason="captcha_failed")
            return self.async_external_step(step_id="captcha", url=self._captcha_url)

        self._captcha_input = user_input
        return self.async_external_step_done(next_step_id="captcha_finish")

    async def async_step_captcha_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        captcha_input = self._captcha_input
        self._captcha_input = None
        if (
            not captcha_input
            or captcha_input.get("token") != self._captcha_token
            or self._pending is None
        ):
            return self.async_abort(reason="captcha_failed")
        client = await self._api()
        try:
            certify_id = await client.async_validate_captcha(captcha_input)
        except (GalaxyAuthError, GalaxyApiError, GalaxyConnectionError) as err:
            _LOGGER.debug("Captcha validation failed: %s", err)
            return self.async_abort(reason="captcha_failed")

        pending = self._pending
        if pending["kind"] == "sms_send":
            try:
                await client.async_send_login_sms(
                    pending["mobile"], certify_id, self._device_sn
                )
            except (GalaxyAuthError, GalaxyApiError, GalaxyConnectionError) as err:
                _LOGGER.debug("SMS send after captcha failed: %s", err)
                return self.async_abort(reason="captcha_failed")
            self._sms_mobile = pending["mobile"]
            self._pending = None
            return await self.async_step_sms_code()
        if pending["kind"] == "sms_login":
            return await self._captcha_or_finish(
                client.async_login_sms(
                    pending["mobile"], pending["code"], self._device_sn
                )
            )
        return await self._captcha_or_finish(
            client.async_login_password(
                pending["mobile"],
                pending["password"],
                certify_id,
                self._device_sn,
            )
        )

    # -- reauth ---------------------------------------------------------
    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        return await self.async_step_reauth_menu()

    async def async_step_reauth_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="reauth_menu", menu_options=["reauth_sms", "reauth_password"]
        )

    async def async_step_reauth_sms(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self.async_step_sms(user_input)

    async def async_step_reauth_password(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self.async_step_password(user_input)

    @staticmethod
    def async_get_options_flow(config_entry):
        return GalaxyChargingOptionsFlow(config_entry)


class GalaxyChargingOptionsFlow(config_entries.OptionsFlow):
    """Polling interval options."""

    def __init__(self, config_entry=None) -> None:
        self._entry = config_entry

    @property
    def entry(self):
        return self._entry or getattr(self, "config_entry", None)

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self.entry
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        "scan_interval",
                        default=(entry.options if entry else {}).get(
                            "scan_interval", DEFAULT_SCAN_INTERVAL
                        ),
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                    )
                }
            ),
        )
