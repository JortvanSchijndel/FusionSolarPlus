"""Repairs platform for FusionSolar Plus V3.

Provides interactive repair flows for:
- ``migrate_v2_to_v3``: consolidates per-device v2 entries into plant-level v3 entries.
- ``new_device_*``: lets the user add or ignore newly discovered plant hardware.
- ``kiosk_error_*``: lets the user update an expired or broken Kiosk URL.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries, data_entry_flow
from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api.fusionsolar_web.auth import FusionSolarAuth
from .api.fusionsolar_web.endpoints.plant import get_station_list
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
from .const import (
    CONF_ENTITY_MODE,
    CONF_INSTALLER,
    DOMAIN,
    ENTITY_MODE_COMPLEX,
    ENTITY_MODE_SIMPLE,
    SUBDOMAINS,
)
from .migration import (
    get_v2_entries,
    get_v2_entry_credentials,
    group_v2_entries_by_account,
)

_LOGGER = logging.getLogger(__name__)


class KioskErrorRepairFlow(RepairsFlow):
    """Handler for fixing a broken or expired Kiosk URL."""

    def __init__(self, issue_id: str, data: dict[str, Any] | None) -> None:
        """Initialize the repair flow."""
        super().__init__()
        self._issue_id = issue_id
        self._data = data or {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> data_entry_flow.FlowResult:
        """Redirect initial step (which receives issue metadata) to confirm form."""
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> data_entry_flow.FlowResult:
        """Handle the Kiosk URL update form."""
        errors: dict[str, str] = {}
        entry_id = self._data.get("entry_id")
        entry = self.hass.config_entries.async_get_entry(entry_id) if entry_id else None
        current_url = entry.data.get("kiosk_url", "") if entry else ""

        if user_input is not None:
            new_url = user_input.get("kiosk_url", "").strip()
            session = async_create_clientsession(self.hass)
            try:
                kiosk = FusionSolarKiosk(session, new_url)
                await kiosk.async_get_data()
                if entry is not None:
                    new_data = dict(entry.data)
                    new_data["kiosk_url"] = new_url
                    new_data["kiosk_id"] = kiosk.kiosk_id
                    if kiosk.plant_name:
                        new_data["plant_name"] = kiosk.plant_name
                    self.hass.config_entries.async_update_entry(entry, data=new_data)
                    await self.hass.config_entries.async_reload(entry.entry_id)
                ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
                return self.async_create_entry(title="", data={})
            except FusionSolarKioskUrlError:
                errors["base"] = "invalid_kiosk_url"
            except FusionSolarKioskException as ex:
                _LOGGER.error("FusionSolar Kiosk repair validation error: %s", ex)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during Kiosk repair flow")
                errors["base"] = "unknown"

        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema(
                {vol.Required("kiosk_url", default=current_url): str}
            ),
            errors=errors,
        )


class NewDeviceRepairFlow(RepairsFlow):
    """Handler for adding or ignoring a newly discovered FusionSolar device."""

    def __init__(self, issue_id: str, data: dict[str, Any] | None) -> None:
        """Initialize the repair flow."""
        super().__init__()
        self._issue_id = issue_id
        self._data = data or {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> data_entry_flow.FlowResult:
        """Redirect initial step (which receives issue metadata) to confirm form."""
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> data_entry_flow.FlowResult:
        """Ask the user whether to add the newly discovered device."""
        entry_id = self._data.get("entry_id")
        entry = self.hass.config_entries.async_get_entry(entry_id) if entry_id else None

        if user_input is not None and "add_device" in user_input:
            add_device = user_input.get("add_device", True)
            if entry is not None:
                new_data = dict(entry.data)
                if add_device:
                    confirmed = list(new_data.get("confirmed_devices", []))
                    for key in ("device_id", "device_dn"):
                        val = self._data.get(key)
                        if val and val not in confirmed:
                            confirmed.append(val)
                    new_data["confirmed_devices"] = confirmed
                    self.hass.config_entries.async_update_entry(entry, data=new_data)
                    await self.hass.config_entries.async_reload(entry.entry_id)
                else:
                    ignored = list(new_data.get("ignored_devices", []))
                    for key in ("device_id", "device_dn"):
                        val = self._data.get(key)
                        if val and val not in ignored:
                            ignored.append(val)
                    new_data["ignored_devices"] = ignored
                    self.hass.config_entries.async_update_entry(entry, data=new_data)

            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
            return self.async_create_entry(title="", data={})

        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({vol.Required("add_device", default=True): bool}),
            description_placeholders={
                "device_name": str(self._data.get("device_name") or "Unknown"),
                "device_type": str(self._data.get("device_type") or "Unknown"),
                "device_id": str(self._data.get("device_id") or "Unknown"),
            },
        )


_ISSUES_URL = "https://github.com/JortvanSchijndel/FusionSolarPlus/issues"
_ENTITY_MODE_OPTIONS = {
    ENTITY_MODE_SIMPLE: "Simple (Essential entities)",
    ENTITY_MODE_COMPLEX: "Complex (All entities)",
}


class MigrationRepairFlow(RepairsFlow):
    """Guided repair flow for migrating FusionSolarPlus v2 entries to v3."""

    def __init__(self, issue_id: str, data: dict[str, Any] | None) -> None:
        """Initialize the migration repair flow."""
        super().__init__()
        self._issue_id = issue_id
        self._data = data or {}
        self._keep_legacy_entity_ids = True
        self._entity_mode = ENTITY_MODE_COMPLEX

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> data_entry_flow.FlowResult:
        """Redirect initial step (which receives issue metadata) to confirm form."""
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> data_entry_flow.FlowResult:
        """Show migration overview and entity/mode preferences."""
        v2_entries = get_v2_entries(self.hass)
        if not v2_entries:
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
            return self.async_create_entry(title="", data={})

        if user_input is not None:
            self._keep_legacy_entity_ids = bool(
                user_input.get("keep_legacy_entity_ids", True)
            )
            self._entity_mode = user_input.get(CONF_ENTITY_MODE, ENTITY_MODE_COMPLEX)
            error = await self._async_try_migrate_all(v2_entries)
            if error is None:
                ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
                return self.async_create_entry(title="", data={})
            return await self.async_step_credentials(initial_error=error)

        ent_reg = er.async_get(self.hass)
        entity_count = sum(
            len(er.async_entries_for_config_entry(ent_reg, e.entry_id))
            for e in v2_entries
        )
        devices_summary = ", ".join(
            f"{e.data.get('device_name', e.title)} ({e.data.get('device_type', 'Device')})"
            for e in v2_entries
        )
        grouped = group_v2_entries_by_account(v2_entries)
        account_summary = ", ".join(f"{u} ({s})" for u, s in grouped)

        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema(
                {
                    vol.Required("keep_legacy_entity_ids", default=True): bool,
                    vol.Required(CONF_ENTITY_MODE, default=ENTITY_MODE_COMPLEX): vol.In(
                        _ENTITY_MODE_OPTIONS
                    ),
                }
            ),
            description_placeholders={
                "entry_count": str(len(v2_entries)),
                "entity_count": str(entity_count),
                "devices_summary": devices_summary,
                "account_summary": account_summary,
                "issues_url": _ISSUES_URL,
            },
        )

    async def async_step_credentials(
        self,
        user_input: dict[str, Any] | None = None,
        initial_error: str | None = None,
    ) -> data_entry_flow.FlowResult:
        """Prompt for updated credentials if auto-login failed or user opted to edit."""
        errors: dict[str, str] = {}
        if initial_error:
            errors["base"] = initial_error

        v2_entries = get_v2_entries(self.hass)
        if not v2_entries:
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
            return self.async_create_entry(title="", data={})

        default_user, default_pass, default_sub, default_inst = (
            get_v2_entry_credentials(v2_entries[0])
        )

        if user_input is not None:
            error = await self._async_try_migrate_all(
                v2_entries,
                override_credentials=(
                    user_input["username"],
                    user_input["password"],
                    user_input["subdomain"],
                    bool(user_input.get(CONF_INSTALLER, False)),
                ),
            )
            if error is None:
                ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
                return self.async_create_entry(title="", data={})
            errors["base"] = error

        return self.async_show_form(
            step_id="credentials",
            data_schema=vol.Schema(
                {
                    vol.Required("username", default=default_user): str,
                    vol.Required("password", default=default_pass): str,
                    vol.Required("subdomain", default=default_sub): vol.In(SUBDOMAINS),
                    vol.Optional(CONF_INSTALLER, default=default_inst): bool,
                }
            ),
            errors=errors,
        )

    async def _async_try_migrate_all(
        self,
        v2_entries: list[config_entries.ConfigEntry],
        override_credentials: tuple[str, str, str, bool] | None = None,
    ) -> str | None:
        """Authenticate, fetch plants, and create v3 entries for v2 accounts."""
        if override_credentials:
            account_groups = {
                (override_credentials[0], override_credentials[2]): (
                    override_credentials,
                    v2_entries,
                )
            }
        else:
            account_groups = {
                acct: (get_v2_entry_credentials(entries[0]), entries)
                for acct, entries in group_v2_entries_by_account(v2_entries).items()
            }

        for creds, entries in account_groups.values():
            username, password, subdomain, installer = creds
            session = async_create_clientsession(self.hass)
            client = FusionSolarHttpClient(session, subdomain)
            auth = FusionSolarAuth(client, username, password)
            try:
                await auth.login()
                plants = await get_station_list(client)
            except AuthenticationException:
                return "auth_failed"
            except FusionSolarException as ex:
                _LOGGER.error("FusionSolar migration connection error: %s", ex)
                return "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during v2 -> v3 migration")
                return "unknown"
            finally:
                await client.close()

            if not plants:
                return "no_plants"

            v2_entry_ids = [e.entry_id for e in entries]
            for plant in plants:
                plant_dn = plant["dn"]
                plant_name = plant.get("name", plant_dn)
                await self.hass.config_entries.flow.async_init(
                    DOMAIN,
                    context={"source": config_entries.SOURCE_IMPORT},
                    data={
                        "login_type": "credentials",
                        "username": username,
                        "password": password,
                        "subdomain": subdomain,
                        "plant_id": plant_dn,
                        "plant_name": plant_name,
                        "manual_devices": [],
                        CONF_ENTITY_MODE: self._entity_mode,
                        CONF_INSTALLER: installer,
                        "keep_legacy_entity_ids": self._keep_legacy_entity_ids,
                        "_v2_migrate_entry_ids": v2_entry_ids,
                    },
                )

        return None


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, Any] | None,
) -> RepairsFlow:
    """Create a fix flow for FusionSolar issues."""
    if issue_id == "migrate_v2_to_v3":
        return MigrationRepairFlow(issue_id, data)
    if issue_id.startswith("new_device_"):
        return NewDeviceRepairFlow(issue_id, data)
    return KioskErrorRepairFlow(issue_id, data)
