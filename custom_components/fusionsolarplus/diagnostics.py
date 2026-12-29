"""Diagnostics support for FusionSolar Plus V3.

Produces redacted config-entry and per-device diagnostic snapshots including
coordinator state, entity registry entries, current Home Assistant states,
unresolved signal keys, and (for non-plant devices) a live raw
``device-realtime-data`` payload.
"""

import datetime
import time
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntry

from .const import DOMAIN
from .coordinator import FusionSolarCoordinator
from .descriptors import resolve_descriptor

TO_REDACT = {
    CONF_USERNAME,
    CONF_PASSWORD,
    "username",
    "password",
    "kiosk_url",
    "kiosk_id",
    "roarand",
    "token",
}


def _serialize(obj: Any) -> Any:
    """Recursively convert non-JSON-native objects into JSON-serializable values."""
    if isinstance(obj, datetime.datetime):
        return obj.isoformat()
    if isinstance(obj, datetime.date):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): _serialize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_serialize(item) for item in obj]
    return obj


def _serialize_entity_entry(
    hass: HomeAssistant, ent: er.RegistryEntry
) -> dict[str, Any]:
    """Serialize an entity registry entry together with its current HA state."""
    state_obj = hass.states.get(ent.entity_id)
    state_info: dict[str, Any] | None = None
    if state_obj is not None:
        state_info = {
            "state": state_obj.state,
            "attributes": _serialize(dict(state_obj.attributes)),
            "last_changed": state_obj.last_changed.isoformat(),
            "last_updated": state_obj.last_updated.isoformat(),
        }

    return {
        "entity_id": ent.entity_id,
        "unique_id": ent.unique_id,
        "platform": ent.platform,
        "original_name": ent.original_name,
        "name": ent.name,
        "disabled_by": str(ent.disabled_by) if ent.disabled_by else None,
        "hidden_by": str(ent.hidden_by) if ent.hidden_by else None,
        "entity_category": str(ent.entity_category) if ent.entity_category else None,
        "unit_of_measurement": ent.unit_of_measurement,
        "original_device_class": (
            str(ent.original_device_class) if ent.original_device_class else None
        ),
        "current_state": state_info,
    }


def _coordinator_summary(coordinator: Any) -> dict[str, Any]:
    """Return common coordinator status fields."""
    update_interval = getattr(coordinator, "update_interval", None)
    last_exc = getattr(coordinator, "last_exception", None)
    client = getattr(coordinator, "client", None)
    return {
        "type": type(coordinator).__name__,
        "last_update_success": getattr(coordinator, "last_update_success", None),
        "last_exception": str(last_exc) if last_exc else None,
        "update_interval_seconds": (
            update_interval.total_seconds() if update_interval else None
        ),
        "plant_id": getattr(coordinator, "plant_id", None),
        "plant_name": getattr(coordinator, "plant_name", None),
        "subdomain": getattr(client, "subdomain", None),
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    devices_info = []
    for dev in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
        entities = [
            _serialize_entity_entry(hass, ent)
            for ent in er.async_entries_for_device(
                ent_reg, dev.id, include_disabled_entities=True
            )
        ]
        devices_info.append(
            {
                "id": dev.id,
                "name": dev.name,
                "name_by_user": dev.name_by_user,
                "manufacturer": dev.manufacturer,
                "model": dev.model,
                "sw_version": dev.sw_version,
                "serial_number": dev.serial_number,
                "identifiers": [list(ident) for ident in dev.identifiers],
                "entities": entities,
            }
        )

    coord_diag: dict[str, Any] = {
        **_coordinator_summary(coordinator),
        "data": _serialize(getattr(coordinator, "data", None)),
    }
    if isinstance(coordinator, FusionSolarCoordinator):
        coord_diag["discovered_devices"] = _serialize(coordinator.discovered_devices)
        coord_diag["manual_devices"] = _serialize(coordinator.manual_devices)
        coord_diag["inverter_lifecycle"] = _serialize(coordinator.inverter_lifecycle)

    return {
        "config_entry": {
            "entry_id": entry.entry_id,
            "title": entry.title,
            "version": entry.version,
            "minor_version": entry.minor_version,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "coordinator": async_redact_data(coord_diag, TO_REDACT),
        "devices": devices_info,
    }


async def async_get_device_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry, device: DeviceEntry
) -> dict[str, Any]:
    """Return diagnostics for a specific device."""
    coordinator = entry.runtime_data
    ent_reg = er.async_get(hass)

    device_id: str | None = None
    for domain, ident in device.identifiers:
        if domain == DOMAIN:
            device_id = ident
            break

    coord_data = getattr(coordinator, "data", None) or {}
    device_data = coord_data.get(device_id, {}) if device_id else {}
    device_type = device_data.get("device_type")
    values = device_data.get("values", {}) if isinstance(device_data, dict) else {}

    unresolved_keys: dict[str, Any] = {}
    if device_type and isinstance(values, dict):
        for key, val in values.items():
            if resolve_descriptor(device_type, key) is None:
                unresolved_keys[key] = _serialize(val)

    discovery_meta: dict[str, Any] | None = None
    if isinstance(coordinator, FusionSolarCoordinator) and device_id:
        for dev in coordinator.discovered_devices:
            cand_id = dev.get("device_id") or dev.get("deviceDn")
            if cand_id == device_id or dev.get("deviceDn") == device_id:
                discovery_meta = _serialize(dev)
                break

    raw_api_realtime: Any = None
    if (
        isinstance(coordinator, FusionSolarCoordinator)
        and device_type != "plant"
        and device_id
    ):
        device_dn = (
            discovery_meta.get("deviceDn") if discovery_meta else None
        ) or device_id
        try:
            raw_api_realtime = await coordinator.client.get(
                "/rest/pvms/web/device/v1/device-realtime-data",
                params={"deviceDn": device_dn, "_": round(time.time() * 1000)},
            )
        except Exception as err:  # noqa: BLE001
            raw_api_realtime = {"error": str(err)}

    entities = [
        _serialize_entity_entry(hass, ent)
        for ent in er.async_entries_for_device(
            ent_reg, device.id, include_disabled_entities=True
        )
    ]

    result: dict[str, Any] = {
        "device_registry": {
            "id": device.id,
            "name": device.name,
            "name_by_user": device.name_by_user,
            "manufacturer": device.manufacturer,
            "model": device.model,
            "sw_version": device.sw_version,
            "hw_version": device.hw_version,
            "serial_number": device.serial_number,
            "identifiers": [list(ident) for ident in device.identifiers],
            "disabled_by": str(device.disabled_by) if device.disabled_by else None,
            "via_device_id": device.via_device_id,
        },
        "coordinator_status": async_redact_data(
            _coordinator_summary(coordinator), TO_REDACT
        ),
        "discovery_metadata": discovery_meta,
        "coordinator_data": _serialize(device_data),
        "unresolved_keys": unresolved_keys,
        "entities": entities,
        "raw_api_realtime_data": _serialize(raw_api_realtime),
    }

    if (
        isinstance(coordinator, FusionSolarCoordinator)
        and device_id
        and device_id in coordinator.inverter_lifecycle
    ):
        result["inverter_lifecycle"] = _serialize(
            coordinator.inverter_lifecycle[device_id]
        )

    return result
