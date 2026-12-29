"""Descriptors for BackupBox entities."""

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory

from ..const import ENTITY_MODE_COMPLEX, ENTITY_MODE_SIMPLE


@dataclass(frozen=True, kw_only=True)
class BackupBoxEntityDescription(SensorEntityDescription):
    """Describes FusionSolar BackupBox sensor entity."""

    platform: str = "sensor"
    can_reset: bool = False
    entity_mode: str = ENTITY_MODE_COMPLEX


FIXED_DESCRIPTORS = (
    BackupBoxEntityDescription(
        key="status",
        name="Status",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BackupBoxEntityDescription(
        key="grid_a_phase_voltage",
        name="Grid A Phase Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BackupBoxEntityDescription(
        key="grid_b_phase_voltage",
        name="Grid B Phase Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BackupBoxEntityDescription(
        key="grid_c_phase_voltage",
        name="Grid C Phase Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BackupBoxEntityDescription(
        key="phase_a_voltage_of_backup_load",
        name="Phase A Voltage of Backup Load",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BackupBoxEntityDescription(
        key="phase_b_voltage_of_backup_load",
        name="Phase B Voltage of Backup Load",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BackupBoxEntityDescription(
        key="phase_c_voltage_of_backup_load",
        name="Phase C Voltage of Backup Load",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BackupBoxEntityDescription(
        key="internal_ambient_temperature",
        name="Internal Ambient Temperature",
        native_unit_of_measurement="°C",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
)

_FIXED_MAP = {desc.key: desc for desc in FIXED_DESCRIPTORS}


def resolve_description(key: str) -> BackupBoxEntityDescription | None:
    """Resolve a key to its descriptor."""
    return _FIXED_MAP.get(key)
