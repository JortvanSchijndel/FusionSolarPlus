"""EMMA (Energy Management Assistant) API endpoints and signal normalization.

Fetches realtime power/energy telemetry and writable configuration signals
(working mode, peak shaving, grid feed-in limits, AC charging) for Huawei
EMMA devices. Also decodes EMMA's peak-power schedule payload, which may arrive
as JSON or as a big-endian binary struct encoded in Base64.
"""

import base64
import binascii
import html
import json
import logging
import struct
import time
from typing import Any

from .common import (
    is_api_success,
    is_missing_value,
    parse_float_or_raw,
    set_config_signals,
)

_LOGGER = logging.getLogger(__name__)

EMMA_CONFIG_CACHE_TTL = 300
SIGNAL_PEAK_POWER_SETTING = 230700179

_ENUM_FALLBACKS: dict[int, dict[str, str]] = {
    230700177: {
        "0": "No control",
        "1": "Active power limit",
        "2": "Apparent power limit",
    },
    21021: {
        "2": "Maximum self-consumption",
        "4": "Fully fed to grid",
        "5": "TOU",
        "7": "Third-party dispatch",
    },
    230700278: {"0": "Disable", "1": "Enable"},
    21115: {
        "0": "Unlimited",
        "5": "Zero Export Limitation",
        "6": "Limited Power Grid(kW)",
        "7": "Limited Power Grid(%)",
    },
    230700180: {"0": "Battery first", "1": "Appliances first"},
    230700195: {"0": "Disable", "1": "Enable"},
    230700213: {"0": "Disable", "1": "Enable"},
}

_config_cache: dict[str, dict[str, Any]] = {}

EMMA_KEY_MAP = {
    11115: "forward_active_energy",
    11116: "reverse_active_energy",
    11208: "reactive_power",
    11207: "active_power",
    10014: "power_factor",
    11209: "active_power_pa",
    11210: "active_power_pb",
    11211: "active_power_pc",
    11204: "phase_a_voltage",
    11205: "phase_b_voltage",
    11206: "phase_c_voltage",
    10009: "phase_a_current",
    10010: "phase_b_current",
    10011: "phase_c_current",
    # Config keys
    230700177: "peak_shaving",
    230700178: "backup_power_soc_for_peak_shaving",
    230700179: "peak_power",
    21110: "allowed_ac_charge_power",
    21021: "working_mode",
    230700278: "charge_from_ac",
    230700279: "grid_charge_cutoff_soc",
    21115: "active_power_control_mode",
    21098: "max_grid_feed_in_power",
    230700200: "maximum_mains_power",
    230700180: "pv_power_priority",
    230700060: "max_grid_power_during_battery_discharge",
    230700195: "seamless_switchover",
    230700213: "shutdown_at_high_feed_in_power",
}


def normalize_emma_realtime_values(raw_realtime_data: dict) -> dict[str, Any]:
    """Map raw EMMA realtime signal groups into ``{semantic_key: value}`` pairs."""
    values: dict[str, Any] = {}
    for group in raw_realtime_data.get("data", []):
        for signal in group.get("signals", []):
            signal_id = signal.get("id")
            if signal_id is None:
                continue
            try:
                sig_id_int = int(signal_id)
            except (TypeError, ValueError):
                continue

            raw_value = signal.get("value", signal.get("realValue"))
            key = EMMA_KEY_MAP.get(sig_id_int, str(sig_id_int))
            values[key] = (
                None if is_missing_value(raw_value) else parse_float_or_raw(raw_value)
            )
    return values


def _decode_peak_power_json(text: str) -> list[dict[str, Any]]:
    """Parse a JSON array of peak-shaving time windows into ``{start, end, peak_power_kw}``."""
    try:
        items = json.loads(text)
    except json.JSONDecodeError:
        return []
    periods = []
    if not isinstance(items, list):
        return periods
    for item in items:
        if not isinstance(item, dict):
            continue
        start = item.get("startTime") or item.get("start") or "00:00"
        end = item.get("endTime") or item.get("end") or "23:59"
        power_raw = (
            item.get("maxPeakPower")
            or item.get("peak_power_kw")
            or item.get("peakPower")
        )
        try:
            peak_power_kw = float(power_raw)
        except (TypeError, ValueError):
            continue
        periods.append(
            {"start": str(start), "end": str(end), "peak_power_kw": peak_power_kw}
        )
    return periods


