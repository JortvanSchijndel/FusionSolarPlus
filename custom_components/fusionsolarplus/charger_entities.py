"""Writable wallbox entities: charging, PV surplus, cable lock and the next ride.

Every write is confirmed by reading the value back, because the portal answers
successful writes with an empty or even misleading body.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
from collections.abc import Awaitable, Callable, Collection
from typing import Any, ClassVar

import aiohttp
from homeassistant.components.button import ButtonEntity
from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.components.time import TimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import Entity, generate_entity_id
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .api.fusionsolar_web.endpoints import charger_control as api
from .api.fusionsolar_web.exceptions import (
    AuthenticationException,
    FusionSolarException,
    PermissionDeniedException,
)
from .const import DOMAIN
from .coordinator import FusionSolarCoordinator
from .utils.helpers import build_device_info, slugify

_LOGGER = logging.getLogger(__name__)

CONFIRM_CHECKS = 6
CONFIRM_PAUSE = 2.5
FOLLOW_CHECKS = 10
FOLLOW_MIN_CHECKS = 3
FOLLOW_PAUSE = 3.0
DEFAULT_DEPARTURE = dt.time(7, 0)
DEFAULT_ENERGY = 20.0
# Looks blank. Without a choice Home Assistant would show "unknown", and a
# truly empty text is easily mistaken for a missing state.
NO_CHOICE = "\u2002"
WINDOW_MODES = {"normal": 0, "pv_surplus": 1}
# Sunday is bit 0, Monday bit 1. Confirmed in the app with single weekdays.
WEEKDAYS = {
    "mon": ("Monday", 2),
    "tue": ("Tuesday", 4),
    "wed": ("Wednesday", 8),
    "thu": ("Thursday", 16),
    "fri": ("Friday", 32),
    "sat": ("Saturday", 64),
    "sun": ("Sunday", 1),
}
WORKDAYS = ("mon", "tue", "wed", "thu", "fri")
WINDOW_REPEATS = {
    "once": (),
    "workdays": WORKDAYS,
    "weekend": ("sat", "sun"),
    "daily": tuple(WEEKDAYS),
}


def _values(coordinator: FusionSolarCoordinator, device_id: str) -> dict[str, Any]:
    return ((coordinator.data or {}).get(device_id) or {}).get("values") or {}


def _merge(
    coordinator: FusionSolarCoordinator, device_id: str, fresh: dict[str, Any]
) -> None:
    """Show freshly read values without waiting for the next poll."""
    current = (coordinator.data or {}).get(device_id)
    if fresh and current is not None:
        current.setdefault("values", {}).update(fresh)
    coordinator.async_update_listeners()


async def _async_follow(
    coordinator: FusionSolarCoordinator,
    device_id: str,
    charger: str,
    connector: str,
    expect: bool | None,
) -> None:
    """Track the charge status until the wallbox has settled.

    The portal stores a command at once, but the status follows seconds later
    (1 -> 8 -> 10 after setting a ride). If the expected state never shows up,
    the switch falls back to what the wallbox reports.
    """
    for check in range(1, FOLLOW_CHECKS + 1):
        await asyncio.sleep(FOLLOW_PAUSE)
        fresh = await api.read_control(
            coordinator.client, charger, connector, live=True
        )
        _merge(coordinator, device_id, fresh)
        code = fresh.get("ctl_charge_code")
        if code is None or code in api.TRANSITIONAL_STATUS:
            continue
        if expect is None:
            # No particular state is expected, so just give it a moment.
            if check >= FOLLOW_MIN_CHECKS:
                break
        elif (code in api.ACTIVE_STATUS) == expect:
            break
    # Not reached when a newer command cancels this task: it owns the state then.
    coordinator.charging_expected.pop(device_id, None)
    coordinator.async_update_listeners()


def _require_control(coordinator: FusionSolarCoordinator) -> None:
    """Refuse every command unless the user has enabled wallbox control."""
    if not coordinator.wallbox_control:
        raise ServiceValidationError(
            "Wallbox control is turned off. Enable it under Configure in the "
            "FusionSolarPlus integration."
        )


async def async_command(
    coordinator: FusionSolarCoordinator,
    device_id: str,
    label: str,
    send: Callable[[Any, str, str], Awaitable[None]],
    done: Callable[[dict[str, Any]], bool],
    *,
    expect: bool | None = None,
    follow: bool = False,
) -> None:
    """Send one request, then poll the wallbox until ``done`` is satisfied.

    ``send`` receives the HTTP client, the charger ID and the connector ID.
    ``expect`` is the charging state to show right away. ``follow`` keeps
    tracking the charge status in the background afterwards.
    """
    _require_control(coordinator)
    lock = coordinator.charger_locks.setdefault(device_id, asyncio.Lock())
    async with lock:
        device = (coordinator.data or {}).get(device_id) or {}
        charger, connector = device.get("charger_id"), device.get("connector_id")
        if not charger or not connector:
            raise HomeAssistantError(f"{label}: the wallbox is not available.")
        if follow:
            if old := coordinator.charger_followers.pop(device_id, None):
                old.cancel()
            coordinator.charging_expected.pop(device_id, None)
            if expect is not None:
                coordinator.charging_expected[device_id] = expect
            coordinator.async_update_listeners()
        try:
            await _async_send_and_confirm(
                coordinator, device_id, label, send, done, charger, connector
            )
        except BaseException:
            if follow:
                coordinator.charging_expected.pop(device_id, None)
                coordinator.async_update_listeners()
            raise
        if follow:
            coordinator.charger_followers[device_id] = (
                coordinator.config_entry.async_create_background_task(
                    coordinator.hass,
                    _async_follow(coordinator, device_id, charger, connector, expect),
                    f"{DOMAIN} wallbox status",
                )
            )


async def _async_send_and_confirm(
    coordinator: FusionSolarCoordinator,
    device_id: str,
    label: str,
    send: Callable[[Any, str, str], Awaitable[None]],
    done: Callable[[dict[str, Any]], bool],
    charger: str,
    connector: str,
) -> None:
    """Send the request and raise unless the wallbox confirms it."""
    client = coordinator.client
    try:
        try:
            await send(client, charger, connector)
        except AuthenticationException:
            # The refresh logs in again if the session has expired.
            await coordinator.async_refresh()
            await send(client, charger, connector)
    except PermissionDeniedException as err:
        raise HomeAssistantError(
            f"{label}: the FusionSolar account in Home Assistant has no "
            "permission for this. Use the account that works in the app."
        ) from err
    except AuthenticationException as err:
        raise HomeAssistantError(
            f"{label}: FusionSolar rejected the session ({err}). "
            "See the Home Assistant log for the portal's reply."
        ) from err
    except TimeoutError:
        _LOGGER.warning("%s timed out, checking whether it was applied", label)
    except (FusionSolarException, aiohttp.ClientError, ValueError) as err:
        raise HomeAssistantError(f"{label} failed: {err}") from err

    coordinator.invalidate_charger_settings()
    fresh: dict[str, Any] = {}
    for _ in range(CONFIRM_CHECKS):
        await asyncio.sleep(CONFIRM_PAUSE)
        fresh = await api.read_control(client, charger, connector, live=True)
        _merge(coordinator, device_id, fresh)
        if done(fresh):
            return
    raise HomeAssistantError(
        f"{label} was sent but not confirmed. "
        f"The wallbox reports: {fresh.get('charge_status', 'no status')}."
    )


def next_departure(departure: dt.time, day: dt.date | None = None) -> dt.datetime:
    """Return the next local occurrence of ``departure``, or that time on ``day``."""
    now = dt_util.now()

    def at(date: dt.date) -> dt.datetime:
        return dt.datetime.combine(
            date, departure.replace(tzinfo=None), dt_util.get_default_time_zone()
        )

    if day is not None:
        return at(day)
    trip = at(now.date())
    if trip.timestamp() <= now.timestamp():
        trip = at(now.date() + dt.timedelta(days=1))
    return trip


async def async_set_next_ride(
    coordinator: FusionSolarCoordinator,
    device_id: str,
    departure: dt.datetime,
    energy: float,
) -> None:
    """Store a ride in FusionSolar and confirm it."""
    if departure.timestamp() <= dt_util.utcnow().timestamp():
        raise ServiceValidationError("The departure must be in the future.")
    stamp = int(departure.timestamp())

    def stored(values: dict[str, Any]) -> bool:
        time = values.get("next_trip_time")
        return (
            time is not None
            and int(time.timestamp()) == stamp
            and abs(values.get("next_trip_energy", -1) - energy) < 0.05
        )

    await async_command(
        coordinator,
        device_id,
        "Setting the next ride",
        lambda client, charger, _: api.write_next_trip(
            client, charger, coordinator.account, departure, energy
        ),
        stored,
        # A ride releases the wallbox, but only with a car plugged in.
        expect=(
            True
            if _values(coordinator, device_id).get("ctl_charge_code") not in (None, 0)
            else None
        ),
        follow=True,
    )


def power_range(values: dict[str, Any]) -> tuple[float, float]:
    """Return the lowest and highest charging power in kW for this wallbox.

    The portal reports both for the limit that is set in the wallbox. Without
    them, the lowest power is 6 A: 1.4 kW on one phase, 4.1 kW on three phases.
    Single-phase models are rated for up to 7.4 kW.
    """

    def known(*keys: str) -> list[float]:
        found = (values.get(key) for key in keys)
        return [float(v) for v in found if isinstance(v, (int, float)) and v > 0]

    rated = min(known("rated_power", "rated_output_power"), default=22.0)
    lowest = min(known("ctl_power_min"), default=1.4 if rated <= 7.4 else 4.1)
    highest = min([rated, *known("ctl_power_limit", "dynamic_power_limit")])
    return lowest, max(lowest, highest)


async def _async_require_idle(
    coordinator: FusionSolarCoordinator, device_id: str, client: Any, charger: str
) -> None:
    """Refuse schedule changes that could silently cancel a ride.

    The last poll can be a minute old, and a ride may just have been set in the
    app. So the status is read right before the change.
    """
    code = await api.read_charge_status(client, charger, live=True)
    _merge(coordinator, device_id, api.describe_status(code))
    if coordinator.charging_expected.get(device_id) or code in api.ACTIVE_STATUS:
        raise ServiceValidationError(
            "The wallbox is charging or waiting to charge. Turn Charging off "
            "first. This also cancels an active next ride."
        )


def _plan_backup(coordinator: FusionSolarCoordinator, device_id: str) -> api.Backup:
    """Keep the last five lists of windows in Home Assistant's storage."""

    async def save(plans: api.Plans, on: bool) -> None:
        store: Store[dict[str, Any]] = Store(
            coordinator.hass, 1, f"{DOMAIN}_plan_backup"
        )
        data = await store.async_load() or {}
        entry = {"saved": dt_util.now().isoformat(), "on": on, "plans": plans}
        data[device_id] = [*data.get(device_id, []), entry][-5:]
        await store.async_save(data)

    return save


