"""Wallbox control: PV surplus, start/stop, cable lock and the next ride.

Requests were captured from the FusionSolar app. ``set-config-info`` and the
start/stop requests were first implemented by Matthias2703 in the
``feature/charger-control`` fork of FusionSolarPlus (GPL-3.0) and ported to v3.

Two objects are involved and must not be mixed up: the *connector* owns the
working mode, cable lock and dynamic power; the *charger* owns the charge
status, start/stop and the next ride.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
from collections.abc import Awaitable, Callable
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
_ARM = f"{_BASE}/charger/auth/confirm-auth"
_QUERY_PLAN = f"{_BASE}/charger/plan/query-plan"
_CONFIG_PLAN = f"{_BASE}/charger/plan/config-plan"
_TIMEOUT = aiohttp.ClientTimeout(total=15)
_GUN = 1
PLAN_PAUSE = 2.0
_PLAN_CHECKS = 4
_PLAN_FIELDS = frozenset(
    {
        "startTime",
        "stopTime",
        "chargeMode",
        "isRepeat",
        "isValid",
        "repeatPeriod",
        "maxChargePower",
    }
)

SIGNAL_PV_SURPLUS = 20002
SIGNAL_CABLE_LOCK = 20005
SIGNAL_DYNAMIC_POWER = 538976529
# On the charger, not on the connector. Read only, see below.
SIGNAL_POWER_LIMIT = 20001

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


def _power_limits(rows: Any) -> dict[str, float]:
    """Read the configured power limit and the lowest power that is allowed."""
    limits: dict[str, float] = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or str(row.get("id")) != str(SIGNAL_POWER_LIMIT):
            continue
        ranges = row.get("ranges")
        first = ranges[0] if isinstance(ranges, list) and ranges else None
        for key, raw in (
            ("ctl_power_limit", row.get("value")),
            (
                "ctl_power_min",
                first.get("minValue") if isinstance(first, dict) else None,
            ),
        ):
            try:
                number = float(raw)
            except (TypeError, ValueError):
                continue
            if math.isfinite(number) and number > 0:
                limits[key] = number
    return limits


async def read_signals(client: Any, charger: str, connector: str) -> dict[str, Any]:
    """Read the writable settings as raw codes, and the power limits."""
    body = _checked(
        await client.post(
            _GET_CONFIG,
            json={
                "conditions": [
                    {
                        "dnId": _dn(connector),
                        "queryAll": 0,
                        "signals": list(WRITABLE),
                    },
                    {
                        "dnId": _dn(charger),
                        "queryAll": 0,
                        "signals": [SIGNAL_POWER_LIMIT],
                    },
                ]
            },
            timeout=_TIMEOUT,
        )
    )
    body = body if isinstance(body, dict) else {}
    rows = body.get(str(connector))
    values: dict[str, Any] = {**_power_limits(body.get(str(charger)))}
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


def describe_status(code: int) -> dict[str, Any]:
    """Return the charge status as the values that the entities use."""
    return {
        "ctl_charge_code": code,
        "charge_status": CHARGE_STATUS.get(code, f"Unknown ({code})"),
    }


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


async def read_schedule(client: Any, charger: str) -> dict[str, Any]:
    """Read the mode (Laden or Geplantes Laden) and all saved windows."""
    body = _checked(
        await client.get(_QUERY_PLAN, params={"dnId": charger}, timeout=_TIMEOUT)
    )
    plans = body.get("plans") if isinstance(body, dict) else None
    if not isinstance(plans, list) or not all(isinstance(p, dict) for p in plans):
        raise FusionSolarException("No list of charging windows in the reply.")
    # Without any window the portal leaves switchOn out.
    if "switchOn" not in body and plans:
        raise FusionSolarException("The charging mode is missing in the reply.")
    return {
        "on": str(body.get("switchOn", 0)) in ("1", "True"),
        "plans": sorted(plans, key=_plan_order),
    }


def _plan_order(plan: dict[str, Any]) -> tuple[bool, int, str, str, str]:
    """Number windows consistently: the portal changes their order at times.

    Repeating windows come first, so that a one-time window does not change
    their numbers. The portal has no ID for a window that could be used instead.
    """
    start = str(plan.get("startTime"))
    rest = (start, str(plan.get("stopTime")), str(plan.get("repeatPeriod")))
    if plan.get("isRepeat"):
        return False, 0, *rest
    try:
        return True, _seconds(plan.get("startTime")), *rest
    except (TypeError, ValueError):
        return True, 0, *rest


def _seconds(value: Any) -> int:
    """One-time windows are read in milliseconds but have to be sent in seconds."""
    stamp = int(value)
    return stamp // 1000 if stamp > 10**11 else stamp


def encode_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """Turn a window that was read into the form the app sends back."""
    if missing := _PLAN_FIELDS - plan.keys():
        raise FusionSolarException(
            f"A charging window lacks {', '.join(sorted(missing))}. Use the app."
        )
    try:
        power = float(plan["maxChargePower"])
        encoded = {
            **plan,
            "maxChargePower": int(power) if power.is_integer() else power,
            "chargeMode": int(plan["chargeMode"]),
            "repeatPeriod": int(plan["repeatPeriod"]),
        }
        if not plan["isRepeat"]:
            encoded["startTime"] = str(_seconds(plan["startTime"]))
            encoded["stopTime"] = str(_seconds(plan["stopTime"]))
    except (TypeError, ValueError, OverflowError) as err:
        raise FusionSolarException("A charging window is unreadable.") from err
    return encoded


def _fingerprint(plans: list[dict[str, Any]], now: float) -> list[str]:
    """Compare windows independent of order. Ended one-time windows may vanish."""
    encoded = [encode_plan(plan) for plan in plans]
    return sorted(
        json.dumps(plan, sort_keys=True)
        for plan in encoded
        if plan["isRepeat"] or int(plan["stopTime"]) > now
    )


async def _write_schedule(
    client: Any, charger: str, account: str, plans: list[dict[str, Any]], on: bool
) -> None:
    _checked(
        await client.post(
            _CONFIG_PLAN,
            json={
                "switchOn": "1" if on else "0",
                "accountId": account,
                "plans": [encode_plan(plan) for plan in plans],
                "dnId": _dn(charger),
            },
            timeout=_TIMEOUT,
        )
    )


async def _schedule_is(
    client: Any, charger: str, plans: list[dict[str, Any]], on: bool
) -> bool:
    for _ in range(_PLAN_CHECKS):
        await asyncio.sleep(PLAN_PAUSE)
        try:
            after = await read_schedule(client, charger)
            now = datetime.now(UTC).timestamp()
            if after["on"] == on and _fingerprint(after["plans"], now) == _fingerprint(
                plans, now
            ):
                return True
        except (FusionSolarException, aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("Could not check the charging windows: %s", err)
    return False


type Plans = list[dict[str, Any]]
type Backup = Callable[[Plans, bool], Awaitable[None]]


def has_ended(plan: dict[str, Any], now: float) -> bool:
    """Return True for a one-time window that is over."""
    encoded = encode_plan(plan)
    return not encoded["isRepeat"] and int(encoded["stopTime"]) <= now


def is_usable(plan: dict[str, Any], now: float) -> bool:
    """Return True if the window is switched on and not over."""
    return bool(plan.get("isValid")) and not has_ended(plan, now)


def same_plan(one: dict[str, Any], other: dict[str, Any]) -> bool:
    """Compare two windows regardless of seconds or milliseconds."""
    return encode_plan(one) == encode_plan(other)


async def change_schedule(
    client: Any,
    charger: str,
    account: str,
    backup: Backup,
    change: Callable[[Plans, bool], tuple[Plans, bool]],
) -> None:
    """Change the mode or the windows without losing any other window.

    The portal replaces the whole list on each change. So nothing is sent
    unless two reads agree, the list is backed up first, compared afterwards
    and restored once if it came back different. ``change`` receives the saved
    windows and the mode and returns what both should become.
    """
    before = await read_schedule(client, charger)
    await asyncio.sleep(PLAN_PAUSE)
    second = await read_schedule(client, charger)
    plans, now = second["plans"], datetime.now(UTC).timestamp()
    if second["on"] != before["on"] or _fingerprint(plans, now) != _fingerprint(
        before["plans"], now
    ):
        raise FusionSolarException("The charging windows are changing, try again.")

    wanted, on = change([dict(plan) for plan in plans], before["on"])
    if on == before["on"] and _fingerprint(wanted, now) == _fingerprint(plans, now):
        return

    await backup(plans, before["on"])
    try:
        await _write_schedule(client, charger, account, wanted, on)
    except (TimeoutError, aiohttp.ClientError) as err:
        _LOGGER.warning("No reply to the schedule change (%s), checking it", err)
    if await _schedule_is(client, charger, wanted, on):
        return

    _LOGGER.error("The schedule change was not confirmed, restoring the windows")
    try:
        await _write_schedule(client, charger, account, plans, before["on"])
        restored = await _schedule_is(client, charger, plans, before["on"])
    except (FusionSolarException, aiohttp.ClientError, TimeoutError):
        restored = False
    raise FusionSolarException(
        "the change was not confirmed; "
        + (
            "the previous mode and windows were restored."
            if restored
            else "restoring failed too. Check the windows in the FusionSolar app."
        )
    )


async def set_schedule(
    client: Any, charger: str, account: str, on: bool, backup: Backup
) -> None:
    """Switch between Laden and Geplantes Laden and keep every window."""

    def change(plans: Plans, _: bool) -> tuple[Plans, bool]:
        now = datetime.now(UTC).timestamp()
        if on and not any(is_usable(plan, now) for plan in plans):
            raise FusionSolarException(
                "There is no upcoming charging window that is switched on."
            )
        return plans, on

    await change_schedule(client, charger, account, backup, change)


async def arm_schedule(client: Any, charger: str) -> None:
    """Send the app's "Zeitsteuerung" request: wait for the saved windows.

    Taken from Matthias2703's fork and confirmed on a SCharger-22KT-S0.
    """
    _checked(
        await client.post(
            _ARM,
            json={
                "accountId": "",
                "authType": 0,
                "gunNumber": _GUN,
                "dnId": _dn(charger),
            },
            timeout=_TIMEOUT,
        )
    )


async def read_control(
    client: Any, charger: str, connector: str, *, live: bool = False
) -> dict[str, Any]:
    """Read everything the control entities need. Each part may fail on its own."""
    values: dict[str, Any] = {}
    for name, read in (
        ("settings", lambda: read_signals(client, charger, connector)),
        ("charge status", lambda: read_charge_status(client, charger, live=live)),
        ("next ride", lambda: read_next_trip(client, charger)),
        ("schedule", lambda: read_schedule(client, charger)),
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
            values.update(describe_status(result))
        elif name == "schedule":
            values["ctl_schedule"] = "1" if result["on"] else "0"
            values["ctl_plans"] = result["plans"]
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
