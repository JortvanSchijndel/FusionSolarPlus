"""DataUpdateCoordinator classes for FusionSolar Plus V3.

``FusionSolarCoordinator`` polls authenticated accounts every 60 seconds,
managing session keep-alive/re-login, initial & periodic device discovery
(raising repair issues for newly added hardware), inverter startup/shutdown
lifecycle tracking, and per-device telemetry fetches.

``FusionSolarKioskCoordinator`` polls public Kiosk URLs every 5 minutes and
surfaces expired/broken Kiosk URLs as fixable repair issues.
"""

import asyncio
import datetime
import logging
import time
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api.fusionsolar_web.auth import FusionSolarAuth
from .api.fusionsolar_web.endpoints.backup_box import get_backup_box_data
from .api.fusionsolar_web.endpoints.battery import get_battery_data
from .api.fusionsolar_web.endpoints.car_charger import get_car_charger_data
from .api.fusionsolar_web.endpoints.charger_settings import ChargerSettings
from .api.fusionsolar_web.endpoints.charger_statistics import ChargerStatistics
from .api.fusionsolar_web.endpoints.emma import get_emma_data
from .api.fusionsolar_web.endpoints.inverter import get_inverter_data
from .api.fusionsolar_web.endpoints.plant import get_devices_for_plant, get_plant_data
from .api.fusionsolar_web.endpoints.power_sensor import get_power_sensor_data
from .api.fusionsolar_web.exceptions import (
    AuthenticationException,
    FusionSolarException,
)
from .api.fusionsolar_web.http_client import FusionSolarHttpClient
from .api.kiosk import FusionSolarKiosk, FusionSolarKioskException
from .const import (
    CONF_INSTALLER,
    CONF_WALLBOX_CONTROL,
    DOMAIN,
    ENTITY_MODE_COMPLEX,
)
from .utils.helpers import get_entity_mode

_LOGGER = logging.getLogger(__name__)


def localize_departure(values: dict[str, Any]) -> None:
    """Convert the wallbox's departure clock time from UTC to local time.

    The value has no date. The stored ride supplies it when both agree, which
    gives the right offset if the clocks change before the departure.
    """
    raw = values.get("departure_time")
    if not isinstance(raw, str):
        return
    clock = dt_util.parse_time(raw)
    if clock is None:
        return
    moment = dt_util.utcnow().replace(
        hour=clock.hour, minute=clock.minute, second=clock.second, microsecond=0
    )
    ride = values.get("next_trip_time")
    if isinstance(ride, datetime.datetime):
        ride = dt_util.as_utc(ride)
        if (ride.hour, ride.minute) == (clock.hour, clock.minute):
            moment = ride
    values["departure_time"] = dt_util.as_local(moment).strftime("%H:%M:%S")


class FusionSolarCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Class to manage fetching data from the API."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        client: FusionSolarHttpClient,
        auth: FusionSolarAuth,
        config_entry: ConfigEntry,
    ) -> None:
        """Initialize."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"FusionSolar Plant {config_entry.data.get('plant_id')}",
            update_interval=timedelta(seconds=60),
        )
        self.client = client
        self.auth = auth
        self.plant_id = config_entry.data["plant_id"]
        self.plant_name = config_entry.data.get("plant_name", self.plant_id)
        self._devices = []
        self._known_identifiers: set[str] = set()
        self._last_device_discovery_at: float = 0.0
        self._device_discovery_interval: float = 900.0
        self._entry_id = config_entry.entry_id
        self._charger_settings = (
            ChargerSettings()
            if get_entity_mode(config_entry) == ENTITY_MODE_COMPLEX
            else None
        )
        self._charger_statistics = ChargerStatistics()
        self._inverter_lifecycle: dict[str, dict[str, Any]] = {}

        # Wallbox control: one command at a time, and the next ride inputs.
        self.account = str(config_entry.data.get("username", ""))
        self.charger_locks: dict[str, asyncio.Lock] = {}
        self.next_ride_drafts: dict[str, dict[str, Any]] = {}
        self.window_drafts: dict[str, dict[str, Any]] = {}
        # Shown by the charging switch until the wallbox has caught up.
        self.charging_expected: dict[str, bool] = {}
        self.charger_followers: dict[str, asyncio.Task] = {}

        # Load manual devices if any
        self._manual_devices = config_entry.data.get("manual_devices", [])
        entry_options = getattr(config_entry, "options", None) or {}
        entry_data = getattr(config_entry, "data", None) or {}
        self.wallbox_control = bool(
            entry_options.get(
                CONF_WALLBOX_CONTROL, entry_data.get(CONF_WALLBOX_CONTROL, False)
            )
        )
        self.installer = bool(
            entry_options.get(CONF_INSTALLER, entry_data.get(CONF_INSTALLER, False))
        )

    def invalidate_charger_settings(self) -> None:
        """Read the wallbox settings again on the next poll."""
        if self._charger_settings is not None:
            self._charger_settings.invalidate()

    @property
    def discovered_devices(self) -> list[dict[str, Any]]:
        """Return the list of discovered devices."""
        return self._devices

    @property
    def manual_devices(self) -> list[dict[str, Any]]:
        """Return manually configured devices."""
        return self._manual_devices

    @property
    def inverter_lifecycle(self) -> dict[str, dict[str, Any]]:
        """Return tracked inverter startup/shutdown lifecycle state."""
        return self._inverter_lifecycle

    @staticmethod
    def _raise_for_auth_error(
        auth_err: AuthenticationException,
        *,
        during_recovery: bool = False,
    ) -> None:
        """Raise UpdateFailed for transient captcha errors, else ConfigEntryAuthFailed."""
        msg = str(auth_err)
        if "captcha" in msg.lower() or "verification code" in msg.lower():
            prefix = (
                "Temporary authentication failure during recovery"
                if during_recovery
                else "Temporary authentication failure"
            )
            _LOGGER.error("%s: %s", prefix, auth_err)
            raise UpdateFailed(f"{prefix}: {auth_err}") from None
        fail_msg = (
            "Failed to authenticate after recovery attempt"
            if during_recovery
            else "Failed to authenticate"
        )
        raise ConfigEntryAuthFailed(fail_msg) from auth_err

    async def _async_update_data(self) -> dict[str, Any]:
        """Update data via library."""
        try:
            # First check if session is still alive
            if await self.auth.is_session_active():
                # Session alive, just send keep-alive
                await self.auth.keep_alive()
            else:
                # Session is dead, login again
                _LOGGER.info("Session expired, re-authenticating...")
                await self.auth.login()
        except AuthenticationException as auth_err:
            if (
                "captcha" in str(auth_err).lower()
                or "verification code" in str(auth_err).lower()
            ):
                self._raise_for_auth_error(auth_err)
            _LOGGER.warning(
                "Session check failed, forcing re-authentication: %s", auth_err
            )
            try:
                await self.auth.login()
            except AuthenticationException as retry_err:
                self._raise_for_auth_error(retry_err)
        except Exception as e:  # noqa: BLE001
            _LOGGER.warning("Session check failed, forcing re-authentication: %s", e)
            try:
                await self.auth.login()
            except AuthenticationException as auth_err:
                self._raise_for_auth_error(auth_err)

        try:
            return await self._execute_fetches()
        except AuthenticationException:
            # If we still get an auth exception during fetch (e.g. session died right after check), retry login once
            _LOGGER.info(
                "Authentication failed during data fetch. Attempting recovery login..."
            )
            try:
                await self.auth.login()
                return await self._execute_fetches()
            except AuthenticationException as auth_err:
                self._raise_for_auth_error(auth_err, during_recovery=True)
        except FusionSolarException as exception:
            _LOGGER.error("Error communicating with API: %s", exception)
            raise UpdateFailed(f"Error communicating with API: {exception}")
        except Exception as exception:  # noqa: BLE001
            _LOGGER.error("Unexpected error fetching FusionSolar data: %s", exception)
            raise UpdateFailed(f"Unexpected error: {exception}")

    @staticmethod
    def _is_supported_device_type(raw_type: Any) -> bool:
        """Return True if the device type has entities in this integration."""
        dt = str(raw_type or "").lower()
        return any(
            token in dt
            for token in (
                "inverter",
                "battery",
                "energy_store",
                "emma",
                "smartassistant",
                "backupbox",
                "backup_box",
                "backup box",
                "charger",
                "charging_pile",
                "charging pile",
                "meter",
                "power_sensor",
                "powersensor",
                "power sensor",
            )
        )

    @staticmethod
    def _is_inverter_shutdown(status: Any) -> bool:
        """Return True if the inverter status indicates Shutdown."""
        return isinstance(status, str) and "shutdown" in status.strip().lower()

    def seed_inverter_timestamp(
        self, device_id: str, key: str, value: datetime.datetime
    ) -> None:
        """Seed a restored startup/shutdown timestamp if none is tracked yet."""
        if key not in ("inverter_startup_time", "inverter_shutdown_time"):
            return
        state = self._inverter_lifecycle.setdefault(
            device_id,
            {"last_status": None, "startup_time": None, "shutdown_time": None},
        )
        field = "startup_time" if key == "inverter_startup_time" else "shutdown_time"
        if state[field] is None:
            state[field] = value

    def _update_inverter_lifecycle(
        self, device_id: str, values: dict[str, Any]
    ) -> None:
        """Track inverter startup/shutdown times across status transitions and None gaps."""
        state = self._inverter_lifecycle.setdefault(
            device_id,
            {"last_status": None, "startup_time": None, "shutdown_time": None},
        )
        prev_status = state["last_status"]
        curr_status = values.get("inverter_status")
        transition = None
        if prev_status is not None and curr_status is not None:
            shutdown = self._is_inverter_shutdown(curr_status)
            if shutdown != self._is_inverter_shutdown(prev_status):
                transition = "shutdown_time" if shutdown else "startup_time"

        for field in ("startup_time", "shutdown_time"):
            reported = values.get(f"inverter_{field}")
            # An estimated time is when we noticed the change. The device
            # may report the actual time a poll later, slightly earlier.
            estimate_key = f"{field}_estimated"
            previous = (
                state.get(f"{field}_previous")
                if state.get(estimate_key)
                else state[field]
            )
            if isinstance(reported, datetime.datetime) and (
                previous is None or reported > previous
            ):
                state[field] = reported
                state[estimate_key] = False
            elif transition == field:
                state[f"{field}_previous"] = previous
                state[field] = dt_util.now()
                state[estimate_key] = True

        if curr_status is not None:
            state["last_status"] = curr_status

        values["inverter_startup_time"] = state["startup_time"]
        values["inverter_shutdown_time"] = state["shutdown_time"]

    def _create_new_device_issue(self, dev: dict[str, Any]) -> None:
        """Create a fixable repair issue for a newly discovered device."""
        dev_id = dev.get("device_id") or dev.get("deviceDn")
        dev_dn = dev.get("deviceDn")
        safe_id = str(dev_id).replace("=", "_")
        issue_id = f"new_device_{self.config_entry.entry_id}_{safe_id}"
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=True,
            is_persistent=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key="new_device_discovered",
            translation_placeholders={
                "device_name": str(dev.get("name") or dev_id),
                "device_type": str(dev.get("type") or "Unknown"),
                "device_id": str(dev_id),
                "plant_name": str(self.plant_name),
            },
            data={
                "entry_id": self.config_entry.entry_id,
                "device_id": dev_id,
                "device_dn": dev_dn,
                "device_name": dev.get("name"),
                "device_type": dev.get("type"),
            },
        )

    async def _check_for_new_devices(self) -> None:
        """Check for newly added devices on the plant and raise a repair issue."""
        try:
            latest_devices = await get_devices_for_plant(self.client, self.plant_id)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Periodic device discovery check failed: %s", err)
            return

        confirmed = set(self.config_entry.data.get("confirmed_devices", []))
        ignored = set(self.config_entry.data.get("ignored_devices", []))

        for dev in latest_devices:
            if not self._is_supported_device_type(dev.get("type")):
                continue
            dev_id = dev.get("device_id") or dev.get("deviceDn")
            dev_dn = dev.get("deviceDn")
            dev_sn = dev.get("sn")
            candidates = {x for x in (dev_id, dev_dn, dev_sn) if x}
            if not candidates:
                continue
            if (
                candidates & self._known_identifiers
                or candidates & confirmed
                or candidates & ignored
            ):
                continue

            self._known_identifiers.update(candidates)
            self._create_new_device_issue(dev)

    async def _fetch_device_data(
        self, device: dict[str, Any]
    ) -> tuple[str, dict[str, Any]] | None:
        """Fetch normalized telemetry for a single discovered device."""
        device_id = device.get("device_id") or device.get("deviceDn")
        if not device_id:
            return None

        device_dn = device.get("deviceDn", device_id)
        device_type = str(device.get("type", "")).lower()
        device_name = device.get("name", f"Device {device_id}")

        if "plant" in device_type:
            return device_id, await get_plant_data(self.client, device_dn, device_name)

        device_data: dict[str, Any] | None = None
        if "inverter" in device_type:
            device_data = await get_inverter_data(
                self.client,
                device_dn,
                device_name,
                device_id,
                include_config=self.installer,
            )
            self._update_inverter_lifecycle(
                device_id, device_data.setdefault("values", {})
            )
        elif "battery" in device_type or "energy_store" in device_type:
            device_data = await get_battery_data(
                self.client,
                device_dn,
                device_name,
                device_id,
                include_config=self.installer,
            )
        elif "emma" in device_type or "smartassistant" in device_type:
            device_data = await get_emma_data(
                self.client, device_dn, device_name, device_id
            )
        elif any(t in device_type for t in ("backupbox", "backup_box", "backup box")):
            device_data = await get_backup_box_data(
                self.client, device_dn, device_name, device_id
            )
        elif any(
            t in device_type for t in ("charger", "charging_pile", "charging pile")
        ):
            device_data = await get_car_charger_data(
                self.client,
                device_dn,
                device_name,
                device_id,
                settings=self._charger_settings,
                control=True,
            )
            values = device_data.setdefault("values", {})
            localize_departure(values)
            if charger_id := device_data.get("charger_id"):
                values.update(
                    await self._charger_statistics.read(
                        self.client,
                        device_dn,
                        charger_id,
                        ZoneInfo(self.hass.config.time_zone),
                    )
                )
        elif any(
            t in device_type
            for t in ("meter", "power_sensor", "powersensor", "power sensor")
        ):
            device_data = await get_power_sensor_data(
                self.client, device_dn, device_name, device_id
            )

        if device_data is None:
            return None

        device_data["model"] = device.get("model")
        device_data["sw_version"] = device.get("sw_version")
        device_data["sn"] = device.get("sn")
        return device_id, device_data

    async def _execute_fetches(self) -> dict[str, Any]:
        """Discover plant devices (on first run or every 15 min) and fetch telemetry."""
        # Fetch devices on first run
        if not self._devices:
            discovered_devices = await get_devices_for_plant(self.client, self.plant_id)
            self._last_device_discovery_at = time.monotonic()

            # Check if this config entry already has registered devices in HA.
            # If so, any newly discovered supported device that isn't registered,
            # confirmed, or ignored yet should raise a repair alert instead of
            # being silently skipped/unnoticed.
            dev_reg = dr.async_get(self.hass)
            reg_devices = dr.async_entries_for_config_entry(
                dev_reg, self.config_entry.entry_id
            )
            registered_ids: set[str] = set()
            for reg_dev in reg_devices:
                for domain, ident in reg_dev.identifiers:
                    if domain == DOMAIN:
                        registered_ids.add(ident)
                if reg_dev.serial_number:
                    registered_ids.add(reg_dev.serial_number)

            confirmed = set(self.config_entry.data.get("confirmed_devices", []))
            ignored = set(self.config_entry.data.get("ignored_devices", []))

            self._devices = []
            for dev in discovered_devices:
                dev_id = dev.get("device_id") or dev.get("deviceDn")
                dev_dn = dev.get("deviceDn")
                dev_sn = dev.get("sn")
                candidates = {x for x in (dev_id, dev_dn, dev_sn) if x}

                if (
                    registered_ids
                    and self._is_supported_device_type(dev.get("type"))
                    and not (candidates & registered_ids)
                    and not (candidates & confirmed)
                    and not (candidates & ignored)
                ):
                    # Raise repair but do NOT add to _known_identifiers so the
                    # issue reappears after a restart if the user dismisses it
                    # without choosing Add or Ignore.
                    self._create_new_device_issue(dev)
                    continue

                # Only track identifiers for devices that are actually used
                self._known_identifiers.update(candidates)

                if candidates & ignored:
                    continue

                self._devices.append(dev)

            # Append manual devices if not already discovered
            discovered_identifiers = set()
            for d in self._devices:
                if d.get("device_id"):
                    discovered_identifiers.add(d["device_id"])
                if d.get("deviceDn"):
                    discovered_identifiers.add(d["deviceDn"])
                if d.get("sn"):
                    discovered_identifiers.add(d["sn"])

            for manual_dev in self._manual_devices:
                man_id = manual_dev.get("device_id")
                man_dn = manual_dev.get("deviceDn", man_id)
                if man_id:
                    self._known_identifiers.add(man_id)
                if man_dn:
                    self._known_identifiers.add(man_dn)
                if man_id in discovered_identifiers or man_dn in discovered_identifiers:
                    _LOGGER.debug(
                        "Manual device %s (%s) already discovered, skipping duplicate",
                        man_id,
                        man_dn,
                    )
                    continue

                dev_type = manual_dev.get("device_type") or manual_dev.get(
                    "type", "inverter"
                )
                self._devices.append(
                    {
                        "device_id": manual_dev["device_id"],
                        "deviceDn": manual_dev.get("deviceDn", manual_dev["device_id"]),
                        "type": dev_type,
                        "name": manual_dev.get(
                            "name", f"Manual {dev_type} ({manual_dev['device_id']})"
                        ),
                    }
                )

            # Append plant device if not in devices
            if not any(d.get("type") == "plant" for d in self._devices):
                self._devices.append(
                    {
                        "device_id": self.plant_id,
                        "deviceDn": self.plant_id,
                        "type": "plant",
                        "name": f"Plant {self.plant_id}",
                    }
                )
        elif (
            time.monotonic() - self._last_device_discovery_at
            >= self._device_discovery_interval
        ):
            self._last_device_discovery_at = time.monotonic()
            await self._check_for_new_devices()

        data: dict[str, Any] = {}
        for device in self._devices:
            fetched = await self._fetch_device_data(device)
            if fetched is not None:
                dev_id, dev_data = fetched
                data[dev_id] = dev_data

        return data


class FusionSolarKioskCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """DataUpdateCoordinator for FusionSolar Kiosk mode."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        session: aiohttp.ClientSession,
        config_entry: ConfigEntry,
    ) -> None:
        """Initialize Kiosk coordinator."""
        self.kiosk_id = config_entry.data["kiosk_id"]
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"FusionSolar Kiosk {self.kiosk_id}",
            update_interval=timedelta(minutes=5),
        )
        self.session = session
        self.kiosk_url = config_entry.data["kiosk_url"]
        self.plant_id = config_entry.data.get("plant_id", f"kiosk_{self.kiosk_id}")
        self.plant_name = config_entry.data.get(
            "plant_name", f"Kiosk Plant {self.kiosk_id[:8]}"
        )
        self._kiosk = FusionSolarKiosk(session, self.kiosk_url)

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from FusionSolar Kiosk."""
        issue_id = f"kiosk_error_{self.config_entry.entry_id}"
        try:
            values = await self._kiosk.async_get_data()
        except FusionSolarKioskException as err:
            _LOGGER.error("Error communicating with FusionSolar Kiosk: %s", err)
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=True,
                is_persistent=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="kiosk_error",
                translation_placeholders={
                    "plant_name": self.plant_name,
                    "kiosk_url": self.kiosk_url,
                    "error": str(err),
                },
                data={"entry_id": self.config_entry.entry_id},
            )
            raise UpdateFailed(f"Error communicating with Kiosk: {err}") from err
        except Exception as err:
            _LOGGER.error("Unexpected error fetching Kiosk data: %s", err)
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=True,
                is_persistent=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="kiosk_error",
                translation_placeholders={
                    "plant_name": self.plant_name,
                    "kiosk_url": self.kiosk_url,
                    "error": str(err),
                },
                data={"entry_id": self.config_entry.entry_id},
            )
            raise UpdateFailed(f"Unexpected error: {err}") from err

        ir.async_delete_issue(self.hass, DOMAIN, issue_id)

        return {
            self.plant_id: {
                "device_type": "plant",
                "device_name": self.plant_name,
                "device_id": self.plant_id,
                "model": "FusionSolar Kiosk",
                "sn": self.kiosk_id,
                "values": values,
            }
        }