def _describe_days(code: Any) -> str:
    """Name the weekdays behind a repeat code."""
    if code == 127:
        return "Daily"
    if code == 62:
        return "Mon-Fri"
    if code == 65:
        return "Sat-Sun"
    if not isinstance(code, int) or not 0 < code < 127:
        return f"Code {code}"
    return ", ".join(name[:3] for name, bit in WEEKDAYS.values() if code & bit)


def build_window(
    start: dt.datetime,
    end: dt.datetime,
    days: Collection[str],
    mode: str,
    power: float,
) -> dict[str, Any]:
    """Create a charging window in the portal's format. Without days it is used once."""
    zone = dt_util.get_default_time_zone()
    start, end = (
        moment if moment.tzinfo else moment.replace(tzinfo=zone)
        for moment in (start, end)
    )
    start = start.replace(second=0, microsecond=0)
    end = end.replace(second=0, microsecond=0)
    length = end.timestamp() - start.timestamp()
    if not 0 < length < 86400:
        raise ServiceValidationError("A window must end within 24 h of its start.")
    plan: dict[str, Any] = {
        "isNotify": False,
        "maxChargePower": power,
        "chargeMode": WINDOW_MODES[mode],
        "isRepeat": bool(days),
        "isValid": True,
        "repeatPeriod": sum(WEEKDAYS[day][1] for day in set(days)),
    }
    if not days:
        if start.timestamp() <= dt_util.utcnow().timestamp():
            raise ServiceValidationError("The window must start in the future.")
        plan["startTime"] = str(int(start.timestamp()))
        plan["stopTime"] = str(int(end.timestamp()))
        return plan
    utc_start, utc_end = dt_util.as_utc(start), dt_util.as_utc(end)
    if len(set(days)) < 7 and utc_start.date() != start.astimezone(zone).date():
        # Unclear whether the portal counts weekdays in UTC or in local time.
        raise ServiceValidationError(
            "A window for certain weekdays cannot start this close to midnight, as the "
            "portal stores it in UTC. Create it in the app instead."
        )
    plan["startTime"] = f"{utc_start:%H:%M}"
    plan["stopTime"] = f"{utc_end:%H:%M}"
    return plan


