"""The FusionSolar Plus V3 integration.

Handles config entry setup/unload for both credential-based and Kiosk accounts,
triggers v2-to-v3 entity registry migration when upgrading, and registers
plant/battery services such as ``fusionsolarplus.forced_charge_discharge``.
"""

import logging
from zoneinfo import ZoneInfo

import voluptuous as vol
from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api.fusionsolar_web.auth import FusionSolarAuth
from .api.fusionsolar_web.endpoints.battery import forced_charge_discharge
from .api.fusionsolar_web.endpoints.charger_control import MAX_TRIP_KWH, MIN_TRIP_KWH
from .api.fusionsolar_web.endpoints.charger_history import get_charger_history
from .api.fusionsolar_web.exceptions import FusionSolarException
from .api.fusionsolar_web.http_client import FusionSolarHttpClient
from .charger_entities import (
    WEEKDAYS,
    WINDOW_MODES,
    WINDOW_REPEATS,
    async_add_window,
    async_delete_window,
    async_set_next_ride,
    build_window,
    next_departure,
    power_range,
    resolve_charger,
)
from .const import DOMAIN
from .coordinator import FusionSolarCoordinator, FusionSolarKioskCoordinator
from .migration import (
    get_v2_entries,
    is_v2_entry,
    migrate_entity_registry_for_entries,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.TIME,
    Platform.BUTTON,
]

SERVICE_FORCED_CHARGE_DISCHARGE = "forced_charge_discharge"
FORCED_CHARGE_DISCHARGE_SCHEMA = vol.Schema(
    {
        vol.Optional("device_id"): str,
        vol.Required("mode"): vol.In(["charge", "discharge", "stop"]),
        vol.Optional("setting_mode"): vol.In(["duration", "soc"]),
        vol.Optional("power_kw"): vol.All(
            vol.Coerce(float), vol.Range(min=0.0, max=100.0)
        ),
        vol.Optional("duration_minutes"): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=1440)
        ),
        vol.Optional("target_soc"): vol.All(
            vol.Coerce(float), vol.Range(min=0.0, max=100.0)
        ),
    }
)


def _find_battery_target(
    hass: HomeAssistant, target_device: str | None
) -> tuple[FusionSolarCoordinator, str]:
    """Locate the coordinator and battery deviceDn for forced charge/discharge."""
    dev_reg = dr.async_get(hass)
    resolved_ident: str | None = None
    if target_device:
        reg_dev = dev_reg.async_get(target_device)
        if reg_dev:
            for dom, ident in reg_dev.identifiers:
                if dom == DOMAIN:
                    resolved_ident = ident
                    break

    candidates: list[tuple[FusionSolarCoordinator, str, str]] = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        coord = getattr(entry, "runtime_data", None)
        if not isinstance(coord, FusionSolarCoordinator) or not coord.data:
            continue
        for dev_id, dev_data in coord.data.items():
            if dev_data.get("device_type") != "battery":
                continue
            dev_dn = dev_data.get("device_dn") or dev_id
            candidates.append((coord, dev_id, dev_dn))

    if not candidates:
        raise ServiceValidationError("No FusionSolar battery device is loaded.")

    if target_device:
        for coord, dev_id, dev_dn in candidates:
            if target_device in (dev_id, dev_dn) or resolved_ident in (dev_id, dev_dn):
                if not coord.installer:
                    raise ServiceValidationError(
                        "Installer access must be enabled to control the battery."
                    )
                return coord, dev_dn
        raise ServiceValidationError(f"Battery device '{target_device}' was not found.")

    installer_candidates = [c for c in candidates if c[0].installer]
    if not installer_candidates:
        raise ServiceValidationError(
            "Installer access must be enabled to control the battery."
        )
    if len(installer_candidates) > 1:
        raise ServiceValidationError(
            "Multiple batteries found; please specify device_id."
        )
    return installer_candidates[0][0], installer_candidates[0][2]


