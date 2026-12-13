"""Test bootstrap.

The integration package imports Home Assistant, which is not installed in the
plain unit-test environment.  Register a lightweight package shell so that the
pure protocol modules (api/const/models) can be imported directly.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_cc = types.ModuleType("custom_components")
_cc.__path__ = [str(ROOT / "custom_components")]
sys.modules.setdefault("custom_components", _cc)

_pkg = types.ModuleType("custom_components.galaxy_charging")
_pkg.__path__ = [str(ROOT / "custom_components" / "galaxy_charging")]
sys.modules.setdefault("custom_components.galaxy_charging", _pkg)
