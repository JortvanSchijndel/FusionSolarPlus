"""Select platform for FusionSolar Plus V3.

Exposes installer-only enum selection entities for EMMA devices (grid
power-control mode, peak shaving mode, working mode, PV power priority).
"""

import logging
from dataclasses import dataclass
from typing import Any

from homeassistant.components.select import (
    ENTITY_ID_FORMAT,
    SelectEntity,
    SelectEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import generate_entity_id
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api.fusionsolar_web.endpoints.emma import set_emma_config_signal
from .charger_entities import async_setup_charger
from .coordinator import FusionSolarCoordinator
from .utils.helpers import build_device_info, is_installer_enabled, slugify

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class EmmaSelectDescription(SelectEntityDescription):
    """Describes a writable EMMA select entity."""

    signal_id: int
    options_map: dict[str, str]


EMMA_CONFIG_SELECTS: tuple[EmmaSelectDescription, ...] = (
    EmmaSelectDescription(
        key="active_power_control_mode",
        name="Power control mode at grid connection point",
        signal_id=21115,
        options_map={
            "0": "Unlimited",
            "5": "Zero Export Limitation",
            "6": "Limited Power Grid(kW)",
            "7": "Limited Power Grid(%)",
        },
        options=[
            "Unlimited",
            "Zero Export Limitation",
            "Limited Power Grid(kW)",
            "Limited Power Grid(%)",
        ],
        entity_category=EntityCategory.CONFIG,
    ),
    EmmaSelectDescription(
        key="peak_shaving",
        name="Peak shaving",
        signal_id=230700177,
        options_map={
            "0": "Disable",
            "1": "Active power limit",
            "2": "Apparent power limit",
        },
        options=["Disable", "Active power limit", "Apparent power limit"],
        entity_category=EntityCategory.CONFIG,
    ),
    EmmaSelectDescription(
        key="working_mode",
        name="Working mode",
        signal_id=21021,
        options_map={
            "2": "Maximum self-consumption",
            "4": "Fully fed to grid",
            "5": "TOU",
            "7": "Third-party dispatch",
        },
        options=[
            "Maximum self-consumption",
            "Fully fed to grid",
            "TOU",
            "Third-party dispatch",
        ],
        entity_category=EntityCategory.CONFIG,
    ),
    EmmaSelectDescription(
        key="pv_power_priority",
        name="PV power priority",
        signal_id=230700180,
        options_map={
            "0": "Battery first",
            "1": "Appliances first",
        },
        options=["Battery first", "Appliances first"],
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up installer-only select entities when credential + installer mode is active."""
    async_setup_charger(entry, async_add_entities, "select")

    if not is_installer_enabled(entry):
        return

    coordinator: FusionSolarCoordinator = entry.runtime_data
    added_entities: set[str] = set()

    @callback
    def async_add_new_entities() -> None:
        """Add select entities for discovered EMMA devices."""
        if not coordinator.data:
            return
        new_entities: list[SelectEntity] = []

        for device_id, device_data in coordinator.data.items():
            if device_data.get("device_type") != "emma":
                continue
            device_name = device_data.get("device_name", f"EMMA {device_id}")
            device_dn = device_data.get("device_dn") or device_id

            for desc in EMMA_CONFIG_SELECTS:
                uid = f"{device_id}_{desc.key}_select"
                if uid in added_entities:
                    continue
                added_entities.add(uid)
                new_entities.append(
                    EmmaConfigSelect(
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


class EmmaConfigSelect(CoordinatorEntity[FusionSolarCoordinator], SelectEntity):
    """Select entity for a writable EMMA configuration signal."""

    entity_description: EmmaSelectDescription

    def __init__(
        self,
        coordinator: FusionSolarCoordinator,
        device_id: str,
        device_dn: str,
        device_name: str,
        description: EmmaSelectDescription,
        device_info_data: dict[str, Any],
    ) -> None:
        """Initialize the EMMA config select entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self._device_id = device_id
        self._device_dn = device_dn
        self._label_to_code = {
            label: code for code, label in description.options_map.items()
        }

        self._attr_unique_id = f"{device_id}_{description.key}_select"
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
    def current_option(self) -> str | None:
        """Return the currently selected option label."""
        if not self.coordinator.data or self._device_id not in self.coordinator.data:
            return None
        val = (
            self.coordinator.data[self._device_id]
            .get("values", {})
            .get(self.entity_description.key)
        )
        if val is None:
            return None
        val_str = str(val)
        if val_str in self.entity_description.options_map:
            return self.entity_description.options_map[val_str]
        if val_str in self._label_to_code:
            return val_str
        return None

    async def async_select_option(self, option: str) -> None:
        """Write the selected option to the EMMA device."""
        code = self._label_to_code.get(option)
        if code is None:
            raise ValueError(f"Unsupported option '{option}' for {self.entity_id}")

        await set_emma_config_signal(
            self.coordinator.client,
            self._device_dn,
            self.entity_description.signal_id,
            code,
        )
        if self.coordinator.data and self._device_id in self.coordinator.data:
            self.coordinator.data[self._device_id].setdefault("values", {})[
                self.entity_description.key
            ] = option
            self.async_write_ha_state()
        await self.coordinator.async_request_refresh()
