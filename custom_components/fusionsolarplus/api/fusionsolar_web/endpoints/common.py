"""Shared helpers for FusionSolar web API device endpoints.

Centralizes response status checks, placeholder filtering, numeric parsing,
and ``get-config-signals`` / ``set-config-signals`` handling shared across
inverter, battery, EMMA, backup box, power sensor, and car charger modules.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from ..exceptions import FusionSolarException

_LOGGER = logging.getLogger(__name__)

_MISSING_SENTINELS = frozenset({"", "-", "--", "N/A", "n/a", "null", "None"})


def is_api_success(resp: Any) -> bool:
    """Return True when a FusionSolar JSON response indicates success.

    Huawei endpoints inconsistently signal success via ``success: true`` or
    ``code: 0``, so both are checked.
    """
    return bool(
        isinstance(resp, dict) and (resp.get("success") or resp.get("code") == 0)
    )


def is_missing_value(raw_value: Any) -> bool:
    """Return True if a raw signal value is None or a known placeholder string."""
    if raw_value is None:
        return True
    if isinstance(raw_value, str):
        return raw_value.strip() in _MISSING_SENTINELS
    return False


def parse_float_or_raw(raw_value: Any) -> float | Any:
    """Convert ``raw_value`` to ``float`` when possible, otherwise return it as-is."""
    try:
        return float(raw_value)
    except (TypeError, ValueError):
        return raw_value


def parse_config_signals(
    raw: dict[str, Any],
    signal_map: dict[int, str],
    *,
    preserve_enum_code: bool = False,
) -> tuple[dict[str, Any], dict[str, dict[str, float]]]:
    """Extract writable config signal values and min/max ranges from ``get-config-signals``.

    Iterates over ``data[*].configSignalDisplayList`` (falling back to
    ``signals``), maps known signal IDs via ``signal_map``, coerces integer
    types (``USHORT``/``UINT``/``INT``) when appropriate, and extracts
    ``valueRange.ranges[0]`` bounds for number entities.
    """
    values: dict[str, Any] = {}
    ranges: dict[str, dict[str, float]] = {}

    data = raw.get("data", [])
    if not isinstance(data, list):
        return values, ranges

    for group in data:
        if not isinstance(group, dict):
            continue
        signals = group.get("configSignalDisplayList") or group.get("signals") or []
        if not isinstance(signals, list):
            continue

        for signal in signals:
            if not isinstance(signal, dict):
                continue
            sid_raw = signal.get("id")
            if sid_raw is None:
                continue
            try:
                sid = int(sid_raw)
            except (TypeError, ValueError):
                continue

            key = signal_map.get(sid)
            if not key:
                continue

            raw_val = signal.get("value")
            data_type = (signal.get("dataType") or "").upper()

            if is_missing_value(raw_val):
                values[key] = None
            elif preserve_enum_code and data_type == "ENUM":
                values[key] = str(raw_val)
            else:
                try:
                    num = float(raw_val)
                    values[key] = (
                        int(num)
                        if num.is_integer() and data_type in ("USHORT", "UINT", "INT")
                        else num
                    )
                except (TypeError, ValueError):
                    values[key] = raw_val

            val_range = signal.get("valueRange")
            if isinstance(val_range, dict):
                range_list = val_range.get("ranges") or []
                if (
                    isinstance(range_list, list)
                    and range_list
                    and isinstance(range_list[0], dict)
                ):
                    min_v = range_list[0].get("minValue")
                    max_v = range_list[0].get("maxValue")
                    if min_v is not None and max_v is not None:
                        try:
                            ranges[key] = {"min": float(min_v), "max": float(max_v)}
                        except (TypeError, ValueError):
                            pass

    return values, ranges


async def fetch_cached_config_signals(
    client: Any,
    device_dn: str,
    cache: dict[str, dict[str, Any]],
    ttl: int,
    signal_map: dict[int, str],
    *,
    preserve_enum_code: bool = False,
    device_label: str = "device",
) -> tuple[dict[str, Any], dict[str, dict[str, float]]]:
    """Fetch and parse ``get-config-signals`` with a per-device TTL cache.

    Returns stale cached data if the network request fails, or empty dicts if no
    cached entry exists.
    """
    now = time.time()
    cached = cache.get(device_dn)
    if cached and (now - cached["updated_at"]) < ttl:
        return dict(cached["values"]), dict(cached["ranges"])

    url = "/rest/pvms/web/device/v1/deviceExt/get-config-signals"
    params = {"dn": device_dn, "_": round(now * 1000)}
    try:
        raw = await client.get(url, params=params)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug(
            "Failed to fetch %s config signals for %s: %s",
            device_label,
            device_dn,
            err,
        )
        if cached:
            return dict(cached["values"]), dict(cached["ranges"])
        return {}, {}

    if not is_api_success(raw):
        return {}, {}

    values, ranges = parse_config_signals(
        raw, signal_map, preserve_enum_code=preserve_enum_code
    )
    cache[device_dn] = {
        "updated_at": now,
        "values": values,
        "ranges": ranges,
    }
    return dict(values), dict(ranges)


async def set_config_signals(
    client: Any,
    device_dn: str,
    changes: list[dict[str, str]],
    *,
    error_context: str = "config signals",
) -> dict[str, Any]:
    """Write one or more configuration signals via ``set-config-signals``."""
    url = "/rest/pvms/web/device/v1/deviceExt/set-config-signals"
    payload = {
        "dn": device_dn,
        "changeValues": json.dumps(changes),
    }
    resp = await client.post(url, data=payload)
    if not is_api_success(resp):
        raise FusionSolarException(
            f"Failed to set {error_context} on {device_dn}: {resp}"
        )
    return resp
