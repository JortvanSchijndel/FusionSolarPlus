"""Plant (station) discovery and overview telemetry endpoints.

Provides station listing, recursive device tree discovery (``device-list`` plus
``children-list`` for sub-devices attached to dongles/EMMAs), and plant-level
KPI, energy-flow, and multi-period energy-balance aggregation.
"""

import asyncio
import logging
import math
import time
from datetime import UTC, datetime
from typing import Any

from ..exceptions import FusionSolarException
from .common import is_api_success, is_missing_value, parse_float_or_raw

_LOGGER = logging.getLogger(__name__)


async def get_station_list(client: Any) -> list:
    """Return the list of plants (stations) accessible to the logged-in account."""
    query_time = round(time.time() * 1000)
    page = 1
    plants = []
    seen_dns: set[str] = set()
    total = None
    while True:
        response = await client.post(
            "/rest/pvms/web/station/v1/station/station-list",
            json={
                "curPage": page,
                "pageSize": 100,
                "gridConnectedTime": "",
                "queryTime": query_time,
                "timeZone": 2,
                "sortId": "createTime",
                "sortDir": "DESC",
                "locale": "en_US",
            },
        )

        if not is_api_success(response):
            raise FusionSolarException(f"Failed to retrieve station list page {page}")

        data = response.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("list"), list):
            raise FusionSolarException(f"Invalid station list page {page}")

        # Some servers return fewer rows than requested. Use the first
        # page's total, keeping the single-page behavior when it is absent.
        if page == 1 and data.get("total") is not None:
            count = data["total"]
            if isinstance(count, str) and count.isdecimal():
                count = int(count)
            if type(count) is not int or count < 0:
                raise FusionSolarException("Invalid station count")
            total = count

        before = len(plants)
        for station in data["list"]:
            dn = station.get("dn") if isinstance(station, dict) else None
            if not isinstance(dn, str) or not dn:
                raise FusionSolarException(f"Invalid station on page {page}")
            if dn not in seen_dns:
                seen_dns.add(dn)
                plants.append(station)

        if total is None or len(plants) >= total:
            break
        # Never loop on a repeated page or offer a partial list for migration.
        if len(plants) == before:
            raise FusionSolarException(f"Incomplete station list on page {page}")
        page += 1

    _LOGGER.debug("Retrieved %s plants from station-list", len(plants))
    return plants


