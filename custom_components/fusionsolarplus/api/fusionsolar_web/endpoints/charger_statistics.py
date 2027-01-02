"""How much the wallbox has charged: today, this month and the last charge."""

from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

from ..exceptions import FusionSolarException, PermissionDeniedException

_LOGGER = logging.getLogger(__name__)

_TODAY = "/rest/dp/pvms/pvmswebsite/v1/hems/smart-load-realtime"
_RECORDS = "/rest/neteco/web/homemgr/v2/charger/list-charge-record"
_TIMEOUT = aiohttp.ClientTimeout(total=15)
_TTL = 300
_DENIED_TTL = 3600
_PAGE_SIZE = 100
_MAX_PAGES = 5
_LOOKBACK = timedelta(days=60)
# Released but never really charging, such as a cancelled ride.
_MIN_KWH = 0.1

# Seen in a real history next to the settings that were active at the time.
_MODES = {0: "Normal", 1: "PV surplus", 2: "Next ride"}


def _energy(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def summarize_records(
    records: list[dict[str, Any]], now: datetime, zone: ZoneInfo
) -> dict[str, Any]:
    """Sum up the month and describe the newest real charge."""
    month_start = now.astimezone(zone).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    month = 0.0
    last: tuple[datetime, dict[str, Any], float] | None = None
    for record in records:
        energy = _energy(record.get("totalPower"))
        try:
            start = datetime.fromtimestamp(int(record["startTime"]), zone)
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        if energy is None:
            continue
        if start >= month_start:
            month += energy
        if energy >= _MIN_KWH and (last is None or start > last[0]):
            last = (start, record, energy)

    values: dict[str, Any] = {"charged_this_month": round(month, 3)}
    if last:
        start, record, energy = last
        values["last_charge_energy"] = energy
        values["last_charge_start"] = start
        mode = record.get("chargeMode")
        values["last_charge_mode"] = _MODES.get(mode, f"Code {mode}")
        try:
            values["last_charge_end"] = datetime.fromtimestamp(
                int(record["stopTime"]), zone
            )
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            pass
    return values


class ChargerStatistics:
    """Read the statistics. The history changes rarely and is cached."""

    def __init__(self) -> None:
        """Start with an empty cache."""
        self._history: dict[str, tuple[float, dict[str, Any]]] = {}
        self._today_blocked: dict[str, float] = {}

    async def read(
        self, client: Any, device_dn: str, charger: str, zone: ZoneInfo
    ) -> dict[str, Any]:
        """Return everything that is available. Failures never stop the telemetry."""
        return {
            **await self._read_today(client, device_dn),
            **await self._read_history(client, charger, zone),
        }

    async def _read_today(self, client: Any, device_dn: str) -> dict[str, Any]:
        if time.monotonic() < self._today_blocked.get(device_dn, 0):
            return {}
        try:
            body = await client.get(
                _TODAY, params={"deviceDn": device_dn}, timeout=_TIMEOUT
            )
        except PermissionDeniedException:
            self._today_blocked[device_dn] = time.monotonic() + _DENIED_TTL
            return {}
        except (FusionSolarException, aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("Energy charged today unavailable: %s", err)
            return {}
        data = body.get("data") if isinstance(body, dict) else None
        energy = (
            _energy(data.get("todayElectricQuantity"))
            if isinstance(data, dict)
            else None
        )
        return {} if energy is None else {"charged_today": energy}

    async def _read_history(
        self, client: Any, charger: str, zone: ZoneInfo
    ) -> dict[str, Any]:
        cached = self._history.get(charger)
        if cached and time.monotonic() < cached[0]:
            return cached[1]
        values = cached[1] if cached else {}
        ttl = _TTL
        try:
            now = datetime.now(zone)
            values = summarize_records(
                await self._fetch_records(client, charger, now, zone), now, zone
            )
        except PermissionDeniedException:
            ttl = _DENIED_TTL
        except (FusionSolarException, aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("Charge history unavailable: %s", err)
        self._history[charger] = (time.monotonic() + ttl, values)
        return values

    @staticmethod
    async def _fetch_records(
        client: Any, charger: str, now: datetime, zone: ZoneInfo
    ) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for page in range(1, _MAX_PAGES + 1):
            body = await client.post(
                _RECORDS,
                json={
                    "startTime": str(int((now - _LOOKBACK).timestamp())),
                    "endTime": str(int(now.timestamp())),
                    "dnId": int(charger),
                    "pageNo": page,
                    "pageSize": _PAGE_SIZE,
                    "timeZoneId": zone.key,
                },
                timeout=_TIMEOUT,
            )
            data = body.get("data") if isinstance(body, dict) else None
            rows = data.get("records") if isinstance(data, dict) else None
            if not isinstance(rows, list) or str(body.get("code", 0)) != "0":
                raise FusionSolarException("No charge history in the reply.")
            records += [row for row in rows if isinstance(row, dict)]
            if len(rows) < _PAGE_SIZE:
                break
        return records
