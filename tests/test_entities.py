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
from custom_components.galaxy_charging.switch import (  # noqa: E402
    SWITCHES,
    GalaxyPileSwitch,
)
from custom_components.galaxy_charging.time import TIMES, GalaxyPileTime  # noqa: E402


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


def test_booking_switch_and_time_entities() -> None:
    code = "12345678901"
    pile = _pile()
    pile.booking = {"status": 1, "startTime": "22:00", "endTime": "06:00"}
    coordinator = FakeCoordinator({code: pile})

    booking = GalaxyPileSwitch(
        coordinator, code, next(d for d in SWITCHES if d.key == "booking")
    )
    assert booking.is_on is True

    start = GalaxyPileTime(
        coordinator, code, next(d for d in TIMES if d.key == "booking_start")
    )
    end = GalaxyPileTime(
        coordinator, code, next(d for d in TIMES if d.key == "booking_end")
    )
    assert start.native_value.hour == 22
    assert end.native_value.hour == 6


def test_pnc_switch_and_discharge_sensor() -> None:
    code = "12345678901"
    pile = _pile()
    pile.h5_info = {"vinType": 1, "isOwner": 1}
    pile.pnc_on = True
    pile.discharge_orders = [{"power": 1.5}]
    coordinator = FakeCoordinator({code: pile})

    pnc = GalaxyPileSwitch(
        coordinator, code, next(d for d in SWITCHES if d.key == "pnc")
    )
    assert pnc.available is True
    assert pnc.is_on is True

    energy = GalaxyPileSensor(
        coordinator, code, next(d for d in SENSORS if d.key == "discharge_energy")
    )
    assert energy.native_value == 1.5


def test_entity_unavailable_when_pile_disappears() -> None:
    code = "12345678901"
    coordinator = FakeCoordinator({code: _pile()})
    sensor = GalaxyPileSensor(coordinator, code, SENSORS[0])
    assert sensor.available is True
    coordinator.data = {}
    assert sensor.available is False
