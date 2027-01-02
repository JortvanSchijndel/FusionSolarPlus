"""Number platform for FusionSolar Plus V3.

Exposes installer-only numeric configuration entities for inverters (max active
power, comm-loss shutdown duration), EMMA devices (max grid/mains power), and
batteries (max charge/discharge power, end-of-charge/discharge SOC), honoring
API-reported min/max bounds when present.
"""

import logging
from dataclasses import dataclass
from typing import Any

from homeassistant.components.number import (
    ENTITY_ID_FORMAT,
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import generate_entity_id
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api.fusionsolar_web.endpoints.battery import set_battery_config_signal
from .api.fusionsolar_web.endpoints.emma import set_emma_config_signal
from .api.fusionsolar_web.endpoints.inverter import set_inverter_config_signal
from .charger_entities import async_setup_charger
from .coordinator import FusionSolarCoordinator
from .utils.helpers import build_device_info, is_installer_enabled, slugify

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class InverterNumberDescription(NumberEntityDescription):
    """Describes a writable inverter config number."""

    signal_id: int
    is_integer: bool = False


INVERTER_CONFIG_NUMBERS: tuple[InverterNumberDescription, ...] = (
    InverterNumberDescription(
        key="comm_loss_shutdown_duration",
        name="Shutdown duration during communication loss",
        signal_id=230222089,
        native_unit_of_measurement="min",
        native_min_value=1.0,
        native_max_value=120.0,
        native_step=1.0,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        is_integer=True,
    ),
    InverterNumberDescription(
        key="max_active_power",
        name="Max active power",
        signal_id=21099,
        device_class=NumberDeviceClass.POWER,
        native_unit_of_measurement="kW",
        native_min_value=0.1,
        native_max_value=100.0,
        native_step=0.001,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        is_integer=False,
    ),
)

EMMA_CONFIG_NUMBERS: tuple[InverterNumberDescription, ...] = (
    InverterNumberDescription(
        key="max_grid_power_during_battery_discharge",
        name="Maximum power from grid during battery discharge",
        signal_id=230700060,
        device_class=NumberDeviceClass.POWER,
        native_unit_of_measurement="W",
        native_min_value=0.0,
        native_max_value=1000.0,
        native_step=1.0,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        is_integer=True,
    ),
    InverterNumberDescription(
        key="maximum_mains_power",
        name="Maximum mains power",
        signal_id=230700200,
        device_class=NumberDeviceClass.POWER,
        native_unit_of_measurement="kW",
        native_min_value=0.0,
        native_max_value=25.0,
        native_step=0.001,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        is_integer=False,
    ),
)

BATTERY_CONFIG_NUMBERS: tuple[InverterNumberDescription, ...] = (
    InverterNumberDescription(
        key="max_charge_power",
        name="Maximum charge power",
        signal_id=10011,
        device_class=NumberDeviceClass.POWER,
        native_unit_of_measurement="W",
        native_min_value=200.0,
        native_max_value=10000.0,
        native_step=1.0,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        is_integer=True,
    ),
    InverterNumberDescription(
        key="max_discharge_power",
        name="Maximum discharge power",
        signal_id=10012,
        device_class=NumberDeviceClass.POWER,
        native_unit_of_measurement="W",
        native_min_value=200.0,
        native_max_value=10000.0,
        native_step=1.0,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        is_integer=True,
    ),
    InverterNumberDescription(
        key="end_of_charge_soc",
        name="End of charge SOC",
        signal_id=230320277,
        device_class=NumberDeviceClass.BATTERY,
        native_unit_of_measurement="%",
        native_min_value=90.0,
        native_max_value=100.0,
        native_step=0.1,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        is_integer=False,
    ),
    InverterNumberDescription(
        key="end_of_discharge_soc",
        name="End of discharge SOC",
        signal_id=230320278,
        device_class=NumberDeviceClass.BATTERY,
        native_unit_of_measurement="%",
        native_min_value=0.0,
        native_max_value=20.0,
        native_step=0.1,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        is_integer=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up installer-only number entities when credential + installer mode is active."""
    async_setup_charger(entry, async_add_entities, "number")

    if not is_installer_enabled(entry):
        return

    coordinator: FusionSolarCoordinator = entry.runtime_data
    added_entities: set[str] = set()

    @callback
    def async_add_new_entities() -> None:
        """Add number entities for discovered inverters."""
        if not coordinator.data:
            return
        new_entities: list[NumberEntity] = []

        for device_id, device_data in coordinator.data.items():
            device_type = device_data.get("device_type")
            if device_type == "inverter":
                device_name = device_data.get("device_name", f"Inverter {device_id}")
                device_dn = device_data.get("device_dn") or device_id

                for desc in INVERTER_CONFIG_NUMBERS:
                    uid = f"{device_id}_{desc.key}"
                    if uid in added_entities:
                        continue
                    added_entities.add(uid)
                    new_entities.append(
                        InverterConfigNumber(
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

                for desc in EMMA_CONFIG_NUMBERS:
                    uid = f"{device_id}_{desc.key}_number"
                    if uid in added_entities:
                        continue
                    added_entities.add(uid)
                    new_entities.append(
                        EmmaConfigNumber(
                            coordinator=coordinator,
                            device_id=device_id,
                            device_dn=device_dn,
                            device_name=device_name,
                            description=desc,
                            device_info_data=device_data,
                        )
                    )
            elif device_type == "battery":
                device_name = device_data.get("device_name", f"Battery {device_id}")
                device_dn = device_data.get("device_dn") or device_id

                for desc in BATTERY_CONFIG_NUMBERS:
                    uid = f"{device_id}_{desc.key}_number"
                    if uid in added_entities:
                        continue
                    added_entities.add(uid)
                    new_entities.append(
                        BatteryConfigNumber(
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


class InverterConfigNumber(CoordinatorEntity[FusionSolarCoordinator], NumberEntity):
    """Number entity for a writable inverter configuration signal."""

    entity_description: InverterNumberDescription

    def __init__(
        self,
        coordinator: FusionSolarCoordinator,
        device_id: str,
        device_dn: str,
        device_name: str,
        description: InverterNumberDescription,
        device_info_data: dict[str, Any],
    ) -> None:
        """Initialize the config number entity."""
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

    def _get_dynamic_range(self) -> dict[str, float]:
        """Return API-provided min/max range for this setting if available."""
        if not self.coordinator.data or self._device_id not in self.coordinator.data:
            return {}
        return (
            self.coordinator.data[self._device_id]
            .get("config_ranges", {})
            .get(self.entity_description.key, {})
        )

    @property
    def native_min_value(self) -> float:
        """Return minimum allowed value, preferring API range."""
        dyn = self._get_dynamic_range()
        if "min" in dyn:
            return dyn["min"]
        return float(self.entity_description.native_min_value)

    @property
    def native_max_value(self) -> float:
        """Return maximum allowed value, preferring API range."""
        dyn = self._get_dynamic_range()
        if "max" in dyn:
            return dyn["max"]
        return float(self.entity_description.native_max_value)

    @property
    def native_value(self) -> float | None:
        """Return the current setting value."""
        if not self.coordinator.data or self._device_id not in self.coordinator.data:
            return None
        val = (
            self.coordinator.data[self._device_id]
            .get("values", {})
            .get(self.entity_description.key)
        )
        if val is None:
            return None
        try:
            return float(val)
        except (TypeError, ValueError):
            return None

    async def async_set_native_value(self, value: float) -> None:
        """Write the new value to the inverter and refresh."""
        formatted: int | float = (
            round(value) if self.entity_description.is_integer else round(value, 3)
        )
        await set_inverter_config_signal(
            self.coordinator.client,
            self._device_dn,
            self.entity_description.signal_id,
            formatted,
        )
        if self.coordinator.data and self._device_id in self.coordinator.data:
            self.coordinator.data[self._device_id].setdefault("values", {})[
                self.entity_description.key
            ] = formatted
            self.async_write_ha_state()
        await self.coordinator.async_request_refresh()


class EmmaConfigNumber(InverterConfigNumber):
    """Number entity for a writable EMMA configuration signal."""

    def __init__(
        self,
        coordinator: FusionSolarCoordinator,
        device_id: str,
        device_dn: str,
        device_name: str,
        description: InverterNumberDescription,
        device_info_data: dict[str, Any],
    ) -> None:
        """Initialize the EMMA config number entity."""
        super().__init__(
            coordinator=coordinator,
            device_id=device_id,
            device_dn=device_dn,
            device_name=device_name,
            description=description,
            device_info_data=device_info_data,
        )
        self._attr_unique_id = f"{device_id}_{description.key}_number"

    async def async_set_native_value(self, value: float) -> None:
        """Write the new value to the EMMA device and refresh."""
        formatted: int | float = (
            round(value) if self.entity_description.is_integer else round(value, 3)
        )
        await set_emma_config_signal(
            self.coordinator.client,
            self._device_dn,
            self.entity_description.signal_id,
            formatted,
        )
        if self.coordinator.data and self._device_id in self.coordinator.data:
            self.coordinator.data[self._device_id].setdefault("values", {})[
                self.entity_description.key
            ] = formatted
            self.async_write_ha_state()
        await self.coordinator.async_request_refresh()


class BatteryConfigNumber(InverterConfigNumber):
    """Number entity for a writable Battery configuration signal."""

    def __init__(
        self,
        coordinator: FusionSolarCoordinator,
        device_id: str,
        device_dn: str,
        device_name: str,
        description: InverterNumberDescription,
        device_info_data: dict[str, Any],
    ) -> None:
        """Initialize the Battery config number entity."""
        super().__init__(
            coordinator=coordinator,
            device_id=device_id,
            device_dn=device_dn,
            device_name=device_name,
            description=description,
            device_info_data=device_info_data,
        )
        self._attr_unique_id = f"{device_id}_{description.key}_number"

    async def async_set_native_value(self, value: float) -> None:
        """Write the new value to the Battery device and refresh."""
        formatted: int | float = (
            round(value) if self.entity_description.is_integer else round(value, 1)
        )
        await set_battery_config_signal(
            self.coordinator.client,
            self._device_dn,
            self.entity_description.signal_id,
            formatted,
        )
        if self.coordinator.data and self._device_id in self.coordinator.data:
            self.coordinator.data[self._device_id].setdefault("values", {})[
                self.entity_description.key
            ] = formatted
            self.async_write_ha_state()
        await self.coordinator.async_request_refresh()
