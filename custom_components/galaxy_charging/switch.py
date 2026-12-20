"""Switches for scheduled charging and plug-and-charge."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DEFAULT_BOOKING_END,
    DEFAULT_BOOKING_START,
    DOMAIN,
)
from .coordinator import GalaxyChargingCoordinator
from .entity import GalaxyPileEntity, entity_identity
from .exceptions import GalaxyChargingError


@dataclass(frozen=True, kw_only=True)
class GalaxySwitchDescription(SwitchEntityDescription):
    """Switch description with an optimistic-state flag."""

    assumed: bool = False


SWITCHES: tuple[GalaxySwitchDescription, ...] = (
    GalaxySwitchDescription(
        key="booking",
        translation_key="booking",
        icon="mdi:calendar-clock",
    ),
    GalaxySwitchDescription(
        key="pnc",
        translation_key="pnc",
        icon="mdi:ev-plug-ccs2",
        assumed=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: GalaxyChargingCoordinator = hass.data[DOMAIN][entry.entry_id]

    def _entities(codes: list[str]):
        entities = []
        for code in codes:
            pile = coordinator.data.get(code)
            for description in SWITCHES:
                if (
                    description.key == "pnc"
                    and pile is not None
                    and pile.h5_info
                    and not pile.pnc_supported
                ):
                    continue
                entities.append(GalaxyPileSwitch(coordinator, code, description))
        return entities

    registry = er.async_get(hass)
    for code, pile in coordinator.data.items():
        if pile.h5_info and not pile.pnc_supported:
            unique_id = entity_identity(code, "pnc")
            entity_id = registry.async_get_entity_id("switch", DOMAIN, unique_id)
            if entity_id is not None:
                registry.async_remove(entity_id)

    known = set(coordinator.data)
    async_add_entities(_entities(list(known)))

    def _add_new() -> None:
        new = [code for code in coordinator.data if code not in known]
        if new:
            known.update(new)
            async_add_entities(_entities(new))

    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class GalaxyPileSwitch(GalaxyPileEntity, SwitchEntity):
    """Scheduled charging or plug-and-charge switch of one pile."""

    entity_description: GalaxySwitchDescription

    def __init__(
        self,
        coordinator: GalaxyChargingCoordinator,
        pile_code: str,
        description: GalaxySwitchDescription,
    ) -> None:
        super().__init__(coordinator, pile_code, description.key, "switch")
        self.entity_description = description
        self._attr_translation_key = description.translation_key

    @property
    def assumed_state(self) -> bool:
        return self.entity_description.assumed

    @property
    def available(self) -> bool:
        pile = self.pile
        if pile is None:
            return False
        if self.entity_description.key == "pnc":
            return pile.pnc_supported
        return True

    @property
    def is_on(self) -> bool | None:
        pile = self.pile
        if pile is None:
            return None
        if self.entity_description.key == "booking":
            return pile.booking_enabled
        return pile.pnc_on

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        base = dict(super().extra_state_attributes or {})
        pile = self.pile
        if pile is None:
            return base or None
        if self.entity_description.key == "pnc":
            base.update(
                {
                    "vin_type": pile.h5_info.get("vinType"),
                    "protocol_type": pile.h5_info.get("protocolType"),
                    "vins": pile.vins.get("equipmentVinList", []),
                }
            )
        return base or None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

    async def _set(self, enabled: bool) -> None:
        pile = self.pile
        if pile is None:
            raise HomeAssistantError("充电桩数据不可用")
        try:
            if self.entity_description.key == "booking":
                await self.coordinator.client.async_h5_set_booking(
                    self._pile_code,
                    enabled=enabled,
                    start_time=pile.booking_start or DEFAULT_BOOKING_START,
                    end_time=pile.booking_end or DEFAULT_BOOKING_END,
                )
            else:
                await self.coordinator.client.async_h5_set_pnc(
                    self._pile_code, enabled
                )
                pile.pnc_on = enabled
        except GalaxyChargingError as err:
            raise HomeAssistantError(str(err)) from err
        await self.coordinator.async_request_refresh()
