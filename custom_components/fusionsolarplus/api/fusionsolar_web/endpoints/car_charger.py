"""Car Charger (Wallbox) API endpoints and signal normalization.

Huawei car chargers split their telemetry across two managed objects: a
connector/charging-pile child (``mocId 60081``) and the parent charger device.
Both share overlapping numeric signal IDs (e.g. ``10001``, ``10002``, ``19999``),
so normalization disambiguates them using each object's ``dnId``.
"""

import logging
import time
from typing import Any

from .charger_control import read_control
from .charger_settings import ChargerSettings
from .common import is_missing_value, parse_float_or_raw

_LOGGER = logging.getLogger(__name__)

CAR_CHARGER_KEY_MAP = {
    10001: "connector_number",
    10002: "connector_type",
    10003: "rated_output_power",
    10004: "status",
    455780004: "relay_status",
    455780005: "connector_temp",
    455780006: "phase_a_voltage",
    10032: "phase_a_current",
    10033: "phase_c_current",
    10034: "phase_b_current",
    10013: "output_power",
    455780014: "pwm_duty",
    10023: "connector_lock",
    455780020: "working_mode",
    10029: "departure_time",
    10030: "planned_charge_energy",
    19999: "connection_status",
    10036: "charging_duration",
    10035: "energy_charged",
    455770003: "serial_number",
    455770005: "phase_a_voltage",
    455770006: "phase_b_voltage",
    455770007: "phase_c_voltage",
    10007: "model",
    10008: "total_energy",
    455770010: "charger_temp",
    10010: "port_count",
    10012: "bluetooth_name",
}

# Distinguish the mapping from the old code const.py
CHARGING_PILE_SIGNALS = {
    10001: "connector_number",
    10002: "connector_type",
    10003: "rated_output_power",
    10004: "status",
    455780004: "relay_status",
    455780005: "connector_temp",
    10032: "phase_a_current",
    10033: "phase_c_current",
    10034: "phase_b_current",
    10013: "output_power",
    455780014: "pwm_duty",
    10023: "connector_lock",
    455780020: "working_mode",
    10029: "departure_time",
    10030: "planned_charge_energy",
    19999: "connection_status",
    10036: "charging_duration",
    10035: "energy_charged",
}

CHARGER_DEVICE_SIGNALS = {
    10001: "fw_version",
    10002: "hw_version",
    455770003: "serial_number",
    10003: "rated_power",
    455770005: "phase_a_voltage",
    455770006: "phase_b_voltage",
    455770007: "phase_c_voltage",
    10007: "model",
    10008: "total_energy",
    455770010: "charger_temp",
    10010: "port_count",
    10012: "bluetooth_name",
    19999: "device_status",
}


def _dn_id(value: Any) -> str | None:
    """Compare numeric and text IDs consistently without stringifying missing IDs."""
    return None if is_missing_value(value) else str(value)


def normalize_car_charger_values(raw_data: dict, id_map: dict) -> dict[str, Any]:
    """Normalize connector and charger-device signal lists into semantic keys.

    ``id_map`` maps ``dn_id_1`` (connector) and ``dn_id_2`` (charger device) so
    colliding signal IDs (10001-10003, 19999) route to the right descriptor key.
    """
    values: dict[str, Any] = {}

    dn_id_1 = _dn_id(id_map.get("dn_id_1"))  # Connector
    dn_id_2 = _dn_id(id_map.get("dn_id_2"))  # Device

    # Only use the combined fallback for responses without identifiable groups.
    has_requested_group = any(
        str(group) in (dn_id_1, dn_id_2) and isinstance(signals, list)
        for group, signals in raw_data.items()
    )

    for signal_type_id_str, signals_list in raw_data.items():
        if not isinstance(signals_list, list):
            continue

        signal_type_id = str(signal_type_id_str)

        if signal_type_id == dn_id_1:
            signal_map = CHARGING_PILE_SIGNALS
        elif signal_type_id == dn_id_2:
            signal_map = CHARGER_DEVICE_SIGNALS
        elif has_requested_group:
            continue
        else:
            signal_map = {**CHARGING_PILE_SIGNALS, **CHARGER_DEVICE_SIGNALS}

        for signal in signals_list:
            signal_id = signal.get("id")
            if signal_id is None:
                continue

            try:
                sig_id_int = int(signal_id)
            except (TypeError, ValueError):
                continue

            key = signal_map.get(sig_id_int)
            if not key:
                continue

            # ``realValue`` holds the human-readable enum label when present;
            # ``value`` holds the raw enum code.
            raw_value = signal.get("realValue", signal.get("value"))
            values[key] = (
                None if is_missing_value(raw_value) else parse_float_or_raw(raw_value)
            )

    return values


