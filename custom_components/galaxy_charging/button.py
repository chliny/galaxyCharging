"""Buttons that start and stop a charging session."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import GalaxyChargingCoordinator
from .entity import GalaxyPileEntity
from .exceptions import GalaxyChargingError

_LOGGER = logging.getLogger(__name__)

# Give the cloud a moment to reflect the new session state before refreshing.
_REFRESH_DELAY = 3


@dataclass(frozen=True, kw_only=True)
class GalaxyButtonDescription(ButtonEntityDescription):
    """Button description with the action it performs."""

    action: str


BUTTONS: tuple[GalaxyButtonDescription, ...] = (
    GalaxyButtonDescription(
        key="start_charge",
        translation_key="start_charge",
        icon="mdi:play-circle-outline",
        action="start",
    ),
    GalaxyButtonDescription(
        key="stop_charge",
        translation_key="stop_charge",
        icon="mdi:stop-circle-outline",
        action="stop",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: GalaxyChargingCoordinator = hass.data[DOMAIN][entry.entry_id]

    def _entities(codes: list[str]):
        return [
            GalaxyPileButton(coordinator, code, description)
            for code in codes
            for description in BUTTONS
        ]

    known = set(coordinator.data)
    async_add_entities(_entities(list(known)))

    def _add_new() -> None:
        new = [code for code in coordinator.data if code not in known]
        if new:
            known.update(new)
            async_add_entities(_entities(new))

    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class GalaxyPileButton(GalaxyPileEntity, ButtonEntity):
    """Start or stop charging on one pile."""

    entity_description: GalaxyButtonDescription

    def __init__(
        self,
        coordinator: GalaxyChargingCoordinator,
        pile_code: str,
        description: GalaxyButtonDescription,
    ) -> None:
        super().__init__(coordinator, pile_code, description.key, "button")
        self.entity_description = description
        self._attr_translation_key = description.translation_key

    async def async_press(self) -> None:
        try:
            if self.entity_description.action == "start":
                await self.coordinator.client.async_start_charge(self._pile_code)
            else:
                await self.coordinator.client.async_stop_charge(self._pile_code)
        except GalaxyChargingError as err:
            raise HomeAssistantError(str(err)) from err

        await asyncio.sleep(_REFRESH_DELAY)
        await self.coordinator.async_request_refresh()
