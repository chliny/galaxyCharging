"""Time entities for the scheduled charging window."""

from __future__ import annotations

from datetime import time
from typing import Any

from homeassistant.components.time import TimeEntity, TimeEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DEFAULT_BOOKING_END, DEFAULT_BOOKING_START, DOMAIN
from .coordinator import GalaxyChargingCoordinator
from .entity import GalaxyPileEntity
from .exceptions import GalaxyChargingError

TIMES: tuple[TimeEntityDescription, ...] = (
    TimeEntityDescription(
        key="booking_start",
        translation_key="booking_start",
        icon="mdi:clock-start",
    ),
    TimeEntityDescription(
        key="booking_end",
        translation_key="booking_end",
        icon="mdi:clock-end",
    ),
)


def _parse_time(value: Any) -> time | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return time.fromisoformat(value)
    except ValueError:
        return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: GalaxyChargingCoordinator = hass.data[DOMAIN][entry.entry_id]

    def _entities(codes: list[str]):
        return [
            GalaxyPileTime(coordinator, code, description)
            for code in codes
            for description in TIMES
        ]

    known = set(coordinator.data)
    async_add_entities(_entities(list(known)))

    def _add_new() -> None:
        new = [code for code in coordinator.data if code not in known]
        if new:
            known.update(new)
            async_add_entities(_entities(new))

    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class GalaxyPileTime(GalaxyPileEntity, TimeEntity):
    """Start or end of the scheduled charging window."""

    entity_description: TimeEntityDescription

    def __init__(
        self,
        coordinator: GalaxyChargingCoordinator,
        pile_code: str,
        description: TimeEntityDescription,
    ) -> None:
        super().__init__(coordinator, pile_code, description.key, "time")
        self.entity_description = description
        self._attr_translation_key = description.translation_key

    @property
    def native_value(self) -> time | None:
        pile = self.pile
        if pile is None:
            return None
        value = (
            pile.booking_start
            if self.entity_description.key == "booking_start"
            else pile.booking_end
        )
        return _parse_time(value)

    async def async_set_value(self, value: time) -> None:
        pile = self.pile
        if pile is None:
            raise HomeAssistantError("充电桩数据不可用")
        start = (
            value.strftime("%H:%M")
            if self.entity_description.key == "booking_start"
            else (pile.booking_start or DEFAULT_BOOKING_START)
        )
        end = (
            value.strftime("%H:%M")
            if self.entity_description.key == "booking_end"
            else (pile.booking_end or DEFAULT_BOOKING_END)
        )
        try:
            await self.coordinator.client.async_h5_set_booking(
                self._pile_code,
                enabled=pile.booking_enabled or pile.booking is None,
                start_time=start,
                end_time=end,
            )
        except GalaxyChargingError as err:
            raise HomeAssistantError(str(err)) from err
        await self.coordinator.async_request_refresh()
