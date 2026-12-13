"""Base entities and stable identifier helpers."""

from __future__ import annotations

import re

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import GalaxyChargingCoordinator
from .models import Pile

_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slug_component(value: str) -> str:
    """Split camelCase and slug a component for entity identifiers."""
    text = _CAMEL_RE.sub("_", str(value))
    text = _SLUG_RE.sub("_", text.lower()).strip("_")
    return text or "unknown"


def entity_identity(device_id: str, entity_name: str) -> str:
    """Build the unique id shared by all platforms."""
    return "_".join((DOMAIN, slug_component(device_id), slug_component(entity_name)))


class GalaxyPileEntity(CoordinatorEntity[GalaxyChargingCoordinator]):
    """Base class for entities belonging to one charging pile."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: GalaxyChargingCoordinator,
        pile_code: str,
        entity_name: str,
        platform_domain: str,
    ) -> None:
        super().__init__(coordinator)
        self._pile_code = pile_code
        self._entity_name = entity_name
        identity = entity_identity(pile_code, entity_name)
        self._attr_unique_id = identity
        self.entity_id = f"{platform_domain}.{identity}"

    @property
    def pile(self) -> Pile | None:
        return self.coordinator.data.get(self._pile_code)

    @property
    def available(self) -> bool:
        return super().available and self.pile is not None

    @property
    def device_info(self) -> DeviceInfo:
        pile = self.pile
        name = (pile.name if pile and pile.name else None) or f"充电桩 {self._pile_code}"
        return DeviceInfo(
            identifiers={(DOMAIN, self._pile_code)},
            manufacturer=MANUFACTURER,
            name=name,
            model="家用充电桩",
            serial_number=self._pile_code,
        )

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        pile = self.pile
        if pile is None:
            return None
        return {"pile_name": pile.name} if pile.name else None