async def _async_change_windows(
    coordinator: FusionSolarCoordinator,
    device_id: str,
    label: str,
    change: Callable[[api.Plans, bool], tuple[api.Plans, bool]],
) -> None:
    async def send(client: Any, charger: str, _: str) -> None:
        await _async_require_idle(coordinator, device_id, client, charger)
        await api.change_schedule(
            client,
            charger,
            coordinator.account,
            _plan_backup(coordinator, device_id),
            change,
        )

    await async_command(
        coordinator,
        device_id,
        label,
        send,
        # change_schedule has already compared the whole list.
        lambda values: "ctl_plans" in values,
    )


async def async_add_window(
    coordinator: FusionSolarCoordinator,
    device_id: str,
    plan: dict[str, Any],
    *,
    replace_once: bool = False,
) -> None:
    """Save another window. ``replace_once`` drops all other one-time windows."""
    _require_control(coordinator)
    values = _values(coordinator, device_id)
    if not (values.get("ctl_power_limit") or values.get("dynamic_power_limit")):
        # The rated power can be higher, and a window above the limit is risky.
        raise ServiceValidationError("The power limit of the wallbox is not known yet.")
    lowest, highest = power_range(values)
    if not lowest <= plan["maxChargePower"] <= highest:
        raise ServiceValidationError(
            f"The power must be {lowest:g} to {highest:g} kW for this wallbox."
        )

    def change(plans: api.Plans, on: bool) -> tuple[api.Plans, bool]:
        now = dt_util.utcnow().timestamp()
        kept = [
            old
            for old in plans
            if not api.has_ended(old, now) and (old["isRepeat"] or not replace_once)
        ]
        if not plan["isRepeat"]:
            start, stop = int(plan["startTime"]), int(plan["stopTime"])
            for old in map(api.encode_plan, kept):
                if (
                    not old["isRepeat"]
                    and old["isValid"]
                    and start < int(old["stopTime"])
                    and int(old["startTime"]) < stop
                ):
                    raise FusionSolarException(
                        f"it overlaps with {summarize_window(old)}"
                    )
        return [*kept, plan], on

    await _async_change_windows(
        coordinator, device_id, "Adding the charging window", change
    )


async def async_delete_window(
    coordinator: FusionSolarCoordinator, device_id: str, number: int
) -> None:
    """Delete the window that Home Assistant shows under ``number``."""
    shown = _values(coordinator, device_id).get("ctl_plans") or []
    if not 1 <= number <= len(shown):
        raise ServiceValidationError(f"There is no charging window {number}.")
    target = shown[number - 1]

    def change(plans: api.Plans, on: bool) -> tuple[api.Plans, bool]:
        kept = [plan for plan in plans if not api.same_plan(plan, target)]
        if len(kept) != len(plans) - 1:
            raise FusionSolarException(
                "the windows were changed in the meantime, try again"
            )
        # The portal reports no mode without windows, which means Laden.
        return kept, on and bool(kept)

    await _async_change_windows(
        coordinator, device_id, "Deleting the charging window", change
    )


async def async_enable_window(
    coordinator: FusionSolarCoordinator, device_id: str, number: int, enabled: bool
) -> None:
    """Switch a saved window on or off without deleting it."""
    shown = _values(coordinator, device_id).get("ctl_plans") or []
    if not 1 <= number <= len(shown):
        raise ServiceValidationError(f"There is no charging window {number}.")
    target = shown[number - 1]
    try:
        ended = api.has_ended(target, dt_util.utcnow().timestamp())
    except FusionSolarException as err:
        raise ServiceValidationError(str(err)) from err
    if ended:
        raise ServiceValidationError("This one-time window is already over.")

    def change(plans: api.Plans, on: bool) -> tuple[api.Plans, bool]:
        matches = [plan for plan in plans if api.same_plan(plan, target)]
        if len(matches) != 1:
            raise FusionSolarException(
                "the windows were changed in the meantime, try again"
            )
        matches[0]["isValid"] = enabled
        return plans, on

    await _async_change_windows(
        coordinator, device_id, f"Switching charging window {number}", change
    )