async def get_car_charger_data(
    client: Any,
    device_dn: str,
    device_name: str,
    device_id: str,
    *,
    settings: ChargerSettings | None = None,
    control: bool = False,
) -> dict:
    """Fetch car charger connector/device IDs and realtime telemetry."""
    url = "/rest/dp/pvms/organization/v1/tree"
    payload = {
        "parentDn": device_dn,
        "treeDepth": "device",
        "pageParam": {"needPage": True},
        "filterCond": {"nameType": "device", "mocIdInclude": [60081]},
        "displayCond": {"self": False, "status": True},
    }

    tree_res = await client.post(url, json=payload)
    dn_id_1 = None
    if tree_res and "childList" in tree_res and tree_res["childList"]:
        dn_id_1 = _dn_id(tree_res["childList"][0].get("elementId"))

    url_mo = "/rest/pvms/web/device/v1/mo-details"
    params = {"dn": device_dn, "_": round(time.time() * 1000)}
    mo_res = await client.get(url_mo, params=params)
    dn_id_2 = None
    if mo_res and "data" in mo_res:
        dn_id_2 = _dn_id(mo_res.get("data", {}).get("mo", {}).get("dnId"))

    values: dict[str, Any] = {}
    controllable = False
    if dn_id_1 and dn_id_2:
        url_rt = "/rest/neteco/web/homemgr/v1/device/get-realtime-info"
        payload_rt = {
            "conditions": [
                {"dnId": dn_id_1, "queryAll": True},
                {"dnId": dn_id_2, "queryAll": True},
            ]
        }
        rt_res = await client.post(url_rt, json=payload_rt)
        if rt_res:
            values = normalize_car_charger_values(
                rt_res, {"dn_id_1": dn_id_1, "dn_id_2": dn_id_2}
            )

        if settings is not None and len(tree_res["childList"]) == 1:
            values.update(await settings.read(client, device_dn, dn_id_2, dn_id_1))

        # With several connectors it is unclear which one a command would reach.
        if control and dn_id_1 != dn_id_2 and len(tree_res["childList"]) == 1:
            controllable = True
            values.update(await read_control(client, dn_id_2, dn_id_1))

    # Prefer the hardware ESN (signal 455770003) over the opaque NE=... DN as
    # canonical device_id, and pop it so it does not become a duplicate sensor.
    esn = values.pop("serial_number", None)
    if esn:
        device_id = esn

    # History requires the discovered elementDn. The numeric group ID can differ.
    connector_dn = None
    if dn_id_1 and dn_id_2 and dn_id_1 != dn_id_2 and len(tree_res["childList"]) == 1:
        child = tree_res["childList"][0]
        dn = child.get("elementDn")
        if isinstance(dn, str) and dn.strip() and dn != device_dn:
            connector_dn = dn

    return {
        "device_type": "car_charger",
        "connector_dn": connector_dn,
        "charger_id": dn_id_2 if controllable else None,
        "connector_id": dn_id_1 if controllable else None,
        "device_name": device_name,
        "device_id": device_id,
        "values": values,
    }