def _charger_target(
    hass: HomeAssistant, device_id: str
) -> tuple[FusionSolarCoordinator, str]:
    """Resolve the selected HA device to one loaded charger and one connector."""
    device = dr.async_get(hass).async_get(device_id)
    matches = []
    if device:
        for entry in hass.config_entries.async_entries(DOMAIN):
            coord = getattr(entry, "runtime_data", None)
            if entry.entry_id not in device.config_entries or not isinstance(
                coord, FusionSolarCoordinator
            ):
                continue
            for key, data in (coord.data or {}).items():
                if (DOMAIN, key) in device.identifiers and data.get(
                    "device_type"
                ) == "car_charger":
                    matches.append((coord, data.get("connector_dn")))
    if len(matches) != 1 or not matches[0][1]:
        raise ServiceValidationError(
            "Select one loaded charger with a single identified connector."
        )
    return matches[0]


def _register_services(hass: HomeAssistant) -> None:
    """Register integration services once."""
    if hass.services.has_service(DOMAIN, SERVICE_FORCED_CHARGE_DISCHARGE):
        return

    async def handle_history(call: ServiceCall) -> dict:
        """Return historical readings without writing to Recorder."""
        coord, connector = _charger_target(hass, call.data["device_id"])
        try:
            return await get_charger_history(
                coord.client,
                connector,
                call.data["date"],
                ZoneInfo(hass.config.time_zone),
            )
        except (FusionSolarException, ClientError, TimeoutError) as err:
            raise HomeAssistantError("Could not retrieve charger history.") from err

    hass.services.async_register(
        DOMAIN,
        "get_charger_history",
        handle_history,
        schema=vol.Schema(
            {vol.Required("device_id"): str, vol.Required("date"): cv.date}
        ),
        supports_response=SupportsResponse.ONLY,
    )

    async def handle_next_ride(call: ServiceCall) -> None:
        """Set the wallbox's next ride in one step."""
        coord, key = resolve_charger(hass, call.data["device_id"])
        await async_set_next_ride(
            coord,
            key,
            next_departure(call.data["departure"], call.data.get("date")),
            call.data["energy_kwh"],
        )

    hass.services.async_register(
        DOMAIN,
        "set_next_ride",
        handle_next_ride,
        schema=vol.Schema(
            {
                vol.Required("device_id"): str,
                vol.Required("departure"): cv.time,
                vol.Optional("date"): cv.date,
                vol.Required("energy_kwh"): vol.All(
                    vol.Coerce(float), vol.Range(min=MIN_TRIP_KWH, max=MAX_TRIP_KWH)
                ),
            }
        ),
    )

    async def handle_add_window(call: ServiceCall) -> None:
        """Save a charging window for the scheduled mode."""
        coord, key = resolve_charger(hass, call.data["device_id"])
        power = call.data.get("power_kw")
        if power is None:
            power = min(11.0, power_range((coord.data or {})[key]["values"])[1])
        plan = build_window(
            call.data["start"],
            call.data["end"],
            call.data.get("days") or WINDOW_REPEATS[call.data["repeat"]],
            call.data["mode"],
            power,
        )
        await async_add_window(
            coord, key, plan, replace_once=call.data["replace_one_time"]
        )

    hass.services.async_register(
        DOMAIN,
        "add_charging_window",
        handle_add_window,
        schema=vol.Schema(
            {
                vol.Required("device_id"): str,
                vol.Required("start"): cv.datetime,
                vol.Required("end"): cv.datetime,
                vol.Optional("repeat", default="once"): vol.In(list(WINDOW_REPEATS)),
                vol.Optional("days"): vol.All(cv.ensure_list, [vol.In(list(WEEKDAYS))]),
                vol.Optional("mode", default="normal"): vol.In(list(WINDOW_MODES)),
                vol.Optional("power_kw"): vol.All(
                    vol.Coerce(float), vol.Range(min=1.4, max=22.0)
                ),
                vol.Optional("replace_one_time", default=False): cv.boolean,
            }
        ),
    )

    async def handle_delete_window(call: ServiceCall) -> None:
        """Delete one saved charging window."""
        coord, key = resolve_charger(hass, call.data["device_id"])
        await async_delete_window(coord, key, call.data["window"])

    hass.services.async_register(
        DOMAIN,
        "delete_charging_window",
        handle_delete_window,
        schema=vol.Schema(
            {
                vol.Required("device_id"): str,
                vol.Required("window"): vol.All(vol.Coerce(int), vol.Range(min=1)),
            }
        ),
    )

    async def handle_forced_charge_discharge(call: ServiceCall) -> None:
        """Validate service parameters, resolve target battery, and dispatch command."""
        mode: str = call.data["mode"]
        setting_mode: str | None = call.data.get("setting_mode")
        power_kw: float | None = call.data.get("power_kw")
        duration_minutes: int | None = call.data.get("duration_minutes")
        target_soc: float | None = call.data.get("target_soc")
        target_device: str | None = call.data.get("device_id")

        if mode in ("charge", "discharge"):
            if power_kw is None:
                raise ServiceValidationError(
                    "power_kw is required for charge and discharge."
                )
            resolved_mode = (
                setting_mode
                if setting_mode is not None
                else ("soc" if target_soc is not None else "duration")
            )
            if resolved_mode == "soc" and target_soc is None:
                raise ServiceValidationError(
                    "target_soc is required when setting_mode is 'soc'."
                )
            if resolved_mode == "duration" and duration_minutes is None:
                raise ServiceValidationError(
                    "duration_minutes is required when setting_mode is 'duration'."
                )

        coord, device_dn = _find_battery_target(hass, target_device)
        await forced_charge_discharge(
            coord.client,
            device_dn,
            mode=mode,
            power_kw=power_kw,
            duration_minutes=duration_minutes,
            target_soc=target_soc,
            setting_mode=setting_mode,
        )
        await coord.async_request_refresh()

    hass.services.async_register(
        DOMAIN,
        SERVICE_FORCED_CHARGE_DISCHARGE,
        handle_forced_charge_discharge,
        schema=FORCED_CHARGE_DISCHARGE_SCHEMA,
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up FusionSolar Plus V3 from a config entry."""
    if is_v2_entry(entry):
        v2_entries = get_v2_entries(hass)
        _LOGGER.warning(
            "FusionSolarPlus v2 config entry '%s' (%s) cannot be loaded directly. "
            "Please complete the migration repair issue.",
            entry.title,
            entry.entry_id,
        )
        ir.async_create_issue(
            hass,
            DOMAIN,
            "migrate_v2_to_v3",
            is_fixable=True,
            is_persistent=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key="migrate_v2_to_v3",
            translation_placeholders={"entry_count": str(len(v2_entries))},
        )
        return False

    login_type = entry.data.get("login_type", "credentials")

    if login_type == "credentials":
        session = async_create_clientsession(hass)
        client = FusionSolarHttpClient(session, entry.data["subdomain"])
        auth = FusionSolarAuth(client, entry.data["username"], entry.data["password"])
        coord = FusionSolarCoordinator(hass, client, auth, entry)
    elif login_type == "kiosk":
        session = async_create_clientsession(hass)
        coord = FusionSolarKioskCoordinator(hass, session, entry)
    else:
        _LOGGER.error("Unsupported login type: %s", login_type)
        return False

    # Initial data fetch
    await coord.async_config_entry_first_refresh()

    # If this entry was created by the v2 -> v3 migration flow, migrate entity
    # registry entries before platforms set up their entities so existing
    # entity_ids and user customizations are preserved in place.
    v2_entry_ids: list[str] = list(entry.data.get("_v2_migrate_entry_ids") or [])
    if v2_entry_ids:
        coord_device_ids = set((coord.data or {}).keys())
        v2_entries_to_migrate = [
            e
            for eid in v2_entry_ids
            if (e := hass.config_entries.async_get_entry(eid)) is not None
            and is_v2_entry(e)
            and (
                not coord_device_ids
                or str(e.data.get("device_id", "")) in coord_device_ids
            )
        ]
        if v2_entries_to_migrate:
            keep_legacy = bool(entry.data.get("keep_legacy_entity_ids", True))
            stats = migrate_entity_registry_for_entries(
                hass,
                v2_entries_to_migrate,
                entry,
                {},
                keep_legacy_entity_ids=keep_legacy,
                device_data=coord.data,
            )
            _LOGGER.info("v2 -> v3 entity migration stats: %s", stats)
            for old_entry in v2_entries_to_migrate:
                await hass.config_entries.async_remove(old_entry.entry_id)

        cleaned_data = dict(entry.data)
        cleaned_data.pop("_v2_migrate_entry_ids", None)
        hass.config_entries.async_update_entry(entry, data=cleaned_data)

    entry.runtime_data = coord
    _register_services(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok and entry.runtime_data:
        client = getattr(entry.runtime_data, "client", None)
        if client:
            await client.close()
    return unload_ok
