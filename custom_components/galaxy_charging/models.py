"""Normalised data models for Geely Galaxy charging piles."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .const import STATUS_CHARGING, STATUS_LABELS


def _pick(source: dict[str, Any], *keys: str) -> Any:
    """Return the first non-empty value among candidate keys."""
    for key in keys:
        if key in source:
            value = source[key]
            if value not in (None, ""):
                return value
    return None


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(float(value))
        except ValueError:
            return None
    return None


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


@dataclass(slots=True)
class Pile:
    """One home charging pile and its latest observed state."""

    code: str
    user_id: str | None = None
    name: str | None = None
    status: int | None = None
    online: bool | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    charging: dict[str, Any] = field(default_factory=dict)
    list_raw: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    booking: dict[str, Any] | None = None
    h5_info: dict[str, Any] = field(default_factory=dict)
    vins: dict[str, Any] = field(default_factory=dict)
    discharge_orders: list[dict[str, Any]] = field(default_factory=list)
    pnc_on: bool | None = None

    @property
    def status_label(self) -> str | None:
        if self.status is None:
            return None
        return STATUS_LABELS.get(self.status)

    @property
    def is_charging(self) -> bool:
        return self.status == STATUS_CHARGING

    @property
    def booking_enabled(self) -> bool:
        return bool(self.booking and self.booking.get("status") == 1)

    @property
    def booking_start(self) -> str | None:
        return self.booking.get("startTime") if self.booking else None

    @property
    def booking_end(self) -> str | None:
        return self.booking.get("endTime") if self.booking else None

    @property
    def pnc_supported(self) -> bool:
        return bool(self.h5_info.get("vinType")) and str(
            self.h5_info.get("isOwner")
        ) == "1"

    @property
    def discharge_power(self) -> float | None:
        if not self.discharge_orders:
            return None
        return _as_float(self.discharge_orders[0].get("power"))

    @classmethod
    def from_list_item(cls, item: dict[str, Any], user_id: str | None) -> Pile:
        code = _pick(item, "pilingsCode", "pilingCode", "pileCode", "equipmentId")
        return cls(
            code=str(code) if code not in (None, "") else "",
            user_id=user_id,
            name=_pick(item, "name", "pileName", "equipmentName", "pilingsName"),
            status=_as_int(_pick(item, "status", "workStatus", "chargeStatus")),
            online=_online(_pick(item, "isOnline", "online")),
            list_raw=item,
        )

    def apply_detail(self, detail: dict[str, Any]) -> None:
        self.detail = detail
        if not detail:
            return
        merged = {**self.list_raw, **detail}
        self.name = _pick(merged, "name", "pileName", "equipmentName", "pilingsName") or self.name
        status = _as_int(_pick(merged, "status", "workStatus", "chargeStatus"))
        if status is not None:
            self.status = status
        online = _online(_pick(merged, "isOnline", "online"))
        self.online = online if online is not None else self.online

    def apply_charging(self, charging: dict[str, Any]) -> None:
        self.charging = charging

    # -- measurement helpers -------------------------------------------
    @property
    def voltage(self) -> float | None:
        return _as_float(_pick(self.charging, "voltageA", "voltage", "chargeVoltage"))

    @property
    def current(self) -> float | None:
        return _as_float(_pick(self.charging, "currentA", "current", "chargeCurrent"))

    @property
    def power_kw(self) -> float | None:
        voltage = self.voltage
        current = self.current
        if voltage is None or current is None:
            return None
        return round(voltage * current / 1000.0, 3)

    @property
    def session_energy(self) -> float | None:
        return _as_float(
            _pick(
                self.charging,
                "lastChargeTotalPower",
                "totalPower",
                "chargedElectricQuantity",
                "chargedPower",
            )
        )

    @property
    def session_hours(self) -> float | None:
        return _as_float(
            _pick(self.charging, "lastChargeHours", "chargeHours", "chargedTime", "chargeDuration")
        )

    @property
    def raw(self) -> dict[str, Any]:
        """Combined raw blocks for the diagnostic sensor."""
        return {
            "code": self.code,
            "list": self.list_raw,
            "detail": self.detail,
            "charging": self.charging,
            "booking": self.booking,
            "vins": self.vins,
            "discharge": self.discharge_orders,
            "errors": list(self.errors),
        }


def _online(value: Any) -> bool | None:
    """Interpret the `isOnline` flag observed in the app (1 means online)."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return int(value) == 1
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "online"):
            return True
        if text in ("0", "false", "offline"):
            return False
    return None
