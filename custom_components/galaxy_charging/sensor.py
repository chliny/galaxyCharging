"""Sensor entities for Geely Galaxy charging piles."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import redact
from .const import DOMAIN, STATUS_OPTIONS
from .coordinator import GalaxyChargingCoordinator
from .entity import GalaxyPileEntity
from .models import Pile


@dataclass(frozen=True, kw_only=True)
class GalaxySensorDescription(SensorEntityDescription):
    """Sensor description with a pile value getter."""

    value_fn: Callable[[Pile], Any]
    attributes_fn: Callable[[Pile], dict[str, Any]] | None = None


SENSORS: tuple[GalaxySensorDescription, ...] = (
    GalaxySensorDescription(
        key="status",
        translation_key="status",
        icon="mdi:ev-station",
        device_class=SensorDeviceClass.ENUM,
        options=STATUS_OPTIONS,
        value_fn=lambda pile: pile.status_label,
        attributes_fn=lambda pile: {"status_code": pile.status},
    ),
    GalaxySensorDescription(
        key="power",
        translation_key="power",
        icon="mdi:lightning-bolt",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=3,
        value_fn=lambda pile: pile.power_kw,
    ),
    GalaxySensorDescription(
        key="voltage",
        translation_key="voltage",
        icon="mdi:flash",
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda pile: pile.voltage,
    ),
    GalaxySensorDescription(
        key="current",
        translation_key="current",
        icon="mdi:current-ac",
        device_class=SensorDeviceClass.CURRENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda pile: pile.current,
    ),
    GalaxySensorDescription(
        key="session_energy",
        translation_key="session_energy",
        icon="mdi:battery-charging",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda pile: pile.session_energy,
    ),
    GalaxySensorDescription(
        key="session_duration",
        translation_key="session_duration",
        icon="mdi:timer-outline",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda pile: pile.session_hours,
    ),
    GalaxySensorDescription(
        key="discharge_energy",
        translation_key="discharge_energy",
        icon="mdi:battery-minus",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda pile: pile.discharge_power,
        attributes_fn=lambda pile: {"records": pile.discharge_orders[:5]},
    ),
    GalaxySensorDescription(
        key="raw",
        translation_key="raw",
        icon="mdi:code-json",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda pile: pile.status,
        attributes_fn=lambda pile: redact(pile.raw),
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
            GalaxyPileSensor(coordinator, code, description)
            for code in codes
            for description in SENSORS
        ]

    known = set(coordinator.data)
    async_add_entities(_entities(list(known)))

    def _add_new() -> None:
        new = [code for code in coordinator.data if code not in known]
        if new:
            known.update(new)
            async_add_entities(_entities(new))

    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class GalaxyPileSensor(GalaxyPileEntity, SensorEntity):
    """One measured or diagnostic value of a pile."""

    entity_description: GalaxySensorDescription

    def __init__(
        self,
        coordinator: GalaxyChargingCoordinator,
        pile_code: str,
        description: GalaxySensorDescription,
    ) -> None:
        super().__init__(coordinator, pile_code, description.key, "sensor")
        self.entity_description = description
        self._attr_translation_key = description.translation_key

    @property
    def native_value(self) -> Any:
        pile = self.pile
        if pile is None:
            return None
        return self.entity_description.value_fn(pile)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        base = dict(super().extra_state_attributes or {})
        pile = self.pile
        if pile is not None and self.entity_description.attributes_fn is not None:
            base.update(self.entity_description.attributes_fn(pile))
        return base
