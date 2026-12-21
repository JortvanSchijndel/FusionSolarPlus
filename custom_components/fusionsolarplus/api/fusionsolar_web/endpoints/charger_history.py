"""Read one day of connector history without changing live telemetry."""

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from ..exceptions import FusionSolarException
from ..http_client import FusionSolarHttpClient

_HISTORY = "/rest/pvms/web/device/v1/device-history-data"
# 30002 also says "Total Output Power" but can contain only placeholders.
_SIGNALS = {"30003": "total_energy_kwh", "30020": "output_power_kw"}


def _samples(response: dict, signal: str, day: date, zone: ZoneInfo) -> list[dict]:
    """Keep actual timestamps, including the offset during repeated local hours."""
    if not isinstance(response, dict) or response.get("success") is not True:
        raise FusionSolarException("The portal rejected the history request.")
    data = response.get("data")
    series = data.get(signal) if isinstance(data, dict) else None
    points = series.get("pmDataList") if isinstance(series, dict) else None
    if not isinstance(points, list):
        raise FusionSolarException("Missing charger history series.")

    readings = {}
    for point in points:
        if not isinstance(point, dict):
            continue
        value = point.get("counterValue")
        # Empty slots use the largest float. Zero is a valid idle reading.
        if type(value) not in (int, float) or not 0 <= value < 1e12:
            continue
        stamp = point.get("startTime")
        if type(stamp) is not int:
            continue
        try:
            local = datetime.fromtimestamp(stamp, zone)
        except (OverflowError, OSError, ValueError):
            continue
        if local.date() != day:
            continue
        if stamp in readings and readings[stamp] != value:
            raise FusionSolarException("Conflicting charger history readings.")
        readings[stamp] = value

    return [
        {"start": datetime.fromtimestamp(ts, zone).isoformat(), "value": readings[ts]}
        for ts in sorted(readings)
    ]


async def get_charger_history(
    client: FusionSolarHttpClient, connector_dn: str, day: date, zone: ZoneInfo
) -> dict:
    """Use local noon in milliseconds to select a day. Samples use seconds."""
    noon = datetime.combine(day, time(12), zone)
    result: dict = {"date": day.isoformat()}
    for signal, key in _SIGNALS.items():
        response = await client.get(
            _HISTORY,
            params={
                "deviceDn": connector_dn,
                "signalIds": signal,
                "date": int(noon.timestamp() * 1000),
            },
        )
        result[key] = _samples(response, signal, day, zone)
    return result