async def get_devices_for_plant(client: Any, plant_id: str) -> list[dict]:
    """Discover all devices belonging to ``plant_id``, walking child trees recursively."""
    params = {
        "conditionParams.parentDn": plant_id,
        "conditionParams.mocTypes": "20815,20816,20819,20822,50017,60066,60014,60015,23037,60080,20817,20851",
        "_": round(time.time() * 1000),
    }

    data = await client.get(
        "/rest/neteco/web/config/device/v1/device-list",
        params=params,
    )

    if not is_api_success(data):
        _LOGGER.error(
            "Failed to retrieve devices for plant %s. Response: %s", plant_id, data
        )
        raise FusionSolarException(
            f"Failed to retrieve devices for plant {plant_id}. Response: {data}"
        )

    devices: list[dict[str, Any]] = []
    seen_dns: set[str] = set()
    raw_devices = data.get("data", [])
    _LOGGER.debug("Found %s raw devices for plant %s", len(raw_devices), plant_id)

    def _parse_device(raw_device: dict[str, Any]) -> dict[str, Any]:
        """Extract normalized device metadata from a FusionSolar tree node."""
        param_values = raw_device.get("paramValues", {}) or {}
        return {
            "type": raw_device.get("mocTypeName"),
            "deviceDn": raw_device.get("dn"),
            "name": raw_device.get("name") or raw_device.get("fdName") or "Unknown",
            "device_id": raw_device.get("esnCode") or raw_device.get("dn"),
            "model": param_values.get("50009") or param_values.get("10000"),
            "sw_version": param_values.get("50010"),
            "sn": param_values.get("50012") or param_values.get("10002"),
        }

    async def _fetch_children(parent_dn: str) -> None:
        """Recursively fetch child devices under a parent DN (e.g. dongle/EMMA)."""
        child_params = {
            "conditionParams.parentDn": parent_dn,
            "conditionParams.curPage": 0,
            "conditionParams.recordperpage": 500,
            "conditionParams.signals": (
                "20010,50012,10008,10007,10009,19999,10041,20004,50009,50010,"
                "10015,25060,10005,12413,10022,10002,10020,10030,10010"
            ),
            "conditionParams.mocTypes": (
                "20814,20815,20816,50017,60022,60066,60014,60015,23037,20868"
            ),
            "_": round(time.time() * 1000),
        }
        try:
            child_resp = await client.get(
                "/rest/neteco/web/config/device/v1/children-list",
                params=child_params,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Failed to fetch children-list for %s: %s", parent_dn, err)
            return

        if not is_api_success(child_resp):
            return

        for child in child_resp.get("data", []) or []:
            child_dn = child.get("dn")
            if child_dn and child_dn in seen_dns:
                continue
            if child_dn:
                seen_dns.add(child_dn)
            devices.append(_parse_device(child))
            if child.get("hasChild") and child_dn:
                await _fetch_children(child_dn)

    for device in raw_devices:
        dev_dn = device.get("dn")
        if dev_dn:
            if dev_dn in seen_dns:
                continue
            seen_dns.add(dev_dn)
        devices.append(_parse_device(device))
        if device.get("hasChild") and dev_dn:
            await _fetch_children(dev_dn)

    return devices


def _finite_power(raw: Any) -> float | None:
    """Preserve zero but reject invalid samples before calculating net power."""
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def _battery_flow_power(battery: dict, links: list[dict]) -> float | None:
    """Use the direction of active battery links to sign the node magnitude."""
    value = _finite_power(battery.get("value"))
    if value is None or value == 0:
        return value

    battery_id = battery.get("id")
    if not battery_id:
        return None

    directions = set()
    for link in links:
        source, target = link.get("fromNode"), link.get("toNode")
        if (
            link.get("flowing") != "FORWARD"
            or not source
            or not target
            or source == target
        ):
            continue
        if source == battery_id:
            directions.add(1)
        elif target == battery_id:
            directions.add(-1)
    if len(directions) != 1:
        return None
    return directions.pop() * abs(value)


def _grid_power(grid: dict, meter: dict, links: list[dict]) -> float | None:
    """Read signed kW from the meter link or, without a meter, the grid node."""
    grid_id = grid.get("id")
    if not grid_id:
        return None

    for link in links:
        source, target = link.get("fromNode"), link.get("toNode")
        if (
            not source
            or not target
            or source == target
            or grid_id not in (source, target)
        ):
            continue
        if meter:
            meter_id = meter.get("id")
            if not meter_id or meter_id not in (source, target):
                continue
            description = link.get("description")
            reading = (
                description.get("value") if isinstance(description, dict) else None
            )
            if not isinstance(reading, str) or " " not in reading:
                continue
            raw = reading.split(" ", 1)[0]
        else:
            if link.get("flowing") != "FORWARD":
                continue
            raw = grid.get("value")

        if isinstance(raw, bool) or is_missing_value(raw):
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(value):
            if abs(value) < 1e-3:
                return 0.0
            return -value if target == grid_id else value
    return None


async def get_plant_data(client: Any, plant_id: str, plant_name: str) -> dict:
    """Retrieve current plant KPI and energy flow data."""
    ts = round(time.time() * 1000)

    url_kpi = "/rest/pvms/web/station/v1/overview/station-real-kpi"
    params_kpi = {
        "stationDn": plant_id,
        "clientTime": ts,
        "timeZone": 1,
        "_": ts,
    }
    power_obj = await client.get(url_kpi, params=params_kpi)

    if not power_obj or "data" not in power_obj:
        _LOGGER.warning("Failed to retrieve plant KPI data for %s", plant_id)
        power_obj = {"data": {}}

    today = datetime.now(UTC).astimezone()
    query_time = int(
        today.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000
    )
    date_str = today.strftime("%Y-%m-%d 00:00:00")

    url_energy = "/rest/pvms/web/station/v3/overview/energy-balance"
    params_energy = {
        "stationDn": plant_id,
        "timeDim": 2,
        "timeZone": 1.0,
        "timeZoneStr": today.tzname() or "UTC",
        "queryTime": query_time,
        "dateStr": date_str,
        "_": ts,
    }
    energy_obj = await client.get(url_energy, params=params_energy)

    if not energy_obj or "data" not in energy_obj:
        _LOGGER.warning("Failed to retrieve plant energy balance data for %s", plant_id)
        energy_obj = {"data": {}}

    data = power_obj.get("data", {})
    energy = energy_obj.get("data", {})

    url_flow = "/rest/pvms/web/station/v3/overview/energy-flow"
    params_flow = {"stationDn": plant_id, "featureId": "aifc", "_": ts}
    flow_data = await client.get(url_flow, params=params_flow)

    flow_payload = flow_data.get("data") if isinstance(flow_data, dict) else None
    flow = flow_payload.get("flow") if isinstance(flow_payload, dict) else None
    if isinstance(flow, dict):
        nodes = flow.get("nodes")
        links = flow.get("links")
        nodes = (
            [n for n in nodes if isinstance(n, dict)] if isinstance(nodes, list) else []
        )
        links = (
            [link for link in links if isinstance(link, dict)]
            if isinstance(links, list)
            else []
        )

        def node(name: str) -> dict:
            return next((n for n in nodes if n.get("name") == name), {})

        data["flow_solar_power"] = node("neteco.pvms.devTypeLangKey.string").get(
            "value"
        )
        data["flow_battery_power"] = _battery_flow_power(
            node("neteco.pvms.devTypeLangKey.energy_store"), links
        )
        data["flow_load_power"] = node("neteco.pvms.KPI.kpiView.electricalLoad").get(
            "value"
        )

        grid = node("neteco.pvms.partials.main.dm.detailInfo.curInfo.grid")
        meter = node("neteco.pvms.devTypeLangKey.meter")
        grid_power = _grid_power(grid, meter, links)
        if grid_power is not None:
            data["flow_grid_power"] = grid_power

    # Home Assistant expects positive discharge and negative charge (kW).
    measurement_times = energy.get("xAxis") or []
    charge_series = energy.get("chargePower") or []
    discharge_series = energy.get("dischargePower") or []

    last_common_index = None
    for index in range(len(measurement_times) - 1, -1, -1):
        charge_raw = charge_series[index] if index < len(charge_series) else "--"
        discharge_raw = (
            discharge_series[index] if index < len(discharge_series) else "--"
        )
        if charge_raw != "--" and discharge_raw != "--":
            last_common_index = index
            break

    if last_common_index is not None:
        charge = _finite_power(charge_series[last_common_index])
        discharge = _finite_power(discharge_series[last_common_index])
        # Each series is a magnitude. Keep the flow fallback for invalid pairs.
        if charge is not None and discharge is not None and min(charge, discharge) >= 0:
            data["flow_battery_power"] = discharge - charge

    has_meter = bool(energy.get("existMeter", False))

    # Keys only meaningful when a revenue/consumption meter is installed
    meter_only_keys = {
        "totalGridImportEnergy",
        "totalConsumptionEnergy",
        "pvSelfConsumptionEnergy",
        "gridImportRatio",
        "pvSelfConsumptionRatio",
        "pvSelfConsumptionRatioByProduction",
        "dailyUseEnergy",
        "flow_load_power",
    }
    meter_only_suffixes = (
        "grid_import_energy",
        "consumption_energy",
        "pv_self_consumption_energy",
        "grid_import_ratio",
        "self_consumption_ratio",
        "self_consumption_ratio_by_production",
        "generator_ratio",
        "business_generator_ratio",
    )

    data.update(
        {
            "totalSelfUseEnergy": energy.get("totalSelfUsePower"),
            "totalFeedInEnergy": energy.get("totalOnGridPower"),
            "totalGridImportEnergy": energy.get("totalBuyPower"),
            "totalConsumptionEnergy": energy.get("totalUsePower"),
            "pvSelfConsumptionEnergy": energy.get("selfProvide"),
            "gridImportRatio": energy.get("buyPowerRatio"),
            "pvSelfConsumptionRatio": energy.get("selfUsePowerRatioByUse"),
            "pvSelfConsumptionRatioByProduction": energy.get(
                "selfUsePowerRatioByProduct"
            ),
            "daily_production_energy": energy.get("totalProductPower"),
            "daily_feed_in_ratio": energy.get("onGridPowerRatio"),
            "daily_generator_energy": energy.get("totalGeneratorPower"),
            "daily_business_generator_energy": energy.get(
                "totalBusinessGeneratorPower"
            ),
            "daily_generator_ratio": energy.get("generatorEnergyRatioByUse"),
            "daily_business_generator_ratio": energy.get(
                "businessGeneratorEnergyRatioByUse"
            ),
        }
    )

    # Fetch energy balance for timeDim 3 (Previous Month), 4 (Month), 5 (Year), 6 (Lifetime)
    period_dims = (
        (3, "prev_month"),
        (4, "month"),
        (5, "year"),
        (6, "lifetime"),
    )

    async def _fetch_energy_dim(dim: int) -> dict[str, Any]:
        """Fetch energy-balance totals for a single ``timeDim`` (3..6)."""
        resp = await client.get(
            url_energy,
            params={
                "stationDn": plant_id,
                "timeDim": dim,
                "timeZone": 1.0,
                "timeZoneStr": today.tzname() or "UTC",
                "queryTime": query_time,
                "dateStr": date_str,
                "_": ts,
            },
        )
        if resp and isinstance(resp, dict):
            return resp.get("data") or {}
        return {}

    period_results = await asyncio.gather(
        *(_fetch_energy_dim(dim) for dim, _ in period_dims),
        return_exceptions=True,
    )

    energy_balance_field_map = {
        "totalProductPower": "production_energy",
        "totalSelfUsePower": "self_use_energy",
        "totalOnGridPower": "feed_in_energy",
        "totalBuyPower": "grid_import_energy",
        "totalUsePower": "consumption_energy",
        "selfProvide": "pv_self_consumption_energy",
        "totalGeneratorPower": "generator_energy",
        "totalBusinessGeneratorPower": "business_generator_energy",
        "onGridPowerRatio": "feed_in_ratio",
        "buyPowerRatio": "grid_import_ratio",
        "selfUsePowerRatioByUse": "self_consumption_ratio",
        "selfUsePowerRatioByProduct": "self_consumption_ratio_by_production",
        "generatorEnergyRatioByUse": "generator_ratio",
        "businessGeneratorEnergyRatioByUse": "business_generator_ratio",
    }

    for (_dim, prefix), period_data in zip(period_dims, period_results, strict=True):
        if isinstance(period_data, Exception) or not isinstance(period_data, dict):
            continue
        if period_data.get("existMeter") is True:
            has_meter = True
        for api_key, suffix in energy_balance_field_map.items():
            if api_key in period_data:
                data[f"{prefix}_{suffix}"] = period_data.get(api_key)

    values: dict[str, Any] = {}
    for key, value in list(data.items()):
        # Internal existence flags are not sensors
        if key.startswith("exist"):
            continue
        # Drop meter-dependent keys when no meter is installed
        if not has_meter and (
            key in meter_only_keys or key.endswith(meter_only_suffixes)
        ):
            continue
        if is_missing_value(value):
            # Omit so the entity simply isn't created
            continue
        values[key] = parse_float_or_raw(value)

    return {
        "device_type": "plant",
        "device_name": plant_name,
        "device_id": plant_id,
        # currency is metadata, not a sensor value — passed separately so the
        # income sensor can resolve the correct ISO 4217 unit at runtime.
        "currency": data.get("currency") or energy.get("currency"),
        "values": values,
    }
