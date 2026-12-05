"""Descriptor resolution and entity-mode filtering for all device types.

Maps each supported device type (``inverter``, ``plant``, ``battery``,
``emma``, ``backup_box``, ``car_charger``, ``power_sensor``) to its
descriptor resolver and filters entities between Simple and Complex modes.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..const import ENTITY_MODE_SIMPLE
from .backup_box import resolve_description as resolve_backup_box_desc
from .battery import resolve_description as resolve_battery_desc
from .car_charger import resolve_description as resolve_car_charger_desc
from .emma import resolve_description as resolve_emma_desc
from .inverter import resolve_description as resolve_inverter_desc
from .plant import resolve_description as resolve_plant_desc
from .power_sensor import resolve_description as resolve_power_sensor_desc

_RESOLVERS: dict[str, Callable[[str], Any]] = {
    "inverter": resolve_inverter_desc,
    "plant": resolve_plant_desc,
    "battery": resolve_battery_desc,
    "emma": resolve_emma_desc,
    "backup_box": resolve_backup_box_desc,
    "car_charger": resolve_car_charger_desc,
    "power_sensor": resolve_power_sensor_desc,
}

SUPPORTED_DEVICE_TYPES: frozenset[str] = frozenset(_RESOLVERS)


def resolve_descriptor(device_type: str, key: str) -> Any | None:
    """Resolve a descriptor for the given device type and key."""
    resolver = _RESOLVERS.get(device_type)
    return resolver(key) if resolver else None


def is_entity_included_for_mode(device_type: str, key: str, entity_mode: str) -> bool:
    """Return True if the entity key should be created for the given entity mode."""
    if entity_mode != ENTITY_MODE_SIMPLE:
        return True
    desc = resolve_descriptor(device_type, key)
    if desc is None:
        return True
    return getattr(desc, "entity_mode", None) == ENTITY_MODE_SIMPLE