def resolve_charger(
    hass: HomeAssistant, device_id: str
) -> tuple[FusionSolarCoordinator, str]:
    """Find the coordinator and key of the selected wallbox."""
    device = dr.async_get(hass).async_get(device_id)
    for entry_id in device.config_entries if device else ():
        entry = hass.config_entries.async_get_entry(entry_id)
        coordinator = getattr(entry, "runtime_data", None)
        if not isinstance(coordinator, FusionSolarCoordinator):
            continue
        for key, data in (coordinator.data or {}).items():
            if data.get("charger_id") and (DOMAIN, key) in device.identifiers:
                return coordinator, key
    raise ServiceValidationError("Select a loaded FusionSolar wallbox.")


class ChargerEntity(CoordinatorEntity[FusionSolarCoordinator]):
    """Common parts of all wallbox controls."""

    _key: str
    _label: str
    _requires: str
    _needs_window = False

    def __init__(
        self, coordinator: FusionSolarCoordinator, device_id: str, platform: str
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        data = coordinator.data[device_id]
        name = data.get("device_name") or f"Wallbox {device_id}"
        self._device_id = device_id
        self._attr_unique_id = f"{device_id}_{self._key}"
        self._attr_name = f"{name} {self._label}"
        self._attr_device_info = build_device_info(device_id, name, data)
        object_id = f"fsp_{slugify(device_id)}_{slugify(self._label)}"
        self._attr_suggested_object_id = object_id
        self.entity_id = generate_entity_id(
            platform + ".{}", object_id, hass=coordinator.hass
        )

    @property
    def values(self) -> dict[str, Any]:
        """Return the latest wallbox values."""
        return _values(self.coordinator, self._device_id)

    @property
    def available(self) -> bool:
        """Only offer a control whose current state is known."""
        return super().available and self._requires in self.values

    async def _write_signal(self, signal: int, value: str) -> None:
        key = api.WRITABLE[signal][0]
        await async_command(
            self.coordinator,
            self._device_id,
            self._label,
            lambda client, _, connector: api.write_signal(
                client, connector, signal, value
            ),
            lambda values: values.get(key) == value,
            # Changing the mode can start, pause or resume a charge.
            follow=signal == api.SIGNAL_PV_SURPLUS,
        )


class ChargingSwitch(ChargerEntity, SwitchEntity):
    """Start and stop charging. On also covers waiting for PV power."""

    _key = "charging_switch"
    _label = "Charging"
    _requires = "ctl_charge_code"
    _attr_icon = "mdi:ev-station"

    @property
    def is_on(self) -> bool:
        """Return True while charging or released to charge."""
        expected = self.coordinator.charging_expected.get(self._device_id)
        if expected is not None:
            return expected
        return self.values.get("ctl_charge_code") in api.ACTIVE_STATUS

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Show why the switch is on."""
        return {"charge_status": self.values.get("charge_status")}

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start charging."""
        if self.is_on:
            return
        if self.values.get("ctl_charge_code") == 0:
            raise ServiceValidationError("No vehicle is connected to the wallbox.")
        await async_command(
            self.coordinator,
            self._device_id,
            "Starting the charge",
            lambda client, charger, _: (
                # In scheduled mode the wallbox waits for the saved windows.
                api.arm_schedule(client, charger)
                if self.values.get("ctl_schedule") == "1"
                else api.start_charge(client, charger)
            ),
            lambda values: values.get("ctl_charge_code") in api.ACTIVE_STATUS,
            expect=True,
            follow=True,
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop charging."""
        if not self.is_on:
            return
        await async_command(
            self.coordinator,
            self._device_id,
            "Stopping the charge",
            lambda client, charger, _: api.stop_charge(client, charger),
            lambda values: (
                "ctl_charge_code" in values
                and values["ctl_charge_code"] not in api.ACTIVE_STATUS
            ),
            expect=False,
            follow=True,
        )


class SignalSwitch(ChargerEntity, SwitchEntity):
    """An on/off setting of the connector."""

    _signal: int

    @property
    def is_on(self) -> bool:
        """Return the stored setting."""
        return self.values.get(self._requires) == "1"

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the setting."""
        await self._write_signal(self._signal, "1")

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the setting."""
        await self._write_signal(self._signal, "0")


class PvSurplusSwitch(SignalSwitch):
    """PV surplus on, manual charging off."""

    _key = "pv_surplus_switch"
    _label = "PV Surplus Charging"
    _requires = "ctl_pv_surplus"
    _signal = api.SIGNAL_PV_SURPLUS
    _attr_icon = "mdi:solar-power"


def describe_window(plan: dict[str, Any]) -> dict[str, Any]:
    """Describe a saved window in local time for the state attributes."""
    mode = {0: "Normal", 1: "PV surplus"}.get(plan.get("chargeMode"), "Unknown")
    window: dict[str, Any] = {"mode": mode, "max_kw": plan.get("maxChargePower")}
    try:
        if plan["isRepeat"]:
            # Weekly windows are stored as UTC clock times.
            today = dt_util.utcnow().date()
            for key, field in (("start", "startTime"), ("end", "stopTime")):
                utc = dt.datetime.combine(
                    today, dt.time.fromisoformat(plan[field]), dt.UTC
                )
                window[key] = dt_util.as_local(utc).strftime("%H:%M")
            window["days"] = _describe_days(plan.get("repeatPeriod"))
        else:
            encoded = api.encode_plan(plan)
            for key, field in (("start", "startTime"), ("end", "stopTime")):
                window[key] = dt_util.as_local(
                    dt_util.utc_from_timestamp(int(encoded[field]))
                ).isoformat(timespec="minutes")
            window["days"] = "Once"
    except (KeyError, TypeError, ValueError, FusionSolarException):
        window["days"] = "Unreadable"
    return window


class ChargingWindowsSensor(ChargerEntity, SensorEntity):
    """Number of saved charging windows, with the details as attributes."""

    _key = "charging_windows"
    _label = "Charging Windows"
    _requires = "ctl_plans"
    _attr_icon = "mdi:calendar-multiselect"

    @property
    def native_value(self) -> int:
        """Return how many windows are saved."""
        return len(self.values.get("ctl_plans") or [])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """List the windows in local time."""
        plans = self.values.get("ctl_plans") or []
        return {"windows": [describe_window(plan) for plan in plans]}


def summarize_window(plan: dict[str, Any]) -> str:
    """Put a window into one line, such as "Mon-Fri 01:00-05:30, PV surplus, 9 kW"."""
    window = describe_window(plan)
    start, end = window.get("start"), window.get("end")
    if not start or not end:
        return "Unreadable"
    if window["days"] == "Once":
        first, last = dt.datetime.fromisoformat(start), dt.datetime.fromisoformat(end)
        end_format = "%H:%M" if first.date() == last.date() else "%d.%m.%Y %H:%M"
        when = f"{first:%d.%m.%Y %H:%M}-{last.strftime(end_format)}"
    else:
        when = f"{window['days']} {start}-{end}"
    power = window["max_kw"]
    text = f"{when}, {window['mode']}"
    if isinstance(power, (int, float)):
        text += f", {power:g} kW"
    return text if plan.get("isValid", True) else f"{text} (disabled)"


class NumberedWindow(ChargerEntity):
    """An entity for one saved window, counted from 1."""

    _requires = "ctl_plans"
    _number: int

    @property
    def _plan(self) -> dict[str, Any] | None:
        plans = self.values.get("ctl_plans") or []
        return plans[self._number - 1] if len(plans) >= self._number else None

    @property
    def available(self) -> bool:
        """Become unavailable when the window has been deleted."""
        return super().available and self._plan is not None


class ChargingWindowSwitch(NumberedWindow, SwitchEntity):
    """Use or skip a saved window without deleting it."""

    _attr_icon = "mdi:calendar-check"
    _attr_entity_category = EntityCategory.CONFIG
    _pending: bool | None = None

    def __init__(
        self, coordinator: FusionSolarCoordinator, device_id: str, number: int
    ) -> None:
        """Initialize the switch for window ``number``."""
        self._number = number
        self._key = f"charging_window_{number}_switch"
        self._label = f"Charging Window {number} Active"
        super().__init__(coordinator, device_id, "switch")

    @property
    def is_on(self) -> bool:
        """Return True if the window is used."""
        if self._pending is not None:
            return self._pending
        return bool(self._plan and self._plan.get("isValid"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Show which window this is."""
        return {"window": summarize_window(self._plan)} if self._plan else {}

    async def _set_enabled(self, enabled: bool) -> None:
        if self.is_on == enabled:
            return
        self._pending = enabled
        self.async_write_ha_state()
        try:
            await async_enable_window(
                self.coordinator, self._device_id, self._number, enabled
            )
        finally:
            self._pending = None
            self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Use the window."""
        await self._set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Skip the window, but keep it."""
        await self._set_enabled(False)


class ChargingWindowSensor(NumberedWindow, SensorEntity):
    """One saved window in plain text."""

    _attr_icon = "mdi:calendar-clock-outline"

    def __init__(
        self, coordinator: FusionSolarCoordinator, device_id: str, number: int
    ) -> None:
        """Initialize the sensor for window ``number``, counted from 1."""
        self._number = number
        self._key = f"charging_window_{number}"
        self._label = f"Charging Window {number}"
        super().__init__(coordinator, device_id, "sensor")

    @property
    def native_value(self) -> str | None:
        """Return the window in one line."""
        return summarize_window(self._plan) if self._plan else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the same details as separate values for automations."""
        return describe_window(self._plan) if self._plan else {}


class ScheduledChargingSwitch(ChargerEntity, SwitchEntity):
    """Geplantes Laden on, Laden off. The saved windows are never changed."""

    _key = "scheduled_charging_switch"
    _label = "Scheduled Charging"
    _requires = "ctl_schedule"
    _attr_icon = "mdi:calendar-clock"
    _pending: bool | None = None

    @property
    def available(self) -> bool:
        """Offer the mode only with an upcoming window. Leaving it always works."""
        return super().available and (self.is_on or self._has_upcoming_window)

    @property
    def _has_upcoming_window(self) -> bool:
        now = dt_util.utcnow().timestamp()
        for plan in self.values.get("ctl_plans") or []:
            try:
                if api.is_usable(api.encode_plan(plan), now):
                    return True
            except FusionSolarException:
                # Unreadable here, but it exists. Turning on explains the problem.
                return True
        return False

    @property
    def is_on(self) -> bool:
        """Return the mode, or the requested one while it is being changed."""
        if self._pending is not None:
            return self._pending
        return self.values.get("ctl_schedule") == "1"

    async def _set_mode(self, on: bool) -> None:
        if self.is_on == on:
            return
        coordinator, device_id = self.coordinator, self._device_id

        async def send(client: Any, charger: str, _: str) -> None:
            await _async_require_idle(coordinator, device_id, client, charger)
            await api.set_schedule(
                client,
                charger,
                coordinator.account,
                on,
                _plan_backup(coordinator, device_id),
            )

        self._pending = on
        self.async_write_ha_state()
        try:
            await async_command(
                self.coordinator,
                self._device_id,
                self._label,
                send,
                lambda values: values.get("ctl_schedule") == ("1" if on else "0"),
            )
        finally:
            self._pending = None
            self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch to the saved windows."""
        await self._set_mode(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch back to normal charging."""
        await self._set_mode(False)


class DynamicPowerSwitch(SignalSwitch):
    """Dynamic charging power."""

    _key = "dynamic_power_switch"
    _label = "Dynamic Charging Power"
    _requires = "ctl_dynamic_power"
    _signal = api.SIGNAL_DYNAMIC_POWER
    _attr_icon = "mdi:flash-auto"
    _attr_entity_category = EntityCategory.CONFIG


class CableLockSelect(ChargerEntity, SelectEntity):
    """When the charging cable is locked."""

    _key = "cable_lock_select"
    _label = "Cable Lock"
    _requires = "ctl_cable_lock"
    _codes: ClassVar[dict[str, str]] = {
        "0": "Always",
        "1": "While charging",
        "2": "After plug-in",
    }
    _attr_icon = "mdi:lock"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options: ClassVar[list[str]] = list(_codes.values())

    @property
    def current_option(self) -> str | None:
        """Return the stored mode."""
        return self._codes.get(self.values.get(self._requires, ""))

    async def async_select_option(self, option: str) -> None:
        """Change the mode."""
        code = next(code for code, label in self._codes.items() if label == option)
        await self._write_signal(api.SIGNAL_CABLE_LOCK, code)


class NextRideEntity(ChargerEntity):
    """Inputs for the next ride. They are only sent by the button.

    The inputs start with the ride stored in FusionSolar and follow it when it
    changes there, for example in the app.
    """

    _requires = "ctl_next_trip"

    @property
    def draft(self) -> dict[str, Any]:
        """Return the shared input values of this wallbox."""
        draft = self.coordinator.next_ride_drafts.setdefault(
            self._device_id,
            {"cloud": None, "time": DEFAULT_DEPARTURE, "energy": DEFAULT_ENERGY},
        )
        time = self.values.get("next_trip_time")
        energy = self.values.get("next_trip_energy")
        if time is not None and draft["cloud"] != (time, energy):
            draft["cloud"] = (time, energy)
            draft["time"] = dt_util.as_local(time).time().replace(second=0)
            if energy is not None and energy >= api.MIN_TRIP_KWH:
                draft["energy"] = min(energy, api.MAX_TRIP_KWH)
        return draft


class NextRideTime(NextRideEntity, TimeEntity):
    """Departure time in the Home Assistant time zone."""

    _key = "next_ride_time_input"
    _label = "Next Ride Departure"
    _attr_icon = "mdi:clock-outline"
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def native_value(self) -> dt.time:
        """Return the entered time."""
        return self.draft["time"]

    async def async_set_value(self, value: dt.time) -> None:
        """Remember the time until the button is pressed."""
        self.draft["time"] = value
        self.async_write_ha_state()


class NextRideEnergy(NextRideEntity, NumberEntity):
    """Energy to charge before the next ride."""

    _key = "next_ride_energy_input"
    _label = "Next Ride Energy Target"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:battery-charging-medium"
    _attr_device_class = NumberDeviceClass.ENERGY
    _attr_native_unit_of_measurement = "kWh"
    _attr_native_min_value = api.MIN_TRIP_KWH
    _attr_native_max_value = api.MAX_TRIP_KWH
    _attr_native_step = 1.0
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self) -> float:
        """Return the entered energy."""
        return self.draft["energy"]

    async def async_set_native_value(self, value: float) -> None:
        """Remember the energy until the button is pressed."""
        self.draft["energy"] = value
        self.async_write_ha_state()


class NextRideButton(NextRideEntity, ButtonEntity):
    """Send the entered ride. It applies to the next time the clock shows it."""

    _key = "next_ride_set"
    _label = "Set Next Ride"
    _attr_icon = "mdi:car-clock"

    async def async_press(self) -> None:
        """Store the ride in FusionSolar."""
        draft = self.draft
        await async_set_next_ride(
            self.coordinator,
            self._device_id,
            next_departure(draft["time"]),
            float(draft["energy"]),
        )


class WindowInput(ChargerEntity):
    """Inputs for a new charging window. Only the button sends them."""

    _requires = "ctl_plans"
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def draft(self) -> dict[str, Any]:
        """Return the shared input values of this wallbox."""
        return self.coordinator.window_drafts.setdefault(
            self._device_id,
            {
                # In summer, 01:00 is the day before in UTC, which is refused for
                # single weekdays.
                "start": dt.time(2, 0),
                "end": dt.time(5, 0),
                "days": frozenset(),
                "custom": False,
                "mode": "normal",
                "power": None,
                "delete": None,
            },
        )

    @property
    def _power(self) -> float:
        """Return the entered power, or 11 kW, within the limits of the wallbox."""
        lowest, highest = power_range(self.values)
        return min(max(self.draft["power"] or 11.0, lowest), highest)

    def _store(self, field: str, value: Any) -> None:
        self.draft[field] = value
        # The delete button depends on the selection.
        self.coordinator.async_update_listeners()


class WindowStart(WindowInput, TimeEntity):
    """Start of the new window in local time."""

    _key = "new_window_start"
    _label = "New Charging Window Start"
    _field = "start"
    _attr_icon = "mdi:clock-start"

    @property
    def native_value(self) -> dt.time:
        """Return the entered time."""
        return self.draft[self._field]

    async def async_set_value(self, value: dt.time) -> None:
        """Remember the time until the button is pressed."""
        self._store(self._field, value)


class WindowEnd(WindowStart):
    """End of the new window. An earlier time than the start is the next day."""

    _key = "new_window_end"
    _label = "New Charging Window End"
    _field = "end"
    _attr_icon = "mdi:clock-end"


class WindowRepeat(WindowInput, SelectEntity):
    """Shortcuts for the weekday switches. Both always show the same choice."""

    _key = "new_window_repeat"
    _label = "New Charging Window Repeat"
    _presets: ClassVar[dict[str, frozenset[str]]] = {
        "Once": frozenset(WINDOW_REPEATS["once"]),
        "Mon-Fri": frozenset(WINDOW_REPEATS["workdays"]),
        "Sat-Sun": frozenset(WINDOW_REPEATS["weekend"]),
        "Daily": frozenset(WINDOW_REPEATS["daily"]),
    }
    _custom = "Selected days"
    _attr_icon = "mdi:calendar-refresh"

    @property
    def options(self) -> list[str]:
        """Return the shortcuts and the free choice."""
        return [*self._presets, self._custom]

    @property
    def current_option(self) -> str:
        """Return the shortcut that matches the selected weekdays."""
        if self.draft["custom"]:
            return self._custom
        days = self.draft["days"]
        return next(
            (name for name, preset in self._presets.items() if preset == days),
            self._custom,
        )

    async def async_select_option(self, option: str) -> None:
        """Set all weekday switches at once, or leave them to the user."""
        self.draft["custom"] = option == self._custom
        if option == self._custom:
            self.coordinator.async_update_listeners()
        else:
            self._store("days", self._presets[option])


class WindowDay(WindowInput, SwitchEntity):
    """One weekday of the new window. Without any, it is used once."""

    _attr_icon = "mdi:calendar-today"

    def __init__(
        self, coordinator: FusionSolarCoordinator, device_id: str, day: str
    ) -> None:
        """Initialize the switch for one weekday."""
        self._day = day
        self._key = f"new_window_{day}"
        self._label = f"New Charging Window {WEEKDAYS[day][0]}"
        super().__init__(coordinator, device_id, "switch")

    @property
    def is_on(self) -> bool:
        """Return True if the weekday is selected."""
        return self._day in self.draft["days"]

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Select the weekday."""
        self._store("days", self.draft["days"] | {self._day})

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Deselect the weekday."""
        self._store("days", self.draft["days"] - {self._day})


class WindowMode(WindowInput, SelectEntity):
    """How to charge in the new window."""

    _key = "new_window_mode"
    _label = "New Charging Window Mode"
    _codes: ClassVar[dict[str, str]] = {"normal": "Normal", "pv_surplus": "PV surplus"}
    _attr_icon = "mdi:solar-power-variant"
    _attr_options: ClassVar[list[str]] = list(_codes.values())

    @property
    def current_option(self) -> str:
        """Return the entered choice."""
        return self._codes[self.draft["mode"]]

    async def async_select_option(self, option: str) -> None:
        """Remember the choice until the button is pressed."""
        code = next(code for code, label in self._codes.items() if label == option)
        self._store("mode", code)


class WindowPower(WindowInput, NumberEntity):
    """Maximum power in the new window."""

    _key = "new_window_power"
    _label = "New Charging Window Power"
    _attr_icon = "mdi:flash"
    _attr_device_class = NumberDeviceClass.POWER
    _attr_native_unit_of_measurement = "kW"
    _attr_native_step = 0.1
    _attr_mode = NumberMode.BOX

    @property
    def native_min_value(self) -> float:
        """Return the lowest power of the wallbox."""
        return power_range(self.values)[0]

    @property
    def native_max_value(self) -> float:
        """Return the rated power or the limit that is set in the wallbox."""
        return power_range(self.values)[1]

    @property
    def native_value(self) -> float:
        """Return the entered power."""
        return self._power

    async def async_set_native_value(self, value: float) -> None:
        """Remember the power until the button is pressed."""
        self._store("power", value)


class AddWindowButton(WindowInput, ButtonEntity):
    """Save the entered window. "Once" means the next time the clock shows it."""

    _key = "add_window"
    _label = "Add Charging Window"
    _attr_icon = "mdi:calendar-plus"

    async def async_press(self) -> None:
        """Send the window to FusionSolar."""
        draft = self.draft
        if draft["custom"] and not draft["days"]:
            raise ServiceValidationError("Select at least one weekday.")
        start = next_departure(draft["start"])
        end = next_departure(draft["end"], start.date())
        if end.timestamp() <= start.timestamp():
            end = next_departure(draft["end"], start.date() + dt.timedelta(days=1))
        await async_add_window(
            self.coordinator,
            self._device_id,
            build_window(start, end, draft["days"], draft["mode"], self._power),
        )


class DeleteWindowInput(WindowInput):
    """Choice and button for deleting a window. They only exist with windows."""

    _needs_window = True

    @property
    def _choices(self) -> list[str]:
        plans = self.values.get("ctl_plans") or []
        return [f"{n}: {summarize_window(plan)}" for n, plan in enumerate(plans, 1)]

    @property
    def _selected(self) -> int | None:
        """Return the chosen number, but only while that window still exists."""
        choices, chosen = self._choices, self.draft["delete"]
        return choices.index(chosen) + 1 if chosen in choices else None


class DeleteWindowSelect(DeleteWindowInput, SelectEntity):
    """Choose the window to delete."""

    _key = "delete_window_select"
    _label = "Charging Window to Delete"
    _attr_icon = "mdi:calendar-search"

    @property
    def available(self) -> bool:
        """There is nothing to choose without windows."""
        return super().available and bool(self._choices)

    @property
    def options(self) -> list[str]:
        """Return an empty entry and all saved windows."""
        return [NO_CHOICE, *self._choices]

    @property
    def current_option(self) -> str:
        """Return the chosen window, or the empty entry."""
        return self.draft["delete"] if self._selected else NO_CHOICE

    async def async_select_option(self, option: str) -> None:
        """Remember the window until the button is pressed."""
        self._store("delete", None if option == NO_CHOICE else option)


class DeleteWindowButton(DeleteWindowInput, ButtonEntity):
    """Delete the chosen window."""

    _key = "delete_window"
    _label = "Delete Charging Window"
    _attr_icon = "mdi:calendar-remove"

    @property
    def available(self) -> bool:
        """Stay disabled until a window has been chosen."""
        return super().available and self._selected is not None

    async def async_press(self) -> None:
        """Delete the window in FusionSolar."""
        number = self._selected
        if number is None:
            raise ServiceValidationError("Choose the window to delete first.")
        await async_delete_window(self.coordinator, self._device_id, number)
        self._store("delete", None)


ENTITIES: dict[str, tuple[type[ChargerEntity], ...]] = {
    "switch": (
        ChargingSwitch,
        PvSurplusSwitch,
        ScheduledChargingSwitch,
        DynamicPowerSwitch,
    ),
    "sensor": (ChargingWindowsSensor,),
    "select": (CableLockSelect, WindowRepeat, WindowMode, DeleteWindowSelect),
    "number": (NextRideEnergy, WindowPower),
    "time": (NextRideTime, WindowStart, WindowEnd),
    "button": (NextRideButton, AddWindowButton, DeleteWindowButton),
}


@callback
def async_setup_charger(
    entry: ConfigEntry, async_add_entities: AddEntitiesCallback, platform: str
) -> None:
    """Add the controls of every wallbox once their state has been read."""
    coordinator = entry.runtime_data
    if not isinstance(coordinator, FusionSolarCoordinator):
        return
    if platform != "sensor" and not coordinator.wallbox_control:
        return
    added: set[str] = set()

    @callback
    def remove(unique_id: str) -> None:
        """Remove an entity that has lost its purpose."""
        registry = er.async_get(coordinator.hass)
        entity_id = registry.async_get_entity_id(platform, DOMAIN, unique_id)
        if entity_id:
            registry.async_remove(entity_id)
        added.discard(unique_id)

    @callback
    def remove_deleted(device_id: str, count: int, suffix: str) -> None:
        """Remove the entities of deleted windows, also those from before a restart."""
        registry = er.async_get(coordinator.hass)
        pattern = re.compile(
            rf"{re.escape(device_id)}_charging_window_(\d+){re.escape(suffix)}"
        )
        for reg in er.async_entries_for_config_entry(registry, entry.entry_id):
            match = pattern.fullmatch(reg.unique_id)
            if reg.domain == platform and match and int(match[1]) > count:
                remove(reg.unique_id)

    @callback
    def add_new() -> None:
        new: list[Entity] = []
        for device_id, data in (coordinator.data or {}).items():
            if not data.get("charger_id"):
                continue
            for cls in ENTITIES[platform]:
                uid = f"{device_id}_{cls._key}"
                if cls._needs_window:
                    plans = (data.get("values") or {}).get("ctl_plans")
                    if plans is not None and not plans:
                        remove(uid)
                    if not plans:
                        continue
                if uid not in added and cls._requires in (data.get("values") or {}):
                    added.add(uid)
                    new.append(cls(coordinator, device_id, platform))
            if platform == "switch" and "ctl_plans" in (data.get("values") or {}):
                for day in WEEKDAYS:
                    uid = f"{device_id}_new_window_{day}"
                    if uid not in added:
                        added.add(uid)
                        new.append(WindowDay(coordinator, device_id, day))
            numbered = {
                "sensor": (ChargingWindowSensor, ""),
                "switch": (ChargingWindowSwitch, "_switch"),
            }.get(platform)
            if numbered is None:
                continue
            plans = (data.get("values") or {}).get("ctl_plans")
            if plans is None:
                # Not readable right now, which says nothing about the windows.
                continue
            remove_deleted(device_id, len(plans), numbered[1])
            for number in range(1, len(plans) + 1):
                uid = f"{device_id}_charging_window_{number}{numbered[1]}"
                if uid not in added:
                    added.add(uid)
                    new.append(numbered[0](coordinator, device_id, number))
        if new:
            async_add_entities(new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


@callback
def async_remove_controls(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove the control entities after the user has turned wallbox control off."""
    coordinator = getattr(entry, "runtime_data", None)
    if not isinstance(coordinator, FusionSolarCoordinator):
        return
    registry = er.async_get(hass)
    for device_id, data in (coordinator.data or {}).items():
        if not data.get("charger_id"):
            continue
        fixed = {
            (platform, f"{device_id}_{cls._key}")
            for platform, classes in ENTITIES.items()
            if platform != "sensor"
            for cls in classes
        } | {("switch", f"{device_id}_new_window_{day}") for day in WEEKDAYS}
        window = re.compile(rf"{re.escape(device_id)}_charging_window_\d+_switch")
        for reg in er.async_entries_for_config_entry(registry, entry.entry_id):
            if (reg.domain, reg.unique_id) in fixed or (
                reg.domain == "switch" and window.fullmatch(reg.unique_id)
            ):
                registry.async_remove(reg.entity_id)
