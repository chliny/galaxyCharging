"""Exceptions for the Geely Galaxy home charging pile integration."""

from __future__ import annotations


class GalaxyChargingError(Exception):
    """Base error for the integration."""


class GalaxyAuthError(GalaxyChargingError):
    """Authentication or authorization failed."""


class GalaxyCaptchaRequired(GalaxyAuthError):
    """The cloud demands a human verification (GeeTest slider) before login."""


class GalaxyApiError(GalaxyChargingError):
    """The cloud answered with a business or transport error."""

    def __init__(self, message: str, *, code: object | None = None) -> None:
        super().__init__(message)
        self.code = code


class GalaxyConnectionError(GalaxyChargingError):
    """The cloud could not be reached."""
