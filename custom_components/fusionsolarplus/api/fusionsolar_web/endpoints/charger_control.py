"""Wallbox control: PV surplus, start/stop, cable lock and the next ride.

Requests were captured from the FusionSolar app. ``set-config-info`` and the
start/stop requests were first implemented by Matthias2703 in the
``feature/charger-control`` fork of FusionSolarPlus (GPL-3.0) and ported to v3.

Two objects are involved and must not be mixed up: the *connector* owns the
working mode, cable lock and dynamic power; the *charger* owns the charge
status, start/stop and the next ride.
"""

from __future__ import annotations

import json
import logging
import math
from datetime import UTC, datetime
from typing import Any

import aiohttp

from ..exceptions import FusionSolarException, PermissionDeniedException

_LOGGER = logging.getLogger(__name__)
_DENIED_LOGGED: set[tuple[str, str]] = set()

_BASE = "/rest/neteco/web/homemgr/v1"
_GET_CONFIG = f"{_BASE}/device/get-config-info"
_SET_CONFIG = f"{_BASE}/device/set-config-info"
_STATUS = f"{_BASE}/charger/status/charge-status"
_START = f"{_BASE}/charger/charge/start-charge"
_STOP = f"{_BASE}/charger/charge/stop-charge"
_NEXT_TRIP = f"{_BASE}/charger/plan/next-trip"
_TIMEOUT = aiohttp.ClientTimeout(total=15)
_GUN = 1

SIGNAL_PV_SURPLUS = 20002
SIGNAL_CABLE_LOCK = 20005
SIGNAL_DYNAMIC_POWER = 538976529

# Nothing outside this list can ever be written. The power limit (20001) is
# left out on purpose: lowering it made the cloud delete saved schedules.
WRITABLE: dict[int, tuple[str, frozenset[str]]] = {
    SIGNAL_PV_SURPLUS: ("ctl_pv_surplus", frozenset({"0", "1"})),
    SIGNAL_CABLE_LOCK: ("ctl_cable_lock", frozenset({"0", "1", "2"})),
    SIGNAL_DYNAMIC_POWER: ("ctl_dynamic_power", frozenset({"0", "1"})),
}

# Labels come from signal 2101519. Codes 1, 8 and 10 were seen on a real charger.
# 10 also shows up while waiting for a saved plan, hence the neutral wording.
CHARGE_STATUS = {
    0: "No vehicle connected",
    1: "Standby",
    2: "Waiting for timed charging",
    3: "Charging",
    4: "Charging ending",
    5: "Faulty",
    6: "Waiting for scheduled charging",
    7: "Upgrading",
    8: "Charging starting",
    9: "Alarm",
    10: "Waiting for PV power or plan",
    11: "Charging from PV",
}
# Charging, or released and waiting to charge.
ACTIVE_STATUS = frozenset({2, 3, 6, 8, 10, 11})
TRANSITIONAL_STATUS = frozenset({4, 8})

MIN_TRIP_KWH = 1.0
MAX_TRIP_KWH = 150.0


def _checked(body: Any) -> Any:
    """Raise for failures that the cloud reports inside an HTTP 200 body."""
    if isinstance(body, (bytes, str)):
        # A successful write has an empty body. An HTML page is a login redirect.
        if body.strip():
            raise FusionSolarException("Unexpected non-JSON reply from the portal.")
        return None
    if isinstance(body, dict):
        if body.get("exceptionId"):
            raise FusionSolarException(f"Portal error {body['exceptionId']}")
        if body.get("success") is False:
            raise FusionSolarException("The portal rejected the request.")
        if "code" in body and str(body["code"]) != "0":
            raise FusionSolarException(f"Portal error code {body['code']}")
    return body


def _dn(value: str) -> int:
    return int(value)


async def read_signals(client: Any, connector: str) -> dict[str, str]:
    """Read the writable settings as raw codes."""
    body = _checked(
        await client.post(
            _GET_CONFIG,
            json={
                "conditions": [
                    {
                        "dnId": _dn(connector),
                        "queryAll": 0,
                        "signals": list(WRITABLE),
                    }
                ]
            },
            timeout=_TIMEOUT,
        )
    )
    rows = body.get(str(connector)) if isinstance(body, dict) else None
    values: dict[str, str] = {}
    for row in rows if isinstance(rows, list) else []:
        try:
            key, allowed = WRITABLE[int(row["id"])]
            code = str(int(float(row["value"])))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if code in allowed:
            values[key] = code
    return values


