"""Read selected Wallbox settings without exposing the full device configuration."""

import logging
import math
import time
from typing import Any

import aiohttp

from ..exceptions import FusionSolarException

_LOGGER = logging.getLogger(__name__)
_PATH = "/rest/neteco/web/homemgr/v1/device/get-config-info"
_TTL = 300

# Signal ownership matters: the same ID can mean different things on each object.
_CHARGER = {
    20001: ("dynamic_power_limit", "kW"),
    538976598: ("fixed_power_limit", "kW"),
}
_CONNECTOR = {
    20002: ("configured_working_mode", None),
    20003: ("maximum_charge_current", "A"),
    20004: ("automatic_phase_switching", None),
    20005: ("connector_locking_mode", None),
    20006: ("pv_grid_power_limit", "kW"),
    20007: ("pv_start_threshold", "kW"),
    538976529: ("dynamic_charge_power_enabled", None),
}
_ENABLED = {0: "Disabled", 1: "Enabled"}
_LABELS = {
    20002: {0: "Normal", 1: "PV preferred"},
    20004: _ENABLED,
    20005: {0: "Always", 1: "While charging", 2: "After plug-in"},
    538976529: _ENABLED,
}


def _parse_group(rows: Any, signals: dict) -> dict[str, Any]:
    """Only keep unambiguous numeric values or known enum codes."""
    values = {}
    if not isinstance(rows, list):
        return values
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            sid = int(str(row.get("id")))
        except ValueError:
            continue
        if sid not in signals:
            continue
        key, unit = signals[sid]
        if sid in seen:
            values.pop(key, None)
            continue
        seen.add(sid)
        try:
            value = float(str(row.get("value")))
        except ValueError:
            continue
        if not math.isfinite(value) or value < 0:
            continue
        if unit is None:
            if value in _LABELS[sid]:
                values[key] = _LABELS[sid][value]
        elif row.get("unit") in (None, "", unit):
            values[key] = value
    return values


class ChargerSettings:
    """Cache settings per coordinator, including unsuccessful reads."""

    def __init__(self) -> None:
        self._cache: dict[str, tuple[tuple[str, str], float, dict]] = {}

    def invalidate(self) -> None:
        """Forget cached settings after a write."""
        self._cache.clear()

    async def read(
        self, client: Any, device_dn: str, charger: str, connector: str
    ) -> dict:
        """Read only the two objects used for this charger's telemetry."""
        pair = (charger, connector)
        if (
            not all(
                s.isascii() and s.isdecimal() and not s.startswith("0") for s in pair
            )
            or charger == connector
        ):
            return {}
        now = time.monotonic()
        cached = self._cache.get(device_dn)
        if cached and cached[0] == pair and now < cached[1]:
            return cached[2]

        values = {}
        # The portal uses POST for this read. Never request network or credential fields.
        try:
            data = await client.post(
                _PATH,
                json={
                    "conditions": [
                        {"dnId": dn, "queryAll": False, "signals": list(signals)}
                        for dn, signals in (
                            (charger, _CHARGER),
                            (connector, _CONNECTOR),
                        )
                    ],
                    "verbose": True,
                },
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=5),
            )
        except (FusionSolarException, aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("Wallbox settings unavailable (%s)", type(err).__name__)
        else:
            if isinstance(data, dict) and data.get("success") is not False:
                values.update(_parse_group(data.get(charger), _CHARGER))
                values.update(_parse_group(data.get(connector), _CONNECTOR))

        self._cache[device_dn] = (pair, now + _TTL, values)
        return values
