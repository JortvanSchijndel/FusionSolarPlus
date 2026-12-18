"""Battery (LUNA2000 / LG) API endpoints, telemetry normalization, and control.

Fetches top-level battery status via ``device-realtime-data``, per-module and
per-battery-pack DC telemetry via ``query-battery-dc`` (filtering out absent
battery packs), and optional writable configuration signals (charge/discharge
power limits, SOC cutoffs, and forced charge/discharge commands).
"""

import logging
import math
import re
import time
from typing import Any

from ....utils.helpers import slugify
from ...constants import MODULE_SIGNALS
from .common import (
    fetch_cached_config_signals,
    is_api_success,
    is_missing_value,
    parse_config_signals,
    parse_float_or_raw,
    set_config_signals,
)

_LOGGER = logging.getLogger(__name__)

BATTERY_CONFIG_CACHE_TTL = 300
_battery_config_cache: dict[str, dict[str, Any]] = {}

BATTERY_CONFIG_SIGNAL_MAP: dict[int, str] = {
    10011: "max_charge_power",
    10012: "max_discharge_power",
    230320277: "end_of_charge_soc",
    230320278: "end_of_discharge_soc",
}


async def get_battery_status(client: Any, battery_id: str) -> list[dict]:
    """Fetch top-level realtime signals for a battery."""
    url = "/rest/pvms/web/device/v1/device-realtime-data"
    params = {"deviceDn": battery_id, "_": round(time.time() * 1000)}

    battery_data = await client.get(url, params=params)
    if not is_api_success(battery_data):
        _LOGGER.warning("Failed to retrieve battery status for %s", battery_id)
        return []

    data_list = battery_data.get("data", [])
    if len(data_list) > 1:
        return data_list[1].get("signals", [])
    if len(data_list) > 0:
        return data_list[0].get("signals", [])
    return []


async def get_battery_module_stats(
    client: Any, battery_id: str, module_id: str
) -> list[dict]:
    """Fetch realtime DC telemetry for a specific battery module (``1``-``4``)."""
    if module_id not in MODULE_SIGNALS:
        _LOGGER.warning("Unknown module_id %s, skipping", module_id)
        return []

    sigids = ",".join(MODULE_SIGNALS[module_id])
    url = "/rest/pvms/web/device/v1/query-battery-dc"
    params = {
        "sigids": sigids,
        "dn": battery_id,
        "moduleId": module_id,
        "_": round(time.time() * 1000),
    }

    battery_data = await client.get(url, params=params)
    if not is_api_success(battery_data):
        _LOGGER.warning(
            "Failed to retrieve battery module %s status for %s", module_id, battery_id
        )
        return []
    return battery_data.get("data", [])


# Slugified property names that should NOT become sensor entities for battery packs.
_BP_SKIP_SUFFIXES: frozenset[str] = frozenset(
    {
        "sn",
        "no",
        "firmware",
        "firmware_version",
    }
)

# Slugified property names that should NOT become sensor entities for modules.
_MODULE_SKIP_SUFFIXES: frozenset[str] = frozenset(
    {
        "sn",
        "no",
        "software_version",
    }
)


def invalidate_battery_config_cache(device_dn: str | None = None) -> None:
    """Clear cached config signals for one battery or all batteries."""
    if device_dn is None:
        _battery_config_cache.clear()
    else:
        _battery_config_cache.pop(device_dn, None)


def _parse_battery_config_signals(
    raw: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, dict[str, float]]]:
    """Parse writable battery config signal values and numeric ranges."""
    return parse_config_signals(raw, BATTERY_CONFIG_SIGNAL_MAP)


async def _get_battery_config_cached(
    client: Any, device_dn: str
) -> tuple[dict[str, Any], dict[str, dict[str, float]]]:
    """Fetch writable battery config signals and ranges with a short TTL cache."""
    return await fetch_cached_config_signals(
        client,
        device_dn,
        _battery_config_cache,
        BATTERY_CONFIG_CACHE_TTL,
        BATTERY_CONFIG_SIGNAL_MAP,
        device_label="battery",
    )


