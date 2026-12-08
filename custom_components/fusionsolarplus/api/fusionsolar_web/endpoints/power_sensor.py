"""Power Sensor (Smart Meter / DTSU666-FE) API endpoints and normalization.

Fetches ``device-realtime-data`` for grid meters and normalizes both standard
smart-meter signals and DTSU666-FE-specific signal IDs.
"""

import logging
import time
from typing import Any

from .common import is_api_success, is_missing_value

_LOGGER = logging.getLogger(__name__)

POWER_SENSOR_KEY_MAP = {
    # Standard
    10001: "meter_status",
    10008: "positive_active_energy",
    10009: "negative_active_energy",
    10005: "reactive_power",
    10004: "active_power",
    10006: "power_factor",
    10019: "phase_a_active_power",
    10020: "phase_b_active_power",
    10021: "phase_c_active_power",
    10002: "phase_a_voltage",
    10010: "phase_b_voltage",
    10011: "phase_c_voltage",
    10003: "phase_a_current",
    10012: "phase_b_current",
    10013: "phase_c_current",
    10007: "grid_frequency",
    # DTSU666-FE
    2101249: "communication_status",
    2101252: "ab_line_voltage",
    2101253: "bc_line_voltage",
    2101254: "ca_line_voltage",
    2101256: "phase_a_voltage",
    2101257: "phase_b_voltage",
    2101264: "phase_c_voltage",
    2101268: "phase_a_current",
    2101269: "phase_b_current",
    2101270: "phase_c_current",
    2101271: "dtsu_active_power",
    2101272: "dtsu_reactive_power",
    2101280: "power_factor",
    2101281: "dtsu_phase_a_active_power",
    2101282: "dtsu_phase_b_active_power",
    2101283: "dtsu_phase_c_active_power",
    2101600: "iacmeter",
    2101601: "iacmeter_ip",
    2101602: "comm_status",
    2101605: "iacmeter_mode",
    2101606: "meter_data_source",
    # Diagnostics
    230700283: "rs485_2_port_mode",
    15101: "wifi_signal_strength",
    15102: "signal_strength",
}


def normalize_power_sensor_values(raw_realtime_data: dict) -> dict[str, Any]:
    """Map raw power-sensor signal groups into ``{semantic_key: value}`` pairs.

    Signals that carry a unit are coerced to ``float`` when possible; unitless
    enum/status strings (and IP addresses) are kept as strings.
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

            key = POWER_SENSOR_KEY_MAP.get(sig_id_int, str(sig_id_int))
            raw_value = signal.get("value")

            if is_missing_value(raw_value):
                values[key] = None
                continue

            # Only parse as float when the signal declares a physical unit so
            # string-typed enum/IP fields are not accidentally altered.
            unit = signal.get("unit")
            if unit not in (None, ""):
                try:
                    values[key] = float(raw_value)
                except (TypeError, ValueError):
                    values[key] = raw_value
            else:
                values[key] = raw_value

    return values


async def get_power_sensor_data(
    client: Any, device_dn: str, device_name: str, device_id: str
) -> dict:
    """Fetch realtime power-sensor telemetry and return the normalized device dict."""
    url = "/rest/pvms/web/device/v1/device-realtime-data"
    params = {"deviceDn": device_dn, "_": round(time.time() * 1000)}
    realtime_data = await client.get(url, params=params)

    if not is_api_success(realtime_data):
        _LOGGER.warning(
            "Failed to fetch realtime data for power sensor %s (%s)",
            device_name,
            device_id,
        )
        return {
            "device_type": "power_sensor",
            "device_name": device_name,
            "device_id": device_id,
            "values": {},
        }

    return {
        "device_type": "power_sensor",
        "device_name": device_name,
        "device_id": device_id,
        "values": normalize_power_sensor_values(realtime_data),
    }
