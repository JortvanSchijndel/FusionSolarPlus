"""Config flow and options flow for FusionSolar Plus V3.

Supports two setup paths:
- Credential login: authenticates against Huawei UniSSO, lists plants,
  discovers devices (with a manual device fallback), and selects entity mode.
- Kiosk mode: validates a public FusionSolar Kiosk URL and extracts its ID.

Also provides Kiosk reconfiguration and an options flow that cleans up
registry entities when switching from Complex to Simple mode.
"""

import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api.fusionsolar_web.auth import FusionSolarAuth
from .api.fusionsolar_web.endpoints.plant import get_devices_for_plant, get_station_list
from .api.fusionsolar_web.exceptions import (
    AuthenticationException,
    FusionSolarException,
)
from .api.fusionsolar_web.http_client import FusionSolarHttpClient
from .api.kiosk import (
    FusionSolarKiosk,
    FusionSolarKioskException,
    FusionSolarKioskUrlError,
)
from .charger_entities import async_remove_controls
from .const import (
    CONF_ENTITY_MODE,
    CONF_INSTALLER,
    CONF_WALLBOX_CONTROL,
    DISCLAIMER_URL,
    DOMAIN,
    ENTITY_MODE_COMPLEX,
    ENTITY_MODE_SIMPLE,
    SUBDOMAINS,
)
from .descriptors import is_entity_included_for_mode

ENTITY_MODE_OPTIONS = {
    ENTITY_MODE_SIMPLE: "Simple (Essential entities)",
    ENTITY_MODE_COMPLEX: "Complex (All entities)",
}

_LOGGER = logging.getLogger(__name__)


class FusionSolarConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for FusionSolar Plus V3."""

    VERSION = 1

    def __init__(self):
        """Initialize the config flow."""
        self.login_type = None
        self.credentials_data = {}
        self.plants = []
        self.selected_plant = None
        self.devices = []
        self.entity_mode = ENTITY_MODE_SIMPLE

    async def async_step_import(self, import_data: dict[str, Any]) -> FlowResult:
        """Create a config entry programmatically (used by v2 -> v3 migration)."""
        plant_id = import_data["plant_id"]
        await self.async_set_unique_id(plant_id)
        self._abort_if_unique_id_configured()
        title = import_data.get("plant_name") or plant_id
        return self.async_create_entry(title=title, data=import_data)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step."""
        return self.async_show_menu(
            step_id="user", menu_options=["credentials", "kiosk"]
        )

    async def async_step_kiosk(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle kiosk mode setup."""
        errors: dict[str, str] = {}

        if user_input is not None:
            kiosk_url = user_input.get("kiosk_url", "").strip()
            session = async_create_clientsession(self.hass)

            try:
                kiosk = FusionSolarKiosk(session, kiosk_url)
                await kiosk.async_get_data()
                kiosk_id = kiosk.kiosk_id
                plant_name = kiosk.plant_name or f"Kiosk Plant {kiosk_id[:8]}"
            except FusionSolarKioskUrlError:
                errors["base"] = "invalid_kiosk_url"
            except FusionSolarKioskException as ex:
                _LOGGER.error("FusionSolar Kiosk error: %s", ex)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during Kiosk setup")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(f"kiosk_{kiosk_id}")
                self._abort_if_unique_id_configured()

                return self.async_create_entry(
                    title=f"FusionSolar Kiosk ({plant_name})",
                    data={
                        "login_type": "kiosk",
                        "kiosk_url": kiosk_url,
                        "kiosk_id": kiosk_id,
                        "plant_id": f"kiosk_{kiosk_id}",
                        "plant_name": plant_name,
                        CONF_ENTITY_MODE: user_input.get(
                            CONF_ENTITY_MODE, ENTITY_MODE_SIMPLE
                        ),
                    },
                )

        schema = vol.Schema(
            {
                vol.Required("kiosk_url"): str,
                vol.Required(CONF_ENTITY_MODE, default=ENTITY_MODE_SIMPLE): vol.In(
                    ENTITY_MODE_OPTIONS
                ),
            }
        )
        return self.async_show_form(
            step_id="kiosk",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle credentials input."""
        errors = {}

        if user_input is not None:
            self.credentials_data = user_input
            username = user_input["username"]
            password = user_input["password"]
            subdomain = user_input["subdomain"]

            session = async_create_clientsession(self.hass)
            client = FusionSolarHttpClient(session, subdomain)
            auth = FusionSolarAuth(client, username, password)

            try:
                await auth.login()
                self.plants = await get_station_list(client)

                if not self.plants:
                    errors["base"] = "no_plants"
                else:
                    return await self.async_step_select_plant()

            except AuthenticationException:
                errors["base"] = "auth_failed"
            except FusionSolarException as ex:
                _LOGGER.error("FusionSolar Exception: %s", ex)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during login")
                errors["base"] = "unknown"
            finally:
                await client.close()

        schema = vol.Schema(
            {
                vol.Required("username"): str,
                vol.Required("password"): str,
                vol.Required("subdomain", default="uni001eu5"): vol.In(SUBDOMAINS),
                vol.Optional(CONF_INSTALLER, default=False): bool,
            }
        )
        return self.async_show_form(
            step_id="credentials",
            data_schema=schema,
            errors=errors,
            description_placeholders={"disclaimer_url": DISCLAIMER_URL},
        )

    async def async_step_select_plant(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle plant selection."""
        errors = {}
        if user_input is not None:
            self.selected_plant = next(
                (p for p in self.plants if p["dn"] == user_input["plant_id"]), None
            )

            await self.async_set_unique_id(self.selected_plant["dn"])
            self._abort_if_unique_id_configured()

            # Fetch devices for plant
            session = async_create_clientsession(self.hass)
            client = FusionSolarHttpClient(session, self.credentials_data["subdomain"])
            auth = FusionSolarAuth(
                client,
                self.credentials_data["username"],
                self.credentials_data["password"],
            )

            try:
                await auth.login()
                self.devices = await get_devices_for_plant(
                    client, self.selected_plant["dn"]
                )
                return await self.async_step_confirm_devices()
            except AuthenticationException:
                errors["base"] = "auth_failed"
            except FusionSolarException as ex:
                _LOGGER.error("FusionSolar Exception fetching devices: %s", ex)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error fetching devices")
                errors["base"] = "unknown"
            finally:
                await client.close()

        plants_dict = {
            p["dn"]: f"{p.get('name', p['dn'])} ({p['dn']})" for p in self.plants
        }

        schema = vol.Schema({vol.Required("plant_id"): vol.In(plants_dict)})
        return self.async_show_form(
            step_id="select_plant", data_schema=schema, errors=errors
        )

    async def async_step_confirm_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Confirm devices and optionally route to manual addition."""
        if user_input is not None:
            entry_title = self.selected_plant.get("name", self.selected_plant["dn"])
            self.entity_mode = user_input.get(CONF_ENTITY_MODE, ENTITY_MODE_SIMPLE)
            if user_input["add_detected_devices"]:
                return self.async_create_entry(
                    title=entry_title,
                    data={
                        "login_type": "credentials",
                        "username": self.credentials_data["username"],
                        "password": self.credentials_data["password"],
                        "subdomain": self.credentials_data["subdomain"],
                        "plant_id": self.selected_plant["dn"],
                        "plant_name": self.selected_plant.get(
                            "name", self.selected_plant["dn"]
                        ),
                        "manual_devices": [],
                        CONF_ENTITY_MODE: self.entity_mode,
                        CONF_INSTALLER: bool(
                            self.credentials_data.get(CONF_INSTALLER, False)
                        ),
                    },
                )
            else:
                return await self.async_step_manual_device()

        devices_list_str = "\n".join(
            [
                f"- {d.get('name', 'Unknown')} ({d.get('type', 'Unknown Type')}): {d.get('device_id', 'Unknown ID')}"
                for d in self.devices
            ]
        )
        if not self.devices:
            devices_list_str = "No devices detected."

        schema = vol.Schema(
            {
                vol.Required("add_detected_devices", default=True): bool,
                vol.Required(CONF_ENTITY_MODE, default=ENTITY_MODE_SIMPLE): vol.In(
                    ENTITY_MODE_OPTIONS
                ),
            }
        )

        return self.async_show_form(
            step_id="confirm_devices",
            data_schema=schema,
            description_placeholders={"devices_list": devices_list_str},
        )

    async def async_step_manual_device(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manually add a device."""
        if user_input is not None:
            entry_title = self.selected_plant.get("name", self.selected_plant["dn"])
            return self.async_create_entry(
                title=entry_title,
                data={
                    "login_type": "credentials",
                    "username": self.credentials_data["username"],
                    "password": self.credentials_data["password"],
                    "subdomain": self.credentials_data["subdomain"],
                    "plant_id": self.selected_plant["dn"],
                    "plant_name": self.selected_plant.get(
                        "name", self.selected_plant["dn"]
                    ),
                    "manual_devices": [user_input],
                    CONF_ENTITY_MODE: self.entity_mode,
                    CONF_INSTALLER: bool(
                        self.credentials_data.get(CONF_INSTALLER, False)
                    ),
                },
            )

        schema = vol.Schema(
            {
                vol.Required("device_id"): str,
                vol.Required("device_type", default="inverter"): vol.In(
                    ["inverter", "battery", "power_sensor", "dongle"]
                ),
            }
        )

        return self.async_show_form(step_id="manual_device", data_schema=schema)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle reconfiguration of an existing Kiosk entry."""
        reconfigure_entry = self._get_reconfigure_entry()
        if reconfigure_entry.data.get("login_type") != "kiosk":
            return self.async_abort(reason="reconfigure_not_supported")

        errors: dict[str, str] = {}
        current_url = reconfigure_entry.data.get("kiosk_url", "")

        if user_input is not None:
            new_url = user_input.get("kiosk_url", "").strip()
            session = async_create_clientsession(self.hass)

            try:
                kiosk = FusionSolarKiosk(session, new_url)
                await kiosk.async_get_data()
                new_data = dict(reconfigure_entry.data)
                new_data["kiosk_url"] = new_url
                new_data["kiosk_id"] = kiosk.kiosk_id
                if kiosk.plant_name:
                    new_data["plant_name"] = kiosk.plant_name

                self.hass.config_entries.async_update_entry(
                    reconfigure_entry, data=new_data
                )
                ir.async_delete_issue(
                    self.hass, DOMAIN, f"kiosk_error_{reconfigure_entry.entry_id}"
                )
                await self.hass.config_entries.async_reload(reconfigure_entry.entry_id)
                return self.async_abort(reason="reconfigure_successful")
            except FusionSolarKioskUrlError:
                errors["base"] = "invalid_kiosk_url"
            except FusionSolarKioskException as ex:
                _LOGGER.error("FusionSolar Kiosk reconfigure error: %s", ex)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during Kiosk reconfigure")
                errors["base"] = "unknown"

        schema = vol.Schema(
            {
                vol.Required("kiosk_url", default=current_url): str,
            }
        )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=schema,
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Return the options flow for this handler."""
        return FusionSolarOptionsFlow()


class FusionSolarOptionsFlow(config_entries.OptionsFlow):
    """Handle options flow for FusionSolar Plus V3."""

    def _has_wallbox(self) -> bool:
        """Return True if the plant has a wallbox that can be controlled."""
        coordinator = getattr(self.config_entry, "runtime_data", None)
        data = getattr(coordinator, "data", None)
        return isinstance(data, dict) and any(
            device.get("charger_id") for device in data.values()
        )

    def _cleanup_excluded_entities(self, entity_mode: str) -> None:
        """Remove entities that are excluded in the newly selected entity mode."""
        if entity_mode != ENTITY_MODE_SIMPLE:
            return
        coordinator = getattr(self.config_entry, "runtime_data", None)
        coord_data = getattr(coordinator, "data", None) or {}
        if not coord_data:
            return
        ent_reg = er.async_get(self.hass)
        for reg_entry in er.async_entries_for_config_entry(
            ent_reg, self.config_entry.entry_id
        ):
            for device_id, dev_data in coord_data.items():
                prefix = f"{device_id}_"
                if reg_entry.unique_id.startswith(prefix):
                    key = reg_entry.unique_id[len(prefix) :]
                    device_type = dev_data.get("device_type", "")
                    if not is_entity_included_for_mode(device_type, key, entity_mode):
                        ent_reg.async_remove(reg_entry.entity_id)
                    break

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage the integration options."""
        is_kiosk = self.config_entry.data.get("login_type") == "kiosk"
        errors: dict[str, str] = {}
        current_url = self.config_entry.data.get("kiosk_url", "")
        current_mode = self.config_entry.options.get(
            CONF_ENTITY_MODE,
            self.config_entry.data.get(CONF_ENTITY_MODE, ENTITY_MODE_COMPLEX),
        )
        current_installer = bool(
            self.config_entry.options.get(
                CONF_INSTALLER, self.config_entry.data.get(CONF_INSTALLER, False)
            )
        )

        current_control = bool(
            self.config_entry.options.get(
                CONF_WALLBOX_CONTROL,
                self.config_entry.data.get(CONF_WALLBOX_CONTROL, False),
            )
        )

        if user_input is not None:
            new_mode = user_input.get(CONF_ENTITY_MODE, current_mode)
            new_data = dict(self.config_entry.data)
            new_data[CONF_ENTITY_MODE] = new_mode
            if not is_kiosk:
                new_data[CONF_INSTALLER] = bool(
                    user_input.get(CONF_INSTALLER, current_installer)
                )
                new_data[CONF_WALLBOX_CONTROL] = bool(
                    user_input.get(CONF_WALLBOX_CONTROL, current_control)
                )

            if is_kiosk:
                new_url = user_input.get("kiosk_url", "").strip()
                session = async_create_clientsession(self.hass)
                try:
                    kiosk = FusionSolarKiosk(session, new_url)
                    await kiosk.async_get_data()
                    new_data["kiosk_url"] = new_url
                    new_data["kiosk_id"] = kiosk.kiosk_id
                    if kiosk.plant_name:
                        new_data["plant_name"] = kiosk.plant_name
                except FusionSolarKioskUrlError:
                    errors["base"] = "invalid_kiosk_url"
                except FusionSolarKioskException as ex:
                    _LOGGER.error("FusionSolar Kiosk options update error: %s", ex)
                    errors["base"] = "cannot_connect"
                except Exception:
                    _LOGGER.exception("Unexpected error during Kiosk options update")
                    errors["base"] = "unknown"

            if not errors:
                self.hass.config_entries.async_update_entry(
                    self.config_entry, data=new_data
                )
                self._cleanup_excluded_entities(new_mode)
                if current_control and not new_data.get(CONF_WALLBOX_CONTROL):
                    async_remove_controls(self.hass, self.config_entry)
                if is_kiosk:
                    ir.async_delete_issue(
                        self.hass, DOMAIN, f"kiosk_error_{self.config_entry.entry_id}"
                    )
                await self.hass.config_entries.async_reload(self.config_entry.entry_id)
                return self.async_create_entry(title="", data={})

        fields: dict[Any, Any] = {}
        if is_kiosk:
            fields[vol.Required("kiosk_url", default=current_url)] = str
        else:
            fields[vol.Optional(CONF_INSTALLER, default=current_installer)] = bool
            if current_control or self._has_wallbox():
                fields[vol.Optional(CONF_WALLBOX_CONTROL, default=current_control)] = (
                    bool
                )
        fields[vol.Required(CONF_ENTITY_MODE, default=current_mode)] = vol.In(
            ENTITY_MODE_OPTIONS
        )

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(fields),
            errors=errors,
            description_placeholders={"disclaimer_url": DISCLAIMER_URL},
        )
