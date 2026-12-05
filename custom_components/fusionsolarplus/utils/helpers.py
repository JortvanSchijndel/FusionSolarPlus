"""Shared helper functions used across FusionSolar Plus platforms.

Provides entity ID slugification, consistent Home Assistant device metadata
construction, and config entry option/data resolution.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import ConfigEntry

from ..const import CONF_ENTITY_MODE, CONF_INSTALLER, DOMAIN, ENTITY_MODE_COMPLEX


def slugify(text: str) -> str:
    """Normalize arbitrary text into a lowercase, underscore-separated identifier.

    Replaces any run of non-alphanumeric characters with a single underscore and
    strips leading/trailing underscores so the result is safe for entity IDs and
    normalized API keys.
    """
    return re.sub(r"[^a-zA-Z0-9]+", "_", str(text)).strip("_").lower()


def build_device_info(
    device_id: str, device_name: str, device_info_data: Mapping[str, Any]
) -> dict[str, Any]:
    """Build a Home Assistant ``device_info`` dict for a FusionSolar device.

    All platforms (sensor, switch, number, select) must emit identical
    identifiers so entities for the same inverter, battery, or EMMA group under
    a single device in the UI.
    """
    return {
        "identifiers": {(DOMAIN, device_id)},
        "name": device_name,
        "manufacturer": "Huawei",
        "model": device_info_data.get("model") or None,
        "sw_version": device_info_data.get("sw_version"),
        "serial_number": device_info_data.get("sn") or device_id,
    }


def get_entry_setting(entry: ConfigEntry, key: str, default: Any = None) -> Any:
    """Read a setting from ``entry.options`` first, falling back to ``entry.data``.

    Guards against mock or partial ``ConfigEntry`` objects in tests where
    ``data`` or ``options`` may not be a ``Mapping``.
    """
    entry_options = (
        entry.options if isinstance(getattr(entry, "options", None), Mapping) else {}
    )
    if key in entry_options:
        return entry_options[key]
    entry_data = entry.data if isinstance(getattr(entry, "data", None), Mapping) else {}
    return entry_data.get(key, default)


def is_installer_enabled(entry: ConfigEntry) -> bool:
    """Return True if the entry uses credential login with installer mode enabled."""
    entry_data = entry.data if isinstance(getattr(entry, "data", None), Mapping) else {}
    if entry_data.get("login_type", "credentials") != "credentials":
        return False
    return bool(get_entry_setting(entry, CONF_INSTALLER, False))


def get_entity_mode(entry: ConfigEntry) -> str:
    """Return the configured entity mode (``simple`` or ``complex``)."""
    return str(get_entry_setting(entry, CONF_ENTITY_MODE, ENTITY_MODE_COMPLEX))
