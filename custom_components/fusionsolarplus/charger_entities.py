"""Writable wallbox entities: charging, PV surplus, cable lock and the next ride.

Every write is confirmed by reading the value back, because the portal answers
successful writes with an empty or even misleading body.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar

import aiohttp
from homeassistant.components.button import ButtonEntity
from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.components.select import SelectEntity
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
            lambda client, charger, _: api.start_charge(client, charger),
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


ENTITIES: dict[str, tuple[type[ChargerEntity], ...]] = {
    "switch": (ChargingSwitch, PvSurplusSwitch, DynamicPowerSwitch),
    "select": (CableLockSelect,),
    "number": (NextRideEnergy,),
    "time": (NextRideTime,),
    "button": (NextRideButton,),
}


@callback
def async_setup_charger(
    entry: ConfigEntry, async_add_entities: AddEntitiesCallback, platform: str
) -> None:
    """Add the controls of every wallbox once their state has been read."""
    coordinator = entry.runtime_data
    if not isinstance(coordinator, FusionSolarCoordinator):
        return
    if not coordinator.wallbox_control:
        return
    added: set[str] = set()

    @callback
    def add_new() -> None:
        new: list[Entity] = []
        for device_id, data in (coordinator.data or {}).items():
            if not data.get("charger_id"):
                continue
            for cls in ENTITIES[platform]:
                uid = f"{device_id}_{cls._key}"
                if uid not in added and cls._requires in (data.get("values") or {}):
                    added.add(uid)
                    new.append(cls(coordinator, device_id, platform))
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
        controls = {
            (platform, f"{device_id}_{cls._key}")
            for platform, classes in ENTITIES.items()
            for cls in classes
        }
        for reg in er.async_entries_for_config_entry(registry, entry.entry_id):
            if (reg.domain, reg.unique_id) in controls:
                registry.async_remove(reg.entity_id)
