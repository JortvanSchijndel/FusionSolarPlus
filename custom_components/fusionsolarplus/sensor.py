"""Sensor platform for FusionSolar Plus V3.

Dynamically creates sensor entities as coordinator data arrives, filtering by
the configured entity mode (Simple vs Complex), guarding ``TOTAL_INCREASING``
counters with :class:`IncreasingValueFilter`, restoring inverter lifecycle
timestamps, and resolving dynamic currency units for plant income sensors.
"""

import datetime
import logging
from typing import Any

from homeassistant.components.sensor import (
    ENTITY_ID_FORMAT,
    SensorDeviceClass,
    SensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import generate_entity_id
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .charger_entities import async_setup_charger
from .const import CURRENCY_MAP, DOMAIN
from .coordinator import FusionSolarCoordinator
from .descriptors import (
    SUPPORTED_DEVICE_TYPES,
    is_entity_included_for_mode,
    resolve_descriptor,
)
from .utils.filters import IncreasingValueFilter
from .utils.helpers import build_device_info, get_entity_mode, slugify

_LOGGER = logging.getLogger(__name__)

# Keys that have no descriptor are silently skipped. We log each (device_id, key) pair
# at most once so the log isn't flooded on every coordinator refresh.
_UNRESOLVED_LOGGED: set[str] = set()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the sensor platform and listen for newly discovered entities."""
    async_setup_charger(entry, async_add_entities, "sensor")

    coordinator: FusionSolarCoordinator = entry.runtime_data
    entity_reg = er.async_get(hass)
    entity_mode = get_entity_mode(entry)
    added_entities: set[str] = set()

    @callback
    def async_add_new_entities() -> None:
        """Create sensor entities for any newly reported keys in coordinator data."""
        new_entities = []

        for device_id, device_data in coordinator.data.items():
            device_type = device_data.get("device_type")
            device_name = device_data.get("device_name")
            values = device_data.get("values", {})

            if device_type not in SUPPORTED_DEVICE_TYPES:
                continue

            for key, value in values.items():
                if not is_entity_included_for_mode(device_type, key, entity_mode):
                    continue

                unique_id = f"{device_id}_{key}"
                if unique_id in added_entities:
                    continue

                reg_entity_id = entity_reg.async_get_entity_id(
                    "sensor", DOMAIN, unique_id
                )
                is_lifecycle_timestamp = device_type == "inverter" and key in (
                    "inverter_startup_time",
                    "inverter_shutdown_time",
                )

                # Wait until a new key reports a non-None value before creating its
                # entity, unless it already exists in the registry or is a lifecycle
                # timestamp whose value can be restored across restarts.
                if (
                    value is None
                    and reg_entity_id is None
                    and not is_lifecycle_timestamp
                ):
                    continue

                desc = resolve_descriptor(device_type, key)
                if not desc:
                    log_key = f"{device_id}:{key}"
                    if log_key not in _UNRESOLVED_LOGGED:
                        _UNRESOLVED_LOGGED.add(log_key)
                        _LOGGER.debug(
                            "No descriptor for key '%s' on %s (%s) — entity will not be created",
                            key,
                            device_id,
                            device_name,
                        )
                    continue

                added_entities.add(unique_id)
                new_entities.append(
                    FusionSolarSensor(
                        coordinator=coordinator,
                        device_id=device_id,
                        device_name=device_name,
                        key=key,
                        description=desc,
                        device_info_data=device_data,
                    )
                )

        if new_entities:
            async_add_entities(new_entities)

    async_add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(async_add_new_entities))


class FusionSolarSensor(
    CoordinatorEntity[FusionSolarCoordinator], SensorEntity, RestoreEntity
):
    """Sensor for FusionSolar."""

    def __init__(
        self,
        coordinator: FusionSolarCoordinator,
        device_id: str,
        device_name: str,
        key: str,
        description: Any,
        device_info_data: dict,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._device_id = device_id
        self._key = key

        self._attr_unique_id = f"{device_id}_{key}"
        self._attr_name = f"{device_name} {description.name}"

        self._attr_device_info = build_device_info(
            device_id, device_name, device_info_data
        )

        can_reset = getattr(description, "can_reset", False)
        self._filter = IncreasingValueFilter(can_reset=can_reset)
        self._counter_values: dict[str, Any] | None = None
        self._counter_sample: float | None = None
        self._counter_result: float | None = None
        self._restored_timestamp: datetime.datetime | None = None

        object_id = f"fsp_{slugify(device_id)}_{slugify(description.name)}"

        self._attr_suggested_object_id = object_id
        self._attr_internal_integration_suggested_object_id = object_id
        self.entity_id = generate_entity_id(
            ENTITY_ID_FORMAT, object_id, hass=coordinator.hass
        )

    @property
    def _last_valid_value(self) -> float | None:
        """Return last valid value tracked by the increasing-value filter."""
        return self._filter.last_valid_value

    @_last_valid_value.setter
    def _last_valid_value(self, value: float | None) -> None:
        """Update the last valid value tracked by the increasing-value filter."""
        self._filter.last_valid_value = value

    @property
    def internal_integration_suggested_object_id(self) -> str | None:
        """Suggest the object ID directly without device name prefixing."""
        return self._attr_suggested_object_id

    @property
    def options(self) -> list[str] | None:
        """Return enum options, ensuring any active value from the API is valid."""
        base_options = super().options
        if (
            self.entity_description.device_class == SensorDeviceClass.ENUM
            and base_options is not None
            and self.coordinator.data
            and self._device_id in self.coordinator.data
        ):
            raw_val = (
                self.coordinator.data[self._device_id].get("values", {}).get(self._key)
            )
            if raw_val is not None:
                str_val = str(raw_val)
                if str_val not in base_options:
                    return [*base_options, str_val]
        return base_options

    async def async_added_to_hass(self) -> None:
        """Restore last valid value on startup."""
        await super().async_added_to_hass()

        if (
            self.entity_description.device_class == SensorDeviceClass.TIMESTAMP
            and self._key in ("inverter_startup_time", "inverter_shutdown_time")
        ):
            last_state = await self.async_get_last_state()
            if last_state and last_state.state not in (None, "unknown", "unavailable"):
                restored_dt = dt_util.parse_datetime(last_state.state)
                if restored_dt is not None:
                    self._restored_timestamp = restored_dt
                    if isinstance(self.coordinator, FusionSolarCoordinator):
                        self.coordinator.seed_inverter_timestamp(
                            self._device_id, self._key, restored_dt
                        )
            return

        # If this isn't a TOTAL_INCREASING sensor, we don't care about restoring state for drops
        if self.entity_description.state_class != "total_increasing":
            return

        last_state = await self.async_get_last_state()
        if last_state and last_state.state not in (None, "unknown", "unavailable"):
            try:
                restored_val = float(last_state.state)
                last_updated = getattr(last_state, "last_updated", None)
                last_date = (
                    dt_util.as_local(last_updated).date()
                    if last_updated is not None
                    else None
                )
                today = dt_util.now().date()
                if (
                    self._filter.can_reset
                    and last_date is not None
                    and last_date < today
                ):
                    # Stale state from a previous day on a daily-resettable sensor
                    self._filter.last_valid_value = None
                    self._filter.last_valid_date = None
                else:
                    self._filter.last_valid_value = restored_val
                    self._filter.last_valid_date = last_date
            except (TypeError, ValueError):
                pass

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit of measurement, resolving currency for income sensors."""
        if self._key == "dailyIncome":
            device_data = (self.coordinator.data or {}).get(self._device_id, {})
            currency_id = device_data.get("currency")
            if currency_id is not None:
                try:
                    return CURRENCY_MAP.get(int(currency_id), str(currency_id))
                except (TypeError, ValueError):
                    return str(currency_id)
        return self.entity_description.native_unit_of_measurement

    @property
    def native_value(self) -> Any:
        """Return the native value of the sensor."""
        if not self.coordinator.data or self._device_id not in self.coordinator.data:
            return None

        values = self.coordinator.data[self._device_id].get("values", {})
        raw_val = values.get(self._key)

        # Timestamp sensors must return datetime or None (never raw strings like "-" or "")
        if self.entity_description.device_class == SensorDeviceClass.TIMESTAMP:
            if isinstance(raw_val, datetime.datetime):
                self._restored_timestamp = raw_val
                return raw_val
            if isinstance(raw_val, str):
                parsed = dt_util.parse_datetime(raw_val)
                if parsed is not None:
                    self._restored_timestamp = parsed
                    return parsed
                return self._restored_timestamp
            return self._restored_timestamp

        if raw_val is None:
            return None

        # Enum string return
        if self.entity_description.device_class in (
            "enum",
            SensorDeviceClass.ENUM,
        ):
            return str(raw_val)

        if isinstance(raw_val, str):
            stripped = raw_val.strip()
            if stripped in ("", "-", "--", "N/A", "n/a", "null", "None"):
                return None

        # TOTAL_INCREASING drop guard
        if self.entity_description.state_class == "total_increasing":
            try:
                float_val = float(raw_val)
                if float_val == 0:
                    float_val = 0.0
                # Each successful poll supplies a fresh values mapping. Reading
                # state more than once must not confirm a drop on its own.
                if values is self._counter_values and float_val == self._counter_sample:
                    return self._counter_result
                filtered_val = self._filter.filter(
                    new_value=float_val,
                    current_date=dt_util.now().date(),
                )
                self._counter_values = values
                self._counter_sample = float_val
                if filtered_val is None:
                    _LOGGER.debug(
                        "Value for %s (%s) blocked by check_increasing_value filter. "
                        "new_value: %s, last_valid_value: %s, can_reset: %s",
                        self.entity_id,
                        self._key,
                        float_val,
                        self._last_valid_value,
                        getattr(self.entity_description, "can_reset", False),
                    )
                    # Hold the last valid value while the drop awaits confirmation.
                    filtered_val = self._last_valid_value

                self._counter_result = 0.0 if filtered_val == 0 else filtered_val
                return self._counter_result
            except (TypeError, ValueError):
                return None

        if isinstance(raw_val, str):
            if (
                self.entity_description.state_class is not None
                or self.entity_description.native_unit_of_measurement is not None
            ):
                try:
                    float_val = float(raw_val)
                    return 0.0 if float_val == 0 else float_val
                except (TypeError, ValueError):
                    return None
            return raw_val

        if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
            return 0.0 if raw_val == 0 else raw_val

        return raw_val
