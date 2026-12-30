"""Migration helpers for upgrading from FusionSolarPlus v2 to v3.

FusionSolarPlus v2 created one ``ConfigEntry`` per device, whereas v3 creates
one entry per plant. This module groups v2 entries by account, maps v2 entity
``unique_id`` values (including legacy LUNA 1000x IDs, PV 11001..11060 IDs,
battery module signals, optimizer metrics, and car-charger signals) to their v3
equivalents, and updates entity registry entries in place so history and
custom entity IDs are preserved.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Collection, Mapping
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .api.fusionsolar_web.endpoints.backup_box import BACKUP_BOX_KEY_MAP
from .api.fusionsolar_web.endpoints.car_charger import (
    CHARGER_DEVICE_SIGNALS,
    CHARGING_PILE_SIGNALS,
)
from .api.fusionsolar_web.endpoints.emma import EMMA_KEY_MAP
from .api.fusionsolar_web.endpoints.inverter import INVERTER_KEY_MAP
from .api.fusionsolar_web.endpoints.power_sensor import POWER_SENSOR_KEY_MAP
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# Extra inverter KPI signal IDs fetched outside INVERTER_KEY_MAP
_INVERTER_EXTRA_SIGNAL_MAP: dict[int, str] = {
    **INVERTER_KEY_MAP,
    10022: "inverter_efficiency",
    10023: "internal_temperature",
}

# Legacy LUNA/LG battery 1000x signal IDs -> v3 370xx keys
_BATTERY_LEGACY_SIGNAL_MAP: dict[str, str] = {
    "10001": "37015",  # Daily Charge Energy
    "10002": "37016",  # Daily Discharge Energy
    "10003": "37000",  # Running Status
    "10004": "37001",  # Charge/Discharge Power
    "10005": "37003",  # Bus Voltage
    "10006": "37004",  # SOC
}

# Battery module signal IDs -> v3 semantic suffix (formatted with module/bp index)
# From v2 devices/battery/const.py at 8c12da8. Omit the identity and firmware
# fields filtered by get_battery_data. Packs on modules 3 and 4 have different
# readings and signal IDs, so the order in MODULE_SIGNALS is not a mapping.
_BATTERY_MODULE_SIGNAL_MAP: dict[str, str] = {
    # Module 1
    "230320459": "module_1_working_status",
    "230320463": "module_1_soc",
    "230320473": "module_1_charge_and_discharge_power",
    "230320462": "module_1_internal_temperature",
    "230320469": "module_1_daily_charge_energy",
    "230320470": "module_1_daily_discharge_energy",
    "230320108": "module_1_total_discharge_energy",
    "230320460": "module_1_bus_voltage",
    "230320461": "module_1_bus_current",
    "230320514": "module_1_fe_connection",
    "230320107": "module_1_total_charge_energy",
    "230320151": "module_1_bp_1_operating_status",
    "230320168": "module_1_bp_2_operating_status",
    "230320184": "module_1_bp_3_operating_status",
    "230320159": "module_1_bp_1_voltage",
    "230320174": "module_1_bp_2_voltage",
    "230320190": "module_1_bp_3_voltage",
    "230320158": "module_1_bp_1_charge_discharge_power",
    "230320173": "module_1_bp_2_charge_discharge_power",
    "230320189": "module_1_bp_3_charge_discharge_power",
    "230320446": "module_1_bp_1_maximum_temperature",
    "230320448": "module_1_bp_2_maximum_temperature",
    "230320450": "module_1_bp_3_maximum_temperature",
    "230320447": "module_1_bp_1_minimum_temperature",
    "230320449": "module_1_bp_2_minimum_temperature",
    "230320451": "module_1_bp_3_minimum_temperature",
    "230320152": "module_1_bp_1_soc",
    "230320169": "module_1_bp_2_soc",
    "230320185": "module_1_bp_3_soc",
    "230320163": "module_1_bp_1_total_discharge_energy",
    "230320179": "module_1_bp_2_total_discharge_energy",
    "230320194": "module_1_bp_3_total_discharge_energy",
    "230320492": "module_1_bp_1_battery_health_check",
    "230320493": "module_1_bp_2_battery_health_check",
    "230320494": "module_1_bp_3_battery_health_check",
    "230320498": "module_1_bp_1_heating_status",
    "230320499": "module_1_bp_2_heating_status",
    "230320500": "module_1_bp_3_heating_status",
    # Module 2
    "230320464": "module_2_working_status",
    "230320468": "module_2_soc",
    "230320474": "module_2_charge_and_discharge_power",
    "230320467": "module_2_internal_temperature",
    "230320471": "module_2_daily_charge_energy",
    "230320472": "module_2_daily_discharge_energy",
    "230320115": "module_2_total_discharge_energy",
    "230320465": "module_2_bus_voltage",
    "230320466": "module_2_bus_current",
    "230320515": "module_2_fe_connection",
    "230320114": "module_2_total_charge_energy",
    "230320199": "module_2_bp_1_operating_status",
    "230320214": "module_2_bp_2_operating_status",
    "230320229": "module_2_bp_3_operating_status",
    "230320205": "module_2_bp_1_voltage",
    "230320220": "module_2_bp_2_voltage",
    "230320235": "module_2_bp_3_voltage",
    "230320204": "module_2_bp_1_charge_discharge_power",
    "230320219": "module_2_bp_2_charge_discharge_power",
    "230320234": "module_2_bp_3_charge_discharge_power",
    "230320452": "module_2_bp_1_maximum_temperature",
    "230320454": "module_2_bp_2_maximum_temperature",
    "230320456": "module_2_bp_3_maximum_temperature",
    "230320453": "module_2_bp_1_minimum_temperature",
    "230320455": "module_2_bp_2_minimum_temperature",
    "230320457": "module_2_bp_3_minimum_temperature",
    "230320200": "module_2_bp_1_soc",
    "230320215": "module_2_bp_2_soc",
    "230320230": "module_2_bp_3_soc",
    "230320209": "module_2_bp_1_total_discharge_energy",
    "230320224": "module_2_bp_2_total_discharge_energy",
    "230320239": "module_2_bp_3_total_discharge_energy",
    "230320495": "module_2_bp_1_battery_health_check",
    "230320496": "module_2_bp_2_battery_health_check",
    "230320497": "module_2_bp_3_battery_health_check",
    "230320501": "module_2_bp_1_heating_status",
    "230320502": "module_2_bp_2_heating_status",
    "230320503": "module_2_bp_3_heating_status",
    # Module 3
    "230320526": "module_3_working_status",
    "230320529": "module_3_soc",
    "230320527": "module_3_charge_and_discharge_power",
    "230320535": "module_3_internal_temperature",
    "230320532": "module_3_daily_charge_energy",
    "230320533": "module_3_daily_discharge_energy",
    "230320539": "module_3_total_discharge_energy",
    "230320528": "module_3_bus_voltage",
    "230320534": "module_3_bus_current",
    "230320516": "module_3_fe_connection",
    "230320538": "module_3_total_charge_energy",
    "230320545": "module_3_bp_1_operating_status",
    "230320556": "module_3_bp_2_operating_status",
    "230320567": "module_3_bp_3_operating_status",
    "230320549": "module_3_bp_1_voltage",
    "230320560": "module_3_bp_2_voltage",
    "230320571": "module_3_bp_3_voltage",
    "230320548": "module_3_bp_1_charge_discharge_power",
    "230320559": "module_3_bp_2_charge_discharge_power",
    "230320570": "module_3_bp_3_charge_discharge_power",
    "230320576": "module_3_bp_1_maximum_temperature",
    "230320578": "module_3_bp_2_maximum_temperature",
    "230320580": "module_3_bp_3_maximum_temperature",
    "230320577": "module_3_bp_1_minimum_temperature",
    "230320579": "module_3_bp_2_minimum_temperature",
    "230320581": "module_3_bp_3_minimum_temperature",
    "230320546": "module_3_bp_1_capacity",
    "230320557": "module_3_bp_2_capacity",
    "230320568": "module_3_bp_3_capacity",
    "230320552": "module_3_bp_1_current",
    "230320563": "module_3_bp_2_current",
    "230320574": "module_3_bp_3_current",
    "230320553": "module_3_bp_1_soc",
    "230320564": "module_3_bp_2_soc",
    "230320575": "module_3_bp_3_soc",
    "230320504": "module_3_bp_1_high_voltage_fuse_status",
    "230320505": "module_3_bp_2_high_voltage_fuse_status",
    "230320506": "module_3_bp_3_high_voltage_fuse_status",
    # Module 4
    "230320583": "module_4_working_status",
    "230320586": "module_4_soc",
    "230320584": "module_4_charge_and_discharge_power",
    "230320592": "module_4_internal_temperature",
    "230320589": "module_4_daily_charge_energy",
    "230320590": "module_4_daily_discharge_energy",
    "230320596": "module_4_total_discharge_energy",
    "230320585": "module_4_bus_voltage",
    "230320591": "module_4_bus_current",
    "230320517": "module_4_fe_connection",
    "230320595": "module_4_total_charge_energy",
    "230320602": "module_4_bp_1_operating_status",
    "230320613": "module_4_bp_2_operating_status",
    "230320624": "module_4_bp_3_operating_status",
    "230320606": "module_4_bp_1_voltage",
    "230320617": "module_4_bp_2_voltage",
    "230320628": "module_4_bp_3_voltage",
    "230320605": "module_4_bp_1_charge_discharge_power",
    "230320616": "module_4_bp_2_charge_discharge_power",
    "230320627": "module_4_bp_3_charge_discharge_power",
    "230320633": "module_4_bp_1_maximum_temperature",
    "230320635": "module_4_bp_2_maximum_temperature",
    "230320637": "module_4_bp_3_maximum_temperature",
    "230320634": "module_4_bp_1_minimum_temperature",
    "230320636": "module_4_bp_2_minimum_temperature",
    "230320638": "module_4_bp_3_minimum_temperature",
    "230320603": "module_4_bp_1_capacity",
    "230320614": "module_4_bp_2_capacity",
    "230320625": "module_4_bp_3_capacity",
    "230320609": "module_4_bp_1_current",
    "230320620": "module_4_bp_2_current",
    "230320631": "module_4_bp_3_current",
    "230320610": "module_4_bp_1_soc",
    "230320621": "module_4_bp_2_soc",
    "230320632": "module_4_bp_3_soc",
    "230320507": "module_4_bp_1_high_voltage_fuse_status",
    "230320508": "module_4_bp_2_high_voltage_fuse_status",
    "230320509": "module_4_bp_3_high_voltage_fuse_status",
}

_OPTIMIZER_METRIC_MAP: dict[str, str] = {
    "outputPower": "power",
    "totalEnergy": "total_energy",
    "inputVoltage": "input_voltage",
    "runningStatus": "status",
    "temperature": "temperature",
    "inputCurrent": "input_current",
    "outputVoltage": "output_voltage",
    "outputCurrent": "output_current",
}

_SIGNAL_MAP_BY_DEVICE_TYPE: dict[str, dict[int, str]] = {
    "Inverter": _INVERTER_EXTRA_SIGNAL_MAP,
    "Power Sensor": POWER_SENSOR_KEY_MAP,
    "SmartAssistant": EMMA_KEY_MAP,
    "BackupBox": BACKUP_BOX_KEY_MAP,
}


def is_v2_entry(entry: ConfigEntry) -> bool:
    """Return True if a ConfigEntry was created by FusionSolarPlus v2 (per-device)."""
    return "device_id" in entry.data and "login_type" not in entry.data


def get_v2_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    """Return all FusionSolarPlus v2 config entries."""
    return [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if is_v2_entry(entry)
    ]


def get_v2_entry_credentials(entry: ConfigEntry) -> tuple[str, str, str, bool]:
    """Extract (username, password, subdomain, installer) from a v2 entry."""
    username = entry.options.get("username", entry.data.get("username", ""))
    password = entry.options.get("password", entry.data.get("password", ""))
    subdomain = entry.options.get("subdomain", entry.data.get("subdomain", "uni001eu5"))
    installer = bool(entry.options.get("installer", entry.data.get("installer", False)))
    return username, password, subdomain, installer


def group_v2_entries_by_account(
    entries: list[ConfigEntry],
) -> dict[tuple[str, str], list[ConfigEntry]]:
    """Group v2 config entries by (username, subdomain)."""
    grouped: dict[tuple[str, str], list[ConfigEntry]] = {}
    for entry in entries:
        username, _, subdomain, _ = get_v2_entry_credentials(entry)
        grouped.setdefault((username, subdomain), []).append(entry)
    return grouped


def _map_pv_signal_id(sig_id_str: str) -> str | None:
    """Map v2 PV signal ID (11001..11060) to v3 key (pv{n}_{voltage|current|power})."""
    if not sig_id_str.isdigit():
        return None
    sig_id = int(sig_id_str)
    if 11001 <= sig_id <= 11060:
        offset = sig_id - 11001
        pv_num = offset // 3 + 1
        metric = ("voltage", "current", "power")[offset % 3]
        return f"pv{pv_num}_{metric}"
    return None


def _map_charger_signal(sig_id_str: str, original_name: str | None) -> str | None:
    """Map v2 car charger signal ID to v3 key, using original_name to disambiguate."""
    if not sig_id_str.isdigit():
        return None
    sig_id = int(sig_id_str)
    pile_key = CHARGING_PILE_SIGNALS.get(sig_id)
    dev_key = CHARGER_DEVICE_SIGNALS.get(sig_id)
    if pile_key and dev_key and pile_key != dev_key:
        name_lower = (original_name or "").lower()
        if any(tok in name_lower for tok in ("fw", "hw", "rated power", "device")):
            return dev_key
        return pile_key
    return pile_key or dev_key


def map_v2_unique_id_to_v3(
    device_type: str,
    device_id: str,
    old_unique_id: str,
    original_name: str | None = None,
    *,
    reported_keys: Collection[str] = (),
    optimizer_keys: Mapping[str, str] | None = None,
) -> tuple[str, str] | None:
    """Map a v2 entity unique_id to (v3_platform, v3_unique_id), or None if unmapped."""
    prefix = f"{device_id}_"
    if not old_unique_id.startswith(prefix):
        return None
    suffix = old_unique_id[len(prefix) :]

    if device_type == "Plant":
        return ("sensor", f"{device_id}_{suffix}")

    if device_type == "Inverter":
        if suffix == "power_switch":
            return ("switch", f"{device_id}_power_switch")
        if suffix.startswith("pv_"):
            pv_key = _map_pv_signal_id(suffix[3:])
            return ("sensor", f"{device_id}_{pv_key}") if pv_key else None
        if suffix.isdigit():
            key = _INVERTER_EXTRA_SIGNAL_MAP.get(int(suffix)) or _map_pv_signal_id(
                suffix
            )
            return ("sensor", f"{device_id}_{key}") if key else None
        # Optimizer format: {optimizer_name}_{metric_key}
        if "_" in suffix:
            opt_name, metric_key = suffix.rsplit("_", 1)
            sem_key = _OPTIMIZER_METRIC_MAP.get(metric_key)
            if sem_key:
                # v2 used optName, v3 uses optNumber. They can differ.
                safe_name = (optimizer_keys or {}).get(opt_name) or re.sub(
                    r"[^a-zA-Z0-9]+", "_", opt_name
                ).strip("_").lower()
                return ("sensor", f"{device_id}_opt_{safe_name}_{sem_key}")
        return None

    if device_type == "Battery":
        if suffix.startswith("module") and "_" in suffix:
            module_id, sig_id = suffix.removeprefix("module").split("_", 1)
            mod_key = _BATTERY_MODULE_SIGNAL_MAP.get(sig_id)
            if mod_key and not mod_key.startswith(f"module_{module_id}_"):
                return None
            return ("sensor", f"{device_id}_{mod_key}") if mod_key else None
        # Some batteries still publish 100xx signals in v3. Keep a reported
        # key even if its first value is unavailable, just as sensor setup does.
        if suffix in _BATTERY_LEGACY_SIGNAL_MAP and suffix not in reported_keys:
            return ("sensor", f"{device_id}_{_BATTERY_LEGACY_SIGNAL_MAP[suffix]}")
        if suffix.isdigit():
            return ("sensor", f"{device_id}_{suffix}")
        return None

    if device_type == "Charger":
        # v2 format: {signal_type_id}_{signal_id}
        if "_" in suffix:
            _, sig_id_str = suffix.rsplit("_", 1)
            key = _map_charger_signal(sig_id_str, original_name)
            return ("sensor", f"{device_id}_{key}") if key else None
        return None

    sig_map = _SIGNAL_MAP_BY_DEVICE_TYPE.get(device_type)
    if sig_map and suffix.isdigit():
        key = sig_map.get(int(suffix))
        return ("sensor", f"{device_id}_{key}") if key else None

    return None


def migrate_entity_registry_for_entries(
    hass: HomeAssistant,
    old_entries: list[ConfigEntry],
    new_entry: ConfigEntry,
    device_id_to_reg_id: dict[str, str],
    keep_legacy_entity_ids: bool,
    *,
    device_data: dict[str, Any] | None = None,
) -> dict[str, int]:
    """Migrate entity registry entries from v2 ConfigEntries to the new v3 ConfigEntry.

    When keep_legacy_entity_ids is True, existing RegistryEntry objects are updated
    in place (new_unique_id, config_entry_id, device_id) while preserving the user's
    current entity_id, custom name, area, disabled state, and recorder history.
    """
    stats = {"migrated": 0, "skipped_unmapped": 0, "skipped_conflict": 0}
    if not keep_legacy_entity_ids:
        return stats

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    # Ensure device registry entries exist for the new ConfigEntry so entities can link.
    for dev_id in list(device_id_to_reg_id):
        if not device_id_to_reg_id[dev_id]:
            dev_entry = dev_reg.async_get_device(identifiers={(DOMAIN, str(dev_id))})
            if dev_entry:
                device_id_to_reg_id[dev_id] = dev_entry.id

    for old_entry in old_entries:
        device_type = str(old_entry.data.get("device_type", ""))
        device_id = str(old_entry.data.get("device_id", ""))
        if not device_type or not device_id:
            continue

        current_data = (device_data or {}).get(device_id, {})
        values = current_data.get("values", {})
        reg_entries = er.async_entries_for_config_entry(ent_reg, old_entry.entry_id)
        for old_ent in reg_entries:
            mapped = map_v2_unique_id_to_v3(
                device_type,
                device_id,
                old_ent.unique_id,
                original_name=old_ent.original_name,
                reported_keys=values,
                optimizer_keys=current_data.get("optimizer_keys"),
            )
            if not mapped:
                stats["skipped_unmapped"] += 1
                continue

            new_platform, new_unique_id = mapped
            existing_target = ent_reg.async_get_entity_id(
                new_platform, DOMAIN, new_unique_id
            )
            if existing_target and existing_target != old_ent.entity_id:
                stats["skipped_conflict"] += 1
                _LOGGER.debug(
                    "Skipping migration for %s -> %s: target %s already exists",
                    old_ent.entity_id,
                    new_unique_id,
                    existing_target,
                )
                continue

            update_kwargs: dict[str, Any] = {
                "config_entry_id": new_entry.entry_id,
            }
            # HA's async_update_entity raises ValueError if new_unique_id equals the
            # entity's current unique_id ("Unique id ... is already in use by ...").
            if new_unique_id != old_ent.unique_id:
                update_kwargs["new_unique_id"] = new_unique_id
            new_dev_reg_id = device_id_to_reg_id.get(device_id)
            if new_dev_reg_id:
                update_kwargs["device_id"] = new_dev_reg_id

            try:
                ent_reg.async_update_entity(old_ent.entity_id, **update_kwargs)
                stats["migrated"] += 1
            except Exception as err:  # noqa: BLE001
                stats["skipped_conflict"] += 1
                _LOGGER.warning(
                    "Failed to migrate entity %s (%s -> %s): %s",
                    old_ent.entity_id,
                    old_ent.unique_id,
                    new_unique_id,
                    err,
                )

    return stats