async def set_battery_config_signals(
    client: Any, device_dn: str, changes: list[dict[str, str]]
) -> dict[str, Any]:
    """Write one or more configuration signals to a battery and clear its cache."""
    resp = await set_config_signals(
        client, device_dn, changes, error_context="battery config signals"
    )
    invalidate_battery_config_cache(device_dn)
    return resp


async def set_battery_config_signal(
    client: Any, device_dn: str, signal_id: int | str, value: Any
) -> dict[str, Any]:
    """Write a single configuration signal to a battery."""
    return await set_battery_config_signals(
        client, device_dn, [{"id": str(signal_id), "value": str(value)}]
    )


async def forced_charge_discharge(
    client: Any,
    device_dn: str,
    mode: str,
    power_kw: float | None = None,
    duration_minutes: int | None = None,
    target_soc: float | None = None,
    setting_mode: str | None = None,
) -> dict[str, Any]:
    """Trigger forced charge, forced discharge, or stop on a battery."""
    norm_mode = mode.strip().lower()
    if norm_mode == "stop":
        return await set_battery_config_signals(
            client, device_dn, [{"id": "230320245", "value": "0"}]
        )

    if norm_mode not in ("charge", "discharge"):
        raise ValueError(f"Unsupported forced charge/discharge mode: {mode}")
    if power_kw is None:
        raise ValueError("power_kw is required for charge/discharge")

    use_soc = (
        setting_mode.strip().lower() == "soc"
        if setting_mode is not None
        else target_soc is not None
    )

    mode_code = "1" if norm_mode == "charge" else "2"
    power_signal = "230320258" if norm_mode == "charge" else "230320259"

    if use_soc:
        if target_soc is None:
            raise ValueError("target_soc is required when setting_mode is 'soc'")
        changes = [
            {"id": "230320245", "value": mode_code},
            {"id": "230320257", "value": "1"},  # Setting mode: Energy (Target SOC)
            {"id": power_signal, "value": f"{float(power_kw):.3f}"},
            {"id": "230320246", "value": f"{float(target_soc):.1f}"},
        ]
    else:
        if duration_minutes is None:
            raise ValueError(
                "duration_minutes is required when setting_mode is 'duration'"
            )
        changes = [
            {"id": "230320245", "value": mode_code},
            {"id": "230320257", "value": "0"},  # Setting mode: Duration
            {"id": power_signal, "value": f"{float(power_kw):.3f}"},
            {"id": "230320281", "value": str(int(duration_minutes))},
        ]

    return await set_battery_config_signals(client, device_dn, changes)


def _pack_spreads(module_id: str, signals: list[dict]) -> dict[str, float | None]:
    """Compute each spread from a complete, simultaneous set of installed packs."""
    # Unused slots report zero measurements too. Only No. identifies occupancy.
    slots: dict[str, dict[str, dict | None]] = {i: {} for i in ("1", "2", "3")}
    for signal in signals:
        match = re.fullmatch(
            rf"\[Module {module_id}\] \[Battery pack ([123])\] (.+)",
            signal.get("name") or "",
        )
        if match:
            slot, field = match.groups()
            fields = slots[slot]
            fields[field] = signal if field not in fields else None

    packs = []
    for slot, fields in slots.items():
        number = (fields.get("No.") or {}).get("realValue")
        try:
            number = float(str(number))
        except ValueError:
            return {}
        if number == int(slot):
            packs.append(fields)
        elif number != 0:
            return {}
    if len(packs) < 2:
        return {}

    def spread(low: str, high: str, unit: str) -> float | None:
        times = set()
        readings = []
        for pack in packs:
            for field in dict.fromkeys((low, high)):
                signal = pack.get(field)
                if not signal or str(signal.get("unit")).replace("℃", "°C") != unit:
                    return None
                stamp = str(signal.get("latestTime"))
                if not re.fullmatch(r"[1-9][0-9]*", stamp):
                    return None
                times.add(stamp)
                try:
                    value = float(str(signal.get("realValue")))
                except ValueError:
                    return None
                if not math.isfinite(value):
                    return None
                if unit == "%" and not 0 <= value <= 100:
                    return None
                if unit == "V" and value <= 0:
                    return None
                readings.append(value)
            if low != high and readings[-2] > readings[-1]:
                return None
        if len(times) != 1:
            return None
        delta = max(readings) - min(readings)
        return round(delta, 6) if math.isfinite(delta) else None

    prefix = f"module_{module_id}_pack_"
    return {
        prefix + "soc_spread": spread("SOC", "SOC", "%"),
        prefix + "voltage_spread": spread("Voltage", "Voltage", "V"),
        prefix + "temperature_spread": spread(
            "Minimum temperature", "Maximum temperature", "°C"
        ),
    }