async def read_charge_status(client: Any, charger: str, *, live: bool = False) -> int:
    """Read the numeric charge status."""
    body = _checked(
        await client.post(
            _STATUS,
            json={
                "gunNumber": _GUN,
                "needRealTimeStatus": live,
                "dnId": _dn(charger),
            },
            timeout=_TIMEOUT,
        )
    )
    try:
        return int(body["chargeStatus"])
    except (KeyError, TypeError, ValueError) as err:
        raise FusionSolarException("No charge status in the reply.") from err


async def read_next_trip(client: Any, charger: str) -> dict[str, Any]:
    """Read the stored ride. It can lie in the past, the cloud keeps the last one."""
    body = _checked(
        await client.get(_NEXT_TRIP, params={"dnId": charger}, timeout=_TIMEOUT)
    )
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, dict):
        raise FusionSolarException("No next ride in the reply.")
    result: dict[str, Any] = {"supported": data.get("isSupportNextTrip") is not False}
    try:
        stamp = int(data["nextTripTime"])
        if stamp > 0:
            result["time"] = datetime.fromtimestamp(stamp, UTC)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        pass
    try:
        energy = float(data["chargingEnergy"])
        if math.isfinite(energy) and energy >= 0:
            result["energy"] = energy
    except (KeyError, TypeError, ValueError):
        pass
    return result


async def read_control(
    client: Any, charger: str, connector: str, *, live: bool = False
) -> dict[str, Any]:
    """Read everything the control entities need. Each part may fail on its own."""
    values: dict[str, Any] = {}
    for name, read in (
        ("settings", lambda: read_signals(client, connector)),
        ("charge status", lambda: read_charge_status(client, charger, live=live)),
        ("next ride", lambda: read_next_trip(client, charger)),
    ):
        try:
            result = await read()
            _DENIED_LOGGED.discard((charger, name))
        except PermissionDeniedException:
            if (charger, name) not in _DENIED_LOGGED:
                _DENIED_LOGGED.add((charger, name))
                _LOGGER.warning(
                    "This FusionSolar account may not read the wallbox's %s. "
                    "Use the account that works in the FusionSolar app",
                    name,
                )
            continue
        except (FusionSolarException, aiohttp.ClientError, TimeoutError) as err:
            # Telemetry must survive this, and a missing permission must not
            # trigger a new login on every poll.
            _LOGGER.debug("Wallbox %s unavailable: %s", name, err)
            continue
        if name == "settings":
            values.update(result)
        elif name == "charge status":
            values["ctl_charge_code"] = result
            values["charge_status"] = CHARGE_STATUS.get(result, f"Unknown ({result})")
        elif result["supported"]:
            values["ctl_next_trip"] = True
            if "time" in result:
                values["next_trip_time"] = result["time"]
            if "energy" in result:
                values["next_trip_energy"] = result["energy"]
    return values


async def write_signal(client: Any, connector: str, signal: int, value: str) -> None:
    """Write one allowed setting to the connector."""
    if signal not in WRITABLE or value not in WRITABLE[signal][1]:
        raise ValueError(f"Signal {signal}={value!r} is not writable")
    _checked(
        await client.post(
            _SET_CONFIG,
            json={
                "changeValues": [{"id": signal, "value": value}],
                "dnId": str(connector),
            },
            timeout=_TIMEOUT,
        )
    )


async def start_charge(client: Any, charger: str) -> None:
    """Send the app's start request."""
    _checked(
        await client.post(
            _START,
            json={"accountId": "", "gunNumber": _GUN, "dnId": _dn(charger)},
            timeout=_TIMEOUT,
        )
    )


async def stop_charge(client: Any, charger: str) -> None:
    """Send the app's stop request."""
    _checked(
        await client.post(
            _STOP,
            json={
                "gunNumber": _GUN,
                "orderNumber": None,
                "serialNumber": None,
                "dnId": _dn(charger),
            },
            timeout=_TIMEOUT,
        )
    )


async def write_next_trip(
    client: Any, charger: str, account: str, departure: datetime, energy: float
) -> None:
    """Store the next ride. This request is form encoded, unlike the others."""
    if departure.tzinfo is None:
        raise ValueError("departure needs a time zone")
    if not MIN_TRIP_KWH <= energy <= MAX_TRIP_KWH:
        raise ValueError(f"energy must be {MIN_TRIP_KWH:g}-{MAX_TRIP_KWH:g} kWh")
    body = _checked(
        await client.post(
            _NEXT_TRIP,
            data={
                "accountId": account,
                "chargingEnergy": str(float(energy)),
                "dnId": str(charger),
                "nextTripTime": str(int(departure.timestamp())),
            },
            timeout=_TIMEOUT,
        )
    )
    # Even an accepted ride came back with an exceptionId inside "description",
    # so that text is only logged. The caller confirms by reading the ride back.
    if isinstance(body, dict):
        _LOGGER.debug("Next ride reply: %s", json.dumps(body)[:300])
