"""HTTP views that render and complete the GeeTest slider challenge."""

from __future__ import annotations

import logging
from functools import partial
from pathlib import Path

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
_HTML = Path(__file__).with_name("captcha.html")


def async_register_views(hass: HomeAssistant) -> None:
    """Register the captcha views once, even before the entry is set up."""
    store = hass.data.setdefault(DOMAIN, {})
    if store.get("captcha_views_registered"):
        return
    for view in VIEWS:
        hass.http.register_view(view)
    store["captcha_views_registered"] = True


def _expected_token(hass: HomeAssistant, flow_id: str | None) -> str | None:
    """Return the token stored for a running flow, if any."""
    if not flow_id:
        return None
    return hass.data.get(DOMAIN, {}).get("captcha_tokens", {}).get(flow_id)


class GalaxyCaptchaView(HomeAssistantView):
    """Serve the GeeTest page (same HTML as the official middle page)."""

    url = "/api/galaxy_charging/captcha"
    name = "api:galaxy_charging:captcha"
    # The page is opened by the browser from an external step, which cannot
    # send the access token.  A per-flow token protects the URL instead.
    requires_auth = False

    async def get(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        flow_id = request.query.get("flow_id")
        token = request.query.get("token")
        expected = _expected_token(hass, flow_id)
        if not flow_id or not token or token != expected:
            return web.Response(status=403, text="invalid token")
        text = await hass.async_add_executor_job(
            partial(_HTML.read_text, encoding="utf-8")
        )
        return web.Response(text=text, content_type="text/html")


class GalaxyCaptchaResultView(HomeAssistantView):
    """Receive the solved challenge and resume the config flow."""

    url = "/api/galaxy_charging/captcha_result"
    name = "api:galaxy_charging:captcha_result"
    # Submitted by the captcha page, which cannot send the access token.
    requires_auth = False

    async def post(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        try:
            data = await request.json()
        except ValueError:
            return web.json_response({"ok": False, "error": "invalid json"}, status=400)
        if not isinstance(data, dict):
            return web.json_response({"ok": False, "error": "invalid json"}, status=400)

        flow_id = data.get("flow_id")
        token = data.get("token")
        if not isinstance(flow_id, str) or not isinstance(token, str):
            return web.json_response({"ok": False, "error": "invalid token"}, status=403)
        expected = _expected_token(hass, flow_id)
        if not flow_id or not token or token != expected:
            return web.json_response({"ok": False, "error": "invalid token"}, status=403)

        user_input = {
            "token": token,
            "lot_number": data.get("lot_number"),
            "captcha_output": data.get("captcha_output"),
            "pass_token": data.get("pass_token"),
            "gen_time": data.get("gen_time"),
        }
        try:
            await hass.config_entries.flow.async_configure(
                flow_id, user_input=user_input
            )
        except Exception as err:  # noqa: BLE001 - surface a useful browser message
            _LOGGER.exception("Captcha flow resume failed: %s", err)
            return web.json_response({"ok": False, "error": str(err)}, status=500)
        hass.data[DOMAIN]["captcha_tokens"].pop(flow_id, None)
        return web.json_response({"ok": True})


VIEWS = (GalaxyCaptchaView(), GalaxyCaptchaResultView())
