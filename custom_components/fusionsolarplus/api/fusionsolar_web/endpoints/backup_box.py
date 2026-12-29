"""Backup Box API endpoints and signal normalization.

Fetches ``device-realtime-data`` for Huawei Backup Box devices and maps numeric
signal IDs into semantic keys consumed by the backup box descriptors.
"""

import logging
import time
from typing import Any

from .common import is_api_success, is_missing_value, parse_float_or_raw

_LOGGER = logging.getLogger(__name__)

BACKUP_BOX_KEY_MAP = {
    10001: "status",
    10007: "grid_a_phase_voltage",
    10008: "grid_b_phase_voltage",
    10009: "grid_c_phase_voltage",
    10063: "phase_a_voltage_of_backup_load",
    10064: "phase_b_voltage_of_backup_load",
    10065: "phase_c_voltage_of_backup_load",
    10061: "internal_ambient_temperature",
}


def normalize_backup_box_values(raw_realtime_data: dict) -> dict[str, Any]:
    """Map raw Backup Box signal groups into ``{semantic_key: value}`` pairs.

    Missing/placeholder strings become ``None``; numeric strings are coerced to
    ``float`` while non-numeric status strings are preserved.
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

            key = BACKUP_BOX_KEY_MAP.get(sig_id_int, str(sig_id_int))
            raw_value = signal.get("value", signal.get("realValue"))
            values[key] = (
                None if is_missing_value(raw_value) else parse_float_or_raw(raw_value)
            )

    return values


async def get_backup_box_data(
    client: Any, device_dn: str, device_name: str, device_id: str
) -> dict:
    """Fetch realtime Backup Box telemetry and return the normalized device dict."""
    url = "/rest/pvms/web/device/v1/device-realtime-data"
    params = {"deviceDn": device_dn, "_": round(time.time() * 1000)}
    realtime_data = await client.get(url, params=params)

    if not is_api_success(realtime_data):
        _LOGGER.warning(
            "Failed to fetch realtime data for backup box %s (%s). Response: %s",
            device_name,
            device_id,
            realtime_data,
        )
        return {
            "device_type": "backup_box",
            "device_name": device_name,
            "device_id": device_id,
            "values": {},
        }

    return {
        "device_type": "backup_box",
        "device_name": device_name,
        "device_id": device_id,
        "values": normalize_backup_box_values(realtime_data),
    }
