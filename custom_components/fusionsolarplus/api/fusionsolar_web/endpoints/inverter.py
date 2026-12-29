"""Inverter API endpoints, telemetry normalization, and power/config control.

Combines ``device-realtime-data``, PV string discovery (``device-statistics-signal``
+ ``device-real-kpi``), optimizer layout telemetry, and optional installer-mode
configuration signals and power-on/off commands.
"""

import datetime
import json
import logging
import re
import time
from typing import Any

from homeassistant.util.dt import get_default_time_zone

from ....utils.helpers import slugify
from ..exceptions import FusionSolarException
from .common import (
    fetch_cached_config_signals,
    is_api_success,
    is_missing_value,
    parse_config_signals,
    parse_float_or_raw,
    set_config_signals,
)

_LOGGER = logging.getLogger(__name__)

INVERTER_CONFIG_CACHE_TTL = 300
_inverter_config_cache: dict[str, dict[str, Any]] = {}

INVERTER_CONFIG_SIGNAL_MAP: dict[int, str] = {
    230221005: "auto_startup_grid_recovery",
    230222089: "comm_loss_shutdown_duration",
    230222087: "auto_shutdown_comm_loss",
    230222088: "auto_startup_comm_recovery",
    230222675: "remote_power_schedule",
    21099: "max_active_power",
}

SIGNAL_INVERTER_POWER_ON = "21009"
SIGNAL_INVERTER_POWER_OFF = "21010"

INVERTER_KEY_MAP = {
    10018: "active_power",
    10029: "cumulative_energy",
    10032: "daily_energy",
    10021: "grid_frequency",
    10014: "grid_phase_a_current",
    10015: "grid_phase_b_current",
    10016: "grid_phase_c_current",
    10008: "grid_voltage",
    10024: "insulation_resistance",
    10023: "internal_temperature",
    10022: "inverter_efficiency",
    10006: "inverter_rated_power",
    10027: "inverter_startup_time",
    10028: "inverter_shutdown_time",
    10025: "inverter_status",
    21029: "output_mode",
    10019: "output_reactive_power",
    10011: "phase_a_voltage",
    10012: "phase_b_voltage",
    10013: "phase_c_voltage",
    10020: "power_factor",
}


def normalize_inverter_values(raw_realtime_data: dict) -> dict[str, Any]:
    """Map raw inverter signal groups into ``{semantic_key: value}`` pairs.

    Handles Huawei-specific quirks:
    - A ``"-"`` status string means the inverter is in ``"Shutdown"``.
    - Signals with a unit are parsed as ``float``; unitless strings stay strings.
    - Startup/shutdown timestamps are naive local strings in plant time, so we
      attach Home Assistant's default time zone.
    - When ``output_mode == "L/N"`` (single-phase), ``grid_voltage`` is mirrored
      to ``phase_a_voltage`` because Huawei omits the phase-A signal.
    """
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

            key = INVERTER_KEY_MAP.get(sig_id_int, str(sig_id_int))
            raw_value = signal.get("value")

            if is_missing_value(raw_value):
                if (
                    signal.get("name", "").lower().startswith("status")
                    or key == "inverter_status"
                ) and str(raw_value).strip() == "-":
                    values[key] = "Shutdown"
                else:
                    values[key] = None
                continue

            # Only parse as float when a unit is declared so status/mode enums stay strings.
            unit = signal.get("unit")
            val = parse_float_or_raw(raw_value) if unit not in (None, "") else raw_value

            if key in (
                "inverter_startup_time",
                "inverter_shutdown_time",
            ) and isinstance(val, str):
                try:
                    dt = datetime.datetime.strptime(val.strip(), "%Y-%m-%d %H:%M:%S")
                    # Huawei returns local plant time without an offset; attach HA's timezone.
                    val = dt.replace(tzinfo=get_default_time_zone())
                except ValueError:
                    val = None

            values[key] = val

    if (
        values.get("output_mode") == "L/N"
        and "grid_voltage" in values
        and values["grid_voltage"] is not None
    ):
        values["phase_a_voltage"] = values["grid_voltage"]

    return values


def invalidate_inverter_config_cache(device_dn: str | None = None) -> None:
    """Clear cached config signals for one inverter or all inverters."""
    if device_dn is None:
        _inverter_config_cache.clear()
    else:
        _inverter_config_cache.pop(device_dn, None)


