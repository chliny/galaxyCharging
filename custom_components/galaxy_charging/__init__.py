"""Set up the Geely Galaxy home charging pile integration."""

from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import GalaxyChargingApi
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN
from .coordinator import GalaxyChargingCoordinator
from .exceptions import GalaxyChargingError

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SWITCH,
    Platform.TIME,
]

VIN_SCHEMA = vol.Schema(
    {
        vol.Required("equipment_id"): cv.string,
        vol.Required("vin"): cv.string,
        vol.Optional("car_name", default=""): cv.string,
    }
)


def _find_coordinator(
    hass: HomeAssistant, equipment_id: str
) -> GalaxyChargingCoordinator | None:
    for value in hass.data.get(DOMAIN, {}).values():
        if isinstance(value, GalaxyChargingCoordinator) and equipment_id in value.data:
            return value
    return None


async def _async_handle_vin_command(
    hass: HomeAssistant, call: ServiceCall, action: str
) -> None:
    equipment_id = call.data["equipment_id"]
    coordinator = _find_coordinator(hass, equipment_id)
    if coordinator is None:
        raise HomeAssistantError(f"未知充电桩: {equipment_id}")
    try:
        if action == "bind":
            await coordinator.client.async_h5_bind_vin(
                equipment_id, call.data["vin"], call.data.get("car_name", "")
            )
        elif action == "activate":
            await coordinator.client.async_h5_activate_vin(
                equipment_id, call.data["vin"]
            )
        else:
            await coordinator.client.async_h5_unbind_vin(
                equipment_id, call.data["vin"]
            )
    except GalaxyChargingError as err:
        raise HomeAssistantError(str(err)) from err
    await coordinator.async_request_refresh()


def _async_register_services(hass: HomeAssistant) -> None:
    store = hass.data.setdefault(DOMAIN, {})
    if store.get("services_registered"):
        return
    async def _bind_vin(call: ServiceCall) -> None:
        await _async_handle_vin_command(hass, call, "bind")

    async def _activate_vin(call: ServiceCall) -> None:
        await _async_handle_vin_command(hass, call, "activate")

    async def _unbind_vin(call: ServiceCall) -> None:
        await _async_handle_vin_command(hass, call, "unbind")

    for name, handler in (
        ("bind_vin", _bind_vin),
        ("activate_vin", _activate_vin),
        ("unbind_vin", _unbind_vin),
    ):
        hass.services.async_register(
            DOMAIN, name, handler, schema=VIN_SCHEMA
        )
    store["services_registered"] = True


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register the one-time captcha HTTP views."""
    from .captcha import async_register_views

    async_register_views(hass)
    _async_register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up one account."""
    session = async_get_clientsession(hass)

    async def _persist_refresh_token(new_token: str) -> None:
        # The refresh token is rotated by the cloud; keep the entry in sync
        # without ever logging it.
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, "refresh_token": new_token}
        )

    client = GalaxyChargingApi(
        session,
        refresh_token=entry.data["refresh_token"],
        device_sn=entry.data["device_sn"],
        gl_user_id=entry.data.get("gl_user_id"),
        tokens_updated_callback=_persist_refresh_token,
    )
    coordinator = GalaxyChargingCoordinator(hass, client, entry)
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload one account."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unloaded


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload only when the polling options changed.

    Persisting a rotated refresh token also updates the entry data and fires
    this listener; that must not trigger a reload loop.
    """
    coordinator: GalaxyChargingCoordinator | None = hass.data.get(DOMAIN, {}).get(
        entry.entry_id
    )
    configured = int(entry.options.get("scan_interval", DEFAULT_SCAN_INTERVAL))
    if coordinator is not None and coordinator.update_interval is not None:
        if int(coordinator.update_interval.total_seconds()) == configured:
            return
    await hass.config_entries.async_reload(entry.entry_id)