def _minutes_to_hhmm(minutes: int) -> str:
    """Format minutes since midnight (clamped to 00:00..23:59) as ``HH:MM``."""
    minutes = max(0, min(int(minutes), 24 * 60 - 1))
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _hhmm_to_minutes(value: str) -> int | None:
    """Convert an ``HH:MM`` string to minutes since midnight, or ``None`` if invalid."""
    try:
        hours, mins = value.split(":")
        return int(hours) * 60 + int(mins)
    except (TypeError, ValueError, AttributeError):
        return None


def _decode_peak_power_base64(text: str) -> list[dict[str, Any]]:
    """Decode Huawei's Base64-packed peak-power schedule.

    Layout: 2-byte big-endian period count (``>H``), followed by ``count``
    10-byte records (``>HHHHH``: start_min, end_min, reserved, power_w, days).
    """
    try:
        data = base64.b64decode(text, validate=False)
    except (binascii.Error, ValueError, TypeError):
        return []
    if len(data) < 2:
        return []
    count = struct.unpack_from(">H", data, 0)[0]
    if count <= 0 or count > 14:
        return []
    periods = []
    offset = 2
    for _ in range(count):
        if offset + 10 > len(data):
            break
        start_min, end_min, _reserved, power_w, _days = struct.unpack_from(
            ">HHHHH", data, offset
        )
        offset += 10
        periods.append(
            {
                "start": _minutes_to_hhmm(start_min),
                "end": _minutes_to_hhmm(end_min),
                "peak_power_kw": round(power_w / 1000.0, 3),
            }
        )
    return periods


def decode_peak_power_setting(raw: str | None) -> list[dict[str, Any]]:
    """Decode signal ``230700179`` (JSON or Base64) into peak-power time windows."""
    if raw is None or raw == "" or raw in ("-", "N/A", "n/a"):
        return []
    text = html.unescape(str(raw)).strip()
    if text.startswith("["):
        return _decode_peak_power_json(text)
    return _decode_peak_power_base64(text)


def current_peak_power_kw(periods: list[dict[str, Any]]) -> float | None:
    """Return the active ``peak_power_kw`` for the current local time of day."""
    if not periods:
        return None
    now = time.localtime()
    now_min = now.tm_hour * 60 + now.tm_min
    for period in periods:
        start = _hhmm_to_minutes(period.get("start", ""))
        end = _hhmm_to_minutes(period.get("end", ""))
        if start is None or end is None:
            continue
        if start <= end:
            if start <= now_min <= end:
                return period.get("peak_power_kw")
        else:
            if now_min >= start or now_min <= end:
                return period.get("peak_power_kw")
    return periods[0].get("peak_power_kw")


def _looks_numeric(value: Any) -> bool:
    """Return True if ``value`` can be parsed as a ``float``."""
    try:
        float(value)
        return True
    except (TypeError, ValueError):
        return False


def _build_enum_map(signal: dict, signal_id: int) -> dict[str, str]:
    """Build ``{code: label}`` from API enum metadata, falling back to ``_ENUM_FALLBACKS``."""
    enum_list = signal.get("enumList")
    result: dict[str, str] = {}
    if isinstance(enum_list, dict):
        for key, label in enum_list.items():
            result[str(key)] = html.unescape(str(label))
    entries = signal.get("enumListEntry")
    if isinstance(entries, list):
        for entry in entries:
            if isinstance(entry, dict):
                for key, label in entry.items():
                    result[str(key)] = html.unescape(str(label))
    if not result:
        result = {
            key: html.unescape(label)
            for key, label in _ENUM_FALLBACKS.get(signal_id, {}).items()
        }
    return result


def _iter_config_signals(raw: dict):
    """Yield individual signal dicts from an EMMA ``get-config-signals`` payload."""
    data = raw.get("data", [])
    if not isinstance(data, list):
        return
    for group in data:
        if not isinstance(group, dict):
            continue
        signals = group.get("configSignalDisplayList") or group.get("signals") or []
        if not isinstance(signals, list):
            continue
        for signal in signals:
            if isinstance(signal, dict):
                yield signal