def _parse_inverter_config_signals(
    raw: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, dict[str, float]]]:
    """Parse writable inverter config signal values and numeric ranges."""
    return parse_config_signals(
        raw, INVERTER_CONFIG_SIGNAL_MAP, preserve_enum_code=True
    )


async def _get_inverter_config_cached(
    client: Any, device_dn: str
) -> tuple[dict[str, Any], dict[str, dict[str, float]]]:
    """Fetch writable inverter config signals and ranges with a short TTL cache."""
    return await fetch_cached_config_signals(
        client,
        device_dn,
        _inverter_config_cache,
        INVERTER_CONFIG_CACHE_TTL,
        INVERTER_CONFIG_SIGNAL_MAP,
        preserve_enum_code=True,
        device_label="inverter",
    )


async def set_inverter_config_signal(
    client: Any, device_dn: str, signal_id: int | str, value: Any
) -> dict[str, Any]:
    """Write a configuration signal to an inverter and invalidate its cache."""
    resp = await set_config_signals(
        client,
        device_dn,
        [{"id": str(signal_id), "value": str(value)}],
        error_context=f"inverter config signal {signal_id}",
    )
    invalidate_inverter_config_cache(device_dn)
    return resp


async def toggle_inverter_power(
    client: Any, device_dn: str, signal_id: int | str, password: str, value: str = "0"
) -> dict[str, Any]:
    """Turn an inverter on (21009) or off (21010) using randomVal verification."""
    pwd_resp = await client.post(
        "/rest/pvms/web/management/v1/config/change_Pwd",
        json={"pwdCode": password},
    )
    random_val = None
    if isinstance(pwd_resp, dict):
        data_obj = pwd_resp.get("data")
        if isinstance(data_obj, dict):
            random_val = data_obj.get("check")

    if not random_val:
        raise FusionSolarException(
            f"Failed to obtain verification token for inverter control: {pwd_resp}"
        )

    url = "/rest/neteco/config/device/v1/config/set-signal-with-randomval"
    payload = {
        "dn": device_dn,
        "changeValues": json.dumps([{"id": str(signal_id), "value": str(value)}]),
        "randomVal": random_val,
    }
    resp = await client.post(url, data=payload)
    if not resp or (
        not resp.get("success") and resp.get("code") != 0 and resp.get("failCode") != 0
    ):
        raise FusionSolarException(
            f"Failed to toggle inverter {device_dn} (signal {signal_id}): {resp}"
        )
    return resp


