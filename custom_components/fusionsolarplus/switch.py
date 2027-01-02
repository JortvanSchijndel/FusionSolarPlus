"""Switch platform for FusionSolar Plus V3.

Exposes installer-only control switches for inverters (power on/off via
``randomVal`` password verification, plus grid/comm-loss/schedule settings)
and EMMA devices (AC charging, seamless switchover, high feed-in shutdown).
"""

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import (
    ENTITY_ID_FORMAT,
    SwitchDeviceClass,
    SwitchEntity,
    SwitchEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import generate_entity_id
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api.fusionsolar_web.endpoints.emma import set_emma_config_signal
from .api.fusionsolar_web.endpoints.inverter import (
    SIGNAL_INVERTER_POWER_OFF,
    SIGNAL_INVERTER_POWER_ON,
    set_inverter_config_signal,
    toggle_inverter_power,
)
from .charger_entities import async_setup_charger
from .coordinator import FusionSolarCoordinator
from .utils.helpers import build_device_info, is_installer_enabled, slugify

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class InverterSwitchDescription(SwitchEntityDescription):
    """Describes a writable inverter config switch."""

    signal_id: int


INVERTER_CONFIG_SWITCHES: tuple[InverterSwitchDescription, ...] = (
    InverterSwitchDescription(
        key="auto_startup_grid_recovery",
        name="Automatic startup upon grid recovery",
        signal_id=230221005,
        entity_category=EntityCategory.CONFIG,
    ),
    InverterSwitchDescription(
        key="auto_shutdown_comm_loss",
        name="Automatic shutdown upon communication loss",
        signal_id=230222087,
        entity_category=EntityCategory.CONFIG,
    ),
    InverterSwitchDescription(
        key="auto_startup_comm_recovery",
        name="Automatic startup upon communication recovery",
        signal_id=230222088,
        entity_category=EntityCategory.CONFIG,
    ),
    InverterSwitchDescription(
        key="remote_power_schedule",
        name="Remote power schedule",
        signal_id=230222675,
        entity_category=EntityCategory.CONFIG,
    ),
)

EMMA_CONFIG_SWITCHES: tuple[InverterSwitchDescription, ...] = (
    InverterSwitchDescription(
        key="charge_from_ac",
        name="Charge from AC",
        signal_id=230700278,
        entity_category=EntityCategory.CONFIG,
    ),
    InverterSwitchDescription(
        key="seamless_switchover",
        name="Seamless switchover",
        signal_id=230700195,
        entity_category=EntityCategory.CONFIG,
    ),
    InverterSwitchDescription(
        key="shutdown_at_high_feed_in_power",
        name="Shutdown at high feed-in power",
        signal_id=230700213,
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up installer-only switch entities when credential + installer mode is active."""
    async_setup_charger(entry, async_add_entities, "switch")

    if not is_installer_enabled(entry):
        return

    coordinator: FusionSolarCoordinator = entry.runtime_data
    password = entry.data.get("password", "") if isinstance(entry.data, Mapping) else ""
    added_entities: set[str] = set()

    @callback
    def async_add_new_entities() -> None:
        """Add switch entities for discovered inverters."""
        if not coordinator.data:
            return
        new_entities: list[SwitchEntity] = []

        for device_id, device_data in coordinator.data.items():
            device_type = device_data.get("device_type")
            if device_type == "inverter":
                device_name = device_data.get("device_name", f"Inverter {device_id}")
                device_dn = device_data.get("device_dn") or device_id

                power_uid = f"{device_id}_power_switch"
                if power_uid not in added_entities:
                    added_entities.add(power_uid)
                    new_entities.append(
                        InverterPowerSwitch(
                            coordinator=coordinator,
                            device_id=device_id,
                            device_dn=device_dn,
                            device_name=device_name,
                            device_info_data=device_data,
                            password=password,
                        )
                    )

                for desc in INVERTER_CONFIG_SWITCHES:
                    uid = f"{device_id}_{desc.key}"
                    if uid in added_entities:
                        continue
                    added_entities.add(uid)
                    new_entities.append(
                        InverterConfigSwitch(
                            coordinator=coordinator,
                            device_id=device_id,
                            device_dn=device_dn,
                            device_name=device_name,
                            description=desc,
                            device_info_data=device_data,
                        )
                    )
            elif device_type == "emma":
                device_name = device_data.get("device_name", f"EMMA {device_id}")
                device_dn = device_data.get("device_dn") or device_id

                for desc in EMMA_CONFIG_SWITCHES:
                    uid = f"{device_id}_{desc.key}_switch"
                    if uid in added_entities:
                        continue
                    added_entities.add(uid)
                    new_entities.append(
                        EmmaConfigSwitch(
                            coordinator=coordinator,
                            device_id=device_id,
                            device_dn=device_dn,
                            device_name=device_name,
                            description=desc,
                            device_info_data=device_data,
                        )
                    )

        if new_entities:
            async_add_entities(new_entities)

    async_add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(async_add_new_entities))


class InverterPowerSwitch(CoordinatorEntity[FusionSolarCoordinator], SwitchEntity):
    """Switch to turn a Huawei inverter on or off."""

    _attr_device_class = SwitchDeviceClass.SWITCH

    def __init__(
        self,
        coordinator: FusionSolarCoordinator,
        device_id: str,
        device_dn: str,
        device_name: str,
        device_info_data: dict[str, Any],
        password: str,
    ) -> None:
        """Initialize the inverter power switch."""
        super().__init__(coordinator)
        self._device_id = device_id
        self._device_dn = device_dn
        self._password = password
        self._is_toggling = False
        self._optimistic_state: bool | None = None

        self._attr_unique_id = f"{device_id}_power_switch"
        self._attr_name = f"{device_name} Power"
        self._attr_device_info = build_device_info(
            device_id, device_name, device_info_data
        )

        object_id = f"fsp_{slugify(device_id)}_power"
        self._attr_suggested_object_id = object_id
        self.entity_id = generate_entity_id(
            ENTITY_ID_FORMAT, object_id, hass=coordinator.hass
        )

    @property
    def available(self) -> bool:
        """Return True if entity is available and not mid-toggle."""
        return not self._is_toggling and super().available

    @property
    def is_on(self) -> bool | None:
        """Return True if the inverter is on based on inverter_status."""
        if self._is_toggling and self._optimistic_state is not None:
            return self._optimistic_state

        if not self.coordinator.data or self._device_id not in self.coordinator.data:
            return self._optimistic_state

        status = (
            self.coordinator.data[self._device_id]
            .get("values", {})
            .get("inverter_status")
        )
        if status is None:
            return False
        status_str = str(status).strip().lower()
        return (
            status_str not in ("-", "shutdown")
            and "instructed shutdown" not in status_str
        )

    @property
    def icon(self) -> str:
        """Return icon reflecting power state."""
        return "mdi:power" if self.is_on else "mdi:power-off"

    async def _toggle_device(self, signal_id: str, new_state: bool) -> None:
        """Send turn on/off command with 30s cooldown."""
        if self._is_toggling:
            _LOGGER.warning("Inverter %s is already changing state", self._device_id)
            return

        self._is_toggling = True
        self._optimistic_state = new_state
        self.async_write_ha_state()

        try:
            await toggle_inverter_power(
                self.coordinator.client,
                self._device_dn,
                signal_id,
                self._password,
                "0",
            )
            _LOGGER.info(
                "Successfully sent turn %s command to inverter %s",
                "on" if new_state else "off",
                self._device_id,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.error("Failed to toggle inverter %s: %s", self._device_id, err)
            self._optimistic_state = not new_state
        finally:
            await asyncio.sleep(30)
            self._is_toggling = False
            self._optimistic_state = None
            self.async_write_ha_state()
            await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the inverter on."""
        await self._toggle_device(SIGNAL_INVERTER_POWER_ON, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the inverter off."""
        await self._toggle_device(SIGNAL_INVERTER_POWER_OFF, False)


class InverterConfigSwitch(CoordinatorEntity[FusionSolarCoordinator], SwitchEntity):
    """Switch for a boolean/enum inverter configuration signal."""

    entity_description: InverterSwitchDescription

    def __init__(
        self,
        coordinator: FusionSolarCoordinator,
        device_id: str,
        device_dn: str,
        device_name: str,
        description: InverterSwitchDescription,
        device_info_data: dict[str, Any],
    ) -> None:
        """Initialize the config switch."""
        super().__init__(coordinator)
        self.entity_description = description
        self._device_id = device_id
        self._device_dn = device_dn

        self._attr_unique_id = f"{device_id}_{description.key}"
        self._attr_name = f"{device_name} {description.name}"
        self._attr_device_info = build_device_info(
            device_id, device_name, device_info_data
        )

        object_id = f"fsp_{slugify(device_id)}_{slugify(description.name)}"
        self._attr_suggested_object_id = object_id
        self.entity_id = generate_entity_id(
            ENTITY_ID_FORMAT, object_id, hass=coordinator.hass
        )

    @property
    def is_on(self) -> bool | None:
        """Return True if the config signal is enabled ('1')."""
        if not self.coordinator.data or self._device_id not in self.coordinator.data:
            return None
        val = (
            self.coordinator.data[self._device_id]
            .get("values", {})
            .get(self.entity_description.key)
        )
        if val is None:
            return None
        return str(val) == "1"

    async def _set_enabled(self, enabled: bool) -> None:
        """Write '1' or '0' to the config signal and refresh."""
        target = "1" if enabled else "0"
        await set_inverter_config_signal(
            self.coordinator.client,
            self._device_dn,
            self.entity_description.signal_id,
            target,
        )
        if self.coordinator.data and self._device_id in self.coordinator.data:
            self.coordinator.data[self._device_id].setdefault("values", {})[
                self.entity_description.key
            ] = target
            self.async_write_ha_state()
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the setting."""
        await self._set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the setting."""
        await self._set_enabled(False)


class EmmaConfigSwitch(CoordinatorEntity[FusionSolarCoordinator], SwitchEntity):
    """Switch for a boolean/enum EMMA configuration signal."""

    entity_description: InverterSwitchDescription

    def __init__(
        self,
        coordinator: FusionSolarCoordinator,
        device_id: str,
        device_dn: str,
        device_name: str,
        description: InverterSwitchDescription,
        device_info_data: dict[str, Any],
    ) -> None:
        """Initialize the EMMA config switch."""
        super().__init__(coordinator)
        self.entity_description = description
        self._device_id = device_id
        self._device_dn = device_dn

        self._attr_unique_id = f"{device_id}_{description.key}_switch"
        self._attr_name = f"{device_name} {description.name}"
        self._attr_device_info = build_device_info(
            device_id, device_name, device_info_data
        )

        object_id = f"fsp_{slugify(device_id)}_{slugify(description.name)}"
        self._attr_suggested_object_id = object_id
        self.entity_id = generate_entity_id(
            ENTITY_ID_FORMAT, object_id, hass=coordinator.hass
        )

    @property
    def is_on(self) -> bool | None:
        """Return True if the config signal is enabled ('1' or 'Enable')."""
        if not self.coordinator.data or self._device_id not in self.coordinator.data:
            return None
        val = (
            self.coordinator.data[self._device_id]
            .get("values", {})
            .get(self.entity_description.key)
        )
        if val is None:
            return None
        norm = str(val).strip().lower()
        if norm in ("1", "enable", "enabled", "true", "on"):
            return True
        if norm in ("0", "disable", "disabled", "false", "off"):
            return False
        return None

    async def _set_enabled(self, enabled: bool) -> None:
        """Write '1' or '0' to the EMMA config signal and refresh."""
        target = "1" if enabled else "0"
        await set_emma_config_signal(
            self.coordinator.client,
            self._device_dn,
            self.entity_description.signal_id,
            target,
        )
        if self.coordinator.data and self._device_id in self.coordinator.data:
            self.coordinator.data[self._device_id].setdefault("values", {})[
                self.entity_description.key
            ] = "Enable" if enabled else "Disable"
            self.async_write_ha_state()
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the setting."""
        await self._set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the setting."""
        await self._set_enabled(False)
