"""Entity identity and state tests (requires Home Assistant)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("homeassistant")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from custom_components.galaxy_charging.button import BUTTONS, GalaxyPileButton  # noqa: E402
from custom_components.galaxy_charging.entity import slug_component  # noqa: E402
from custom_components.galaxy_charging.models import Pile  # noqa: E402
from custom_components.galaxy_charging.sensor import SENSORS, GalaxyPileSensor  # noqa: E402


class FakeCoordinator:
    """Minimal stand-in for the DataUpdateCoordinator used by entities."""

    def __init__(self, data: dict[str, Pile]) -> None:
        self.data = data
        self.last_update_success = True
        self.update_interval = None
        self.config_entry = None

    def async_add_listener(self, *args, **kwargs):
        return lambda: None

    async def async_request_refresh(self) -> None:
        return None


def _pile(status: int = 2) -> Pile:
    pile = Pile.from_list_item(
        {"pilingsCode": "12345678901", "name": "Home pile", "status": status, "isOnline": 1},
        "user-1",
    )
    pile.apply_charging({"voltageA": 230, "currentA": 10})
    return pile


def test_slug_splits_camel_case() -> None:
    assert slug_component("pilingsCode") == "pilings_code"
    assert slug_component("12345678901") == "12345678901"


def test_sensor_identity_and_value() -> None:
    code = "12345678901"
    coordinator = FakeCoordinator({code: _pile()})
    status = next(d for d in SENSORS if d.key == "status")
    sensor = GalaxyPileSensor(coordinator, code, status)

    assert sensor.unique_id == "galaxy_charging_12345678901_status"
    assert sensor.entity_id == "sensor.galaxy_charging_12345678901_status"
    assert sensor.native_value == "charging"

    power = GalaxyPileSensor(coordinator, code, next(d for d in SENSORS if d.key == "power"))
    assert power.native_value == 2.3
    assert power.entity_id == "sensor.galaxy_charging_12345678901_power"


def test_button_identity() -> None:
    code = "12345678901"
    coordinator = FakeCoordinator({code: _pile()})
    button = GalaxyPileButton(coordinator, code, BUTTONS[0])
    assert button.unique_id == "galaxy_charging_12345678901_start_charge"
    assert button.entity_id == "button.galaxy_charging_12345678901_start_charge"


def test_entity_unavailable_when_pile_disappears() -> None:
    code = "12345678901"
    coordinator = FakeCoordinator({code: _pile()})
    sensor = GalaxyPileSensor(coordinator, code, SENSORS[0])
    assert sensor.available is True
    coordinator.data = {}
    assert sensor.available is False