def _normalize_config_signals(raw: dict) -> dict[int, Any]:
    """Normalize EMMA config signals, resolving enums and peak-power schedules."""
    config_map: dict[int, Any] = {}
    for signal in _iter_config_signals(raw):
        signal_id = signal.get("id")
        if signal_id is None:
            continue
        sid = int(signal_id)
        value = signal.get("value")
        if value in (None, "-", "N/A", "n/a", ""):
            config_map[sid] = None
            continue

        if sid == SIGNAL_PEAK_POWER_SETTING:
            periods = decode_peak_power_setting(str(value))
            config_map[sid] = current_peak_power_kw(periods)
            continue

        data_type = (signal.get("dataType") or "").upper()
        has_api_enum = bool(signal.get("enumList") or signal.get("enumListEntry"))
        enum_list = _build_enum_map(signal, sid)

        if data_type == "ENUM" or has_api_enum:
            key = str(value)
            label = enum_list.get(key)
            if label is None:
                label = _ENUM_FALLBACKS.get(sid, {}).get(key, key)
            config_map[sid] = html.unescape(str(label))
            continue

        if data_type in ("FLOAT", "DOUBLE") or (
            data_type not in ("INT", "LONG", "ENUM", "STRING", "BASE64")
            and _looks_numeric(value)
            and "." in str(value)
        ):
            try:
                config_map[sid] = float(value)
                continue
            except ValueError:
                pass

        if data_type in ("INT", "LONG") or _looks_numeric(value):
            try:
                number = float(value)
                config_map[sid] = int(number) if number.is_integer() else number
                continue
            except ValueError:
                pass

        config_map[sid] = html.unescape(str(value))
    return config_map


async def _fetch_config_signals(client: Any, device_dn: str) -> dict:
    """Request raw ``get-config-signals`` payload for an EMMA device."""
    url = "/rest/pvms/web/device/v1/deviceExt/get-config-signals"
    params = {"dn": device_dn, "_": round(time.time() * 1000)}
    return await client.get(url, params=params)


async def _get_config_cached(client: Any, device_dn: str) -> dict[str, Any]:
    """Return normalized EMMA config signals, using a 5-minute in-memory cache."""
    cache_key = device_dn
    now = time.time()
    cached = _config_cache.get(cache_key)
    if cached and (now - cached["updated_at"]) < EMMA_CONFIG_CACHE_TTL:
        return cached["config_map"]

    try:
        raw = await _fetch_config_signals(client, device_dn)
        if not is_api_success(raw):
            raise RuntimeError("get-config-signals failed")
        config_map = _normalize_config_signals(raw)
        _config_cache[cache_key] = {"updated_at": now, "config_map": config_map}
        return config_map
    except Exception:
        _LOGGER.debug(
            "EMMA config-signals fetch failed for %s", device_dn, exc_info=True
        )
        if cached:
            return cached["config_map"]
        return {}


def invalidate_emma_config_cache(device_dn: str | None = None) -> None:
    """Clear cached EMMA config signals for one device or all devices."""
    if device_dn is None:
        _config_cache.clear()
    else:
        _config_cache.pop(device_dn, None)


async def set_emma_config_signal(
    client: Any, device_dn: str, signal_id: int | str, value: Any
) -> dict[str, Any]:
    """Write a configuration signal to an EMMA device and clear its cache."""
    resp = await set_config_signals(
        client,
        device_dn,
        [{"id": str(signal_id), "value": str(value)}],
        error_context=f"EMMA config signal {signal_id}",
    )
    invalidate_emma_config_cache(device_dn)
    return resp


async def get_emma_data(
    client: Any, device_dn: str, device_name: str, device_id: str
) -> dict:
    """Fetch EMMA realtime telemetry and merge cached configuration signals."""
    url = "/rest/pvms/web/device/v1/device-realtime-data"
    params = {"deviceDn": device_dn, "_": round(time.time() * 1000)}
    realtime_data = await client.get(url, params=params)

    if not is_api_success(realtime_data):
        _LOGGER.warning(
            "Failed to fetch realtime data for EMMA %s (%s)", device_name, device_id
        )
        return {
            "device_type": "emma",
            "device_name": device_name,
            "device_id": device_id,
            "values": {},
        }

    values = normalize_emma_realtime_values(realtime_data)

    config_map = await _get_config_cached(client, device_dn)
    for sid, val in config_map.items():
        key = EMMA_KEY_MAP.get(sid, str(sid))
        values[key] = val

    return {
        "device_type": "emma",
        "device_name": device_name,
        "device_id": device_id,
        "device_dn": device_dn,
        "values": values,
    }
