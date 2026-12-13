"""Data coordinator for Geely Galaxy charging piles."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import GalaxyChargingApi
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN, STATUS_CHARGING
from .exceptions import GalaxyApiError, GalaxyAuthError, GalaxyConnectionError
from .models import Pile

_LOGGER = logging.getLogger(__name__)


class GalaxyChargingCoordinator(DataUpdateCoordinator[dict[str, Pile]]):
    """Poll pile list, pile detail and live charging data."""

    def __init__(self, hass: HomeAssistant, client: GalaxyChargingApi, entry: ConfigEntry) -> None:
        scan_interval = entry.options.get("scan_interval", DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} ({entry.title})",
            update_interval=timedelta(seconds=int(scan_interval)),
        )
        self.client = client

    async def _async_update_data(self) -> dict[str, Pile]:
        try:
            await self.client.async_ensure_auth()
            items = await self.client.async_get_piles()
        except GalaxyAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (GalaxyApiError, GalaxyConnectionError) as err:
            raise UpdateFailed(str(err)) from err

        piles: dict[str, Pile] = {}
        for item in items:
            pile = Pile.from_list_item(item, self.client.user_id)
            if not pile.code:
                continue
            piles[pile.code] = pile

        for pile in piles.values():
            try:
                detail = await self.client.async_get_pile_detail(pile.code)
                pile.apply_detail(detail)
            except GalaxyAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except (GalaxyApiError, GalaxyConnectionError) as err:
                pile.errors.append(f"detail: {err}")
                _LOGGER.debug("Detail request failed for pile %s: %s", pile.code, err)

            if pile.status is None:
                continue

            # Live measurements are only meaningful while a session is running.
            if pile.status != STATUS_CHARGING:
                continue
            try:
                charging = await self.client.async_get_charging_data(pile.code)
                pile.apply_charging(charging)
            except GalaxyAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except (GalaxyApiError, GalaxyConnectionError) as err:
                pile.errors.append(f"charging: {err}")
                _LOGGER.debug("Charging data request failed for pile %s: %s", pile.code, err)

        return piles