async def get_inverter_data(
    client: Any,
    device_dn: str,
    device_name: str,
    device_id: str,
    *,
    include_config: bool = False,
) -> dict:
    """Fetch all inverter datasets and return normalized structure."""

    # Real-time data
    url = "/rest/pvms/web/device/v1/device-realtime-data"
    params = {"deviceDn": device_dn, "_": round(time.time() * 1000)}
    realtime_data = await client.get(url, params=params)

    if not is_api_success(realtime_data):
        _LOGGER.warning(
            "Failed to fetch realtime data for inverter %s (%s). Response: %s",
            device_name,
            device_id,
            realtime_data,
        )
        return {
            "device_type": "inverter",
            "device_name": device_name,
            "device_id": device_id,
            "values": {},
        }

    values = normalize_inverter_values(realtime_data)

    # PV Info & missing realtime KPIs (e.g. 10023 Internal temperature, 10022 Efficiency)
    url_pv = "/rest/pvms/web/device/v1/device-statistics-signal"
    pv_data = await client.get(url_pv, params=params)
    available_pvs = []
    pv_signal_map = {}
    if is_api_success(pv_data):
        # 1. Discover available PV strings
        for signal in pv_data.get("data", {}).get("signalList", []):
            name = signal.get("name", "")
            match = re.search(r"\bPV\d+\b", name)
            if match:
                pv_id = match.group(0)
                if pv_id not in available_pvs:
                    available_pvs.append(pv_id)

        # 2. Prepare voltage and current signal IDs for discovered PVs
        if available_pvs:
            for n in range(1, 21):
                base = 11001 + (n - 1) * 3
                pv_signal_map[f"PV{n}"] = (str(base), str(base + 1), str(base + 2))

    signal_ids_to_fetch = []
    for pv in available_pvs:
        if pv in pv_signal_map:
            v_id, c_id, _ = pv_signal_map[pv]
            signal_ids_to_fetch.extend([v_id, c_id])

    # Always request 10023 (internal_temperature) and 10022 (inverter_efficiency)
    # when missing from device-realtime-data.
    fallback_kpi_signals = {
        "10023": "internal_temperature",
        "10022": "inverter_efficiency",
    }
    for sid, key_name in fallback_kpi_signals.items():
        if values.get(key_name) is None and sid not in signal_ids_to_fetch:
            signal_ids_to_fetch.append(sid)

    if signal_ids_to_fetch:
        kpi_params = [("signalIds", sid) for sid in signal_ids_to_fetch]
        kpi_params.append(("deviceDn", device_dn))
        kpi_params.append(("_", round(time.time() * 1000)))

        kpi_data = await client.get(
            "/rest/pvms/web/device/v1/device-real-kpi", params=kpi_params
        )
        if kpi_data and (kpi_data.get("success") or kpi_data.get("code") == 0):
            signals = kpi_data.get("data", {}).get("signals", {})

            for sid, key_name in fallback_kpi_signals.items():
                if values.get(key_name) is None and sid in signals:
                    raw_kpi_val = signals[sid].get("realValue") or signals[sid].get(
                        "value"
                    )
                    if raw_kpi_val not in ("N/A", "n/a", None, "-", "--", ""):
                        try:
                            values[key_name] = float(raw_kpi_val)
                        except (TypeError, ValueError):
                            values[key_name] = raw_kpi_val

            for pv in available_pvs:
                if pv in pv_signal_map:
                    v_id, c_id, _p_id = pv_signal_map[pv]
                    n = pv.replace("PV", "")

                    val_v = signals.get(v_id, {}).get("realValue")
                    val_c = signals.get(c_id, {}).get("realValue")

                    parsed_v = None
                    parsed_c = None

                    # Voltage
                    if val_v not in ("N/A", "n/a", None, "-", "--"):
                        try:
                            parsed_v = float(val_v)
                            values[f"pv{n}_voltage"] = parsed_v
                        except ValueError:
                            values[f"pv{n}_voltage"] = val_v
                    else:
                        values[f"pv{n}_voltage"] = None

                    # Current
                    if val_c not in ("N/A", "n/a", None, "-", "--"):
                        try:
                            parsed_c = float(val_c)
                            values[f"pv{n}_current"] = parsed_c
                        except ValueError:
                            values[f"pv{n}_current"] = val_c
                    else:
                        values[f"pv{n}_current"] = None

                    # Power (Calculated)
                    if isinstance(parsed_v, float) and isinstance(parsed_c, float):
                        values[f"pv{n}_power"] = round(parsed_v * parsed_c, 2)
                    else:
                        values[f"pv{n}_power"] = None

    # Optimizer Info
    # v2 named optimizers by optName, so migration needs its v3 key.
    optimizer_keys: dict[str, str] = {}
    url_opt = "/rest/pvms/web/station/v1/layout/optimizer-info"
    opt_params = {"inverterDn": device_dn, "_": round(time.time() * 1000)}
    opt_data = await client.get(url_opt, params=opt_params)

    if (
        opt_data
        and (opt_data.get("success") or opt_data.get("code") == 0)
        and "exceptionType" not in opt_data
    ):
        for opt in opt_data.get("data", []):
            opt_name = opt.get("optNumber", "")  # Use optimizer number as the name
            if not opt_name:
                continue

            # Safely create a key out of the optName, e.g. "1-1-1" -> "1_1_1"
            safe_name = slugify(opt_name)
            if v2_name := opt.get("optName"):
                optimizer_keys.setdefault(str(v2_name), safe_name)

            # Map standard fields
            mapping = {
                "outputPower": "power",
                "totalEnergy": "total_energy",
                "inputVoltage": "input_voltage",
                "runningStatus": "status",
                "temperature": "temperature",
                "inputCurrent": "input_current",
                "outputVoltage": "output_voltage",
                "outputCurrent": "output_current",
            }

            for raw_key, sem_key in mapping.items():
                if raw_key in opt:
                    raw_val = opt[raw_key]
                    val_key = f"opt_{safe_name}_{sem_key}"
                    values[val_key] = (
                        None
                        if is_missing_value(raw_val)
                        else parse_float_or_raw(raw_val)
                    )

    config_ranges: dict[str, dict[str, float]] = {}
    if include_config:
        cfg_values, config_ranges = await _get_inverter_config_cached(client, device_dn)
        values.update(cfg_values)

    return {
        "device_type": "inverter",
        "device_name": device_name,
        "device_id": device_id,
        "device_dn": device_dn,
        "config_ranges": config_ranges,
        "optimizer_keys": optimizer_keys,
        "values": values,
    }
