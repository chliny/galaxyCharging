"""Binary sensors for Geely Galaxy charging piles."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import GalaxyChargingCoordinator
from .entity import GalaxyPileEntity
from .models import Pile

BINARY_SENSORS: tuple[BinarySensorEntityDescription, ...] = (
    BinarySensorEntityDescription(
        key="online",
        translation_key="online",
        icon="mdi:cloud-check",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
    ),
    BinarySensorEntityDescription(
        key="charging",
        translation_key="charging",
        icon="mdi:ev-plug-type2",
        device_class=BinarySensorDeviceClass.RUNNING,
    ),
)


def _state(pile: Pile, key: str) -> bool | None:
    if key == "online":
        return pile.online
    if key == "charging":
        return pile.is_charging
    return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: GalaxyChargingCoordinator = hass.data[DOMAIN][entry.entry_id]

    def _entities(codes: list[str]):
        return [
            GalaxyPileBinarySensor(coordinator, code, description)
            for code in codes
            for description in BINARY_SENSORS
        ]

    known = set(coordinator.data)
    async_add_entities(_entities(list(known)))

    def _add_new() -> None:
        new = [code for code in coordinator.data if code not in known]
        if new:
            known.update(new)
            async_add_entities(_entities(new))

    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class GalaxyPileBinarySensor(GalaxyPileEntity, BinarySensorEntity):
    """Online / charging flag of one pile."""

    entity_description: BinarySensorEntityDescription

    def __init__(
        self,
        coordinator: GalaxyChargingCoordinator,
        pile_code: str,
        description: BinarySensorEntityDescription,
    ) -> None:
        super().__init__(coordinator, pile_code, description.key, "binary_sensor")
        self.entity_description = description
        self._attr_translation_key = description.translation_key

    @property
    def is_on(self) -> bool | None:
        pile = self.pile
        if pile is None:
            return None
        return _state(pile, self.entity_description.key)