async def get_battery_data(
    client: Any,
    device_dn: str,
    device_name: str,
    device_id: str,
    *,
    include_config: bool = False,
) -> dict:
    """Fetch all battery datasets and return normalized structure."""
    battery_signals = await get_battery_status(client, device_dn)

    values = {}

    # Process main battery signals
    for signal in battery_signals:
        signal_id = signal.get("id")
        if signal_id is None:
            continue

        raw_val = signal.get("value")
        # Keep the numeric string ID for fixed battery descriptors.
        key = str(signal_id)
        values[key] = None if is_missing_value(raw_val) else parse_float_or_raw(raw_val)

    # Process modules
    for module_id in ["1", "2", "3", "4"]:
        module_signals = await get_battery_module_stats(client, device_dn, module_id)
        if not module_signals:
            continue

        # First pass: determine which battery packs exist for this module.
        # The API returns "[Module x] [Battery pack y] No." with realValue="0" when that BP is absent.
        existing_bps: set[str] = set()
        for signal in module_signals:
            name = signal.get("name", "")
            bp_no_match = re.search(r"\[Module \d+\] \[Battery pack (\d+)\] No\.", name)
            if bp_no_match:
                bp_idx = bp_no_match.group(1)
                raw_no = signal.get("realValue", "0")
                try:
                    if float(raw_no) > 0:
                        existing_bps.add(bp_idx)
                except (ValueError, TypeError):
                    pass

        # Second pass: emit values, skipping absent BP signals.
        for signal in module_signals:
            if "id" not in signal:
                continue

            raw_val = signal.get("realValue")
            name = signal.get("name", "")

            # Default to signal ID if we can't parse the name
            key = str(signal.get("id"))

            # The API returns names like "[Module 1] [Battery pack 1] Voltage" or "[Module 1] [DC/DC] Bus current"
            # We want to convert these to semantic keys, so descriptors can match them easily.
            mod_match = re.search(r"\[Module (\d+)\]", name)
            if mod_match:
                mod_idx = mod_match.group(1)
                bp_match = re.search(r"\[Battery pack (\d+)\]", name)

                if bp_match:
                    bp_idx = bp_match.group(1)
                    # Skip signals for battery packs that aren't installed
                    if bp_idx not in existing_bps:
                        continue
                    prop_name = (
                        name.replace(f"[Module {mod_idx}]", "")
                        .replace(f"[Battery pack {bp_idx}]", "")
                        .strip()
                    )
                    prop_slug = slugify(prop_name)
                    # Skip unwanted battery pack properties
                    if prop_slug in _BP_SKIP_SUFFIXES:
                        continue
                    key = f"module_{mod_idx}_bp_{bp_idx}_{prop_slug}"
                else:
                    prop_name = (
                        name.replace(f"[Module {mod_idx}]", "")
                        .replace("[DC/DC]", "")
                        .strip()
                    )
                    prop_slug = slugify(prop_name)
                    # Skip unwanted module properties
                    if prop_slug in _MODULE_SKIP_SUFFIXES:
                        continue
                    key = f"module_{mod_idx}_{prop_slug}"

            values[key] = (
                None if is_missing_value(raw_val) else parse_float_or_raw(raw_val)
            )

        values.update(_pack_spreads(module_id, module_signals))

    config_ranges: dict[str, dict[str, float]] = {}
    if include_config:
        cfg_values, config_ranges = await _get_battery_config_cached(client, device_dn)
        values.update(cfg_values)

    return {
        "device_type": "battery",
        "device_name": device_name,
        "device_id": device_id,
        "device_dn": device_dn,
        "config_ranges": config_ranges,
        "values": values,
    }
