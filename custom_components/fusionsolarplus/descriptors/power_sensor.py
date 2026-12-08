"""Descriptors for Power Sensor entities."""

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory

from ..const import ENTITY_MODE_COMPLEX, ENTITY_MODE_SIMPLE


@dataclass(frozen=True, kw_only=True)
class PowerSensorEntityDescription(SensorEntityDescription):
    """Describes FusionSolar Power Sensor entity."""

    platform: str = "sensor"
    entity_mode: str = ENTITY_MODE_COMPLEX


FIXED_DESCRIPTORS = (
    # Standard Power Sensor Signals
    PowerSensorEntityDescription(
        key="meter_status",
        name="Meter Status",
        device_class=SensorDeviceClass.ENUM,
        options=["Offline", "Normal", "Faulty"],
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PowerSensorEntityDescription(
        key="positive_active_energy",
        name="Positive Active Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PowerSensorEntityDescription(
        key="negative_active_energy",
        name="Negative Active Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PowerSensorEntityDescription(
        key="reactive_power",
        name="Reactive Power",
        native_unit_of_measurement="var",
        device_class=SensorDeviceClass.REACTIVE_POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="active_power",
        name="Active Power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PowerSensorEntityDescription(
        key="power_factor",
        name="Power Factor",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="phase_a_active_power",
        name="Phase A Active Power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="phase_b_active_power",
        name="Phase B Active Power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="phase_c_active_power",
        name="Phase C Active Power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="phase_a_voltage",
        name="Phase A Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="phase_b_voltage",
        name="Phase B Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="phase_c_voltage",
        name="Phase C Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="phase_a_current",
        name="Phase A Current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="phase_b_current",
        name="Phase B Current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="phase_c_current",
        name="Phase C Current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="grid_frequency",
        name="Grid Frequency",
        native_unit_of_measurement="Hz",
        device_class=SensorDeviceClass.FREQUENCY,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # DTSU666-FE Specific Signals
    PowerSensorEntityDescription(
        key="communication_status",
        name="Communication Status",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PowerSensorEntityDescription(
        key="ab_line_voltage",
        name="AB Line Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="bc_line_voltage",
        name="BC Line Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="ca_line_voltage",
        name="CA Line Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="dtsu_active_power",
        name="Active Power (DTSU)",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PowerSensorEntityDescription(
        key="dtsu_reactive_power",
        name="Reactive Power (DTSU)",
        native_unit_of_measurement="kVar",
        device_class=SensorDeviceClass.REACTIVE_POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="dtsu_phase_a_active_power",
        name="Phase A Active Power (DTSU)",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="dtsu_phase_b_active_power",
        name="Phase B Active Power (DTSU)",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="dtsu_phase_c_active_power",
        name="Phase C Active Power (DTSU)",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PowerSensorEntityDescription(
        key="iacmeter",
        name="iAcMeter Status",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PowerSensorEntityDescription(
        key="iacmeter_ip",
        name="iAcMeter IP Address",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PowerSensorEntityDescription(
        key="comm_status",
        name="DTSU Communication Status",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PowerSensorEntityDescription(
        key="iacmeter_mode",
        name="iAcMeter Mode",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PowerSensorEntityDescription(
        key="meter_data_source",
        name="Meter Data Source",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # Diagnostic Signals
    PowerSensorEntityDescription(
        key="rs485_2_port_mode",
        name="RS485-2 Port Mode",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PowerSensorEntityDescription(
        key="wifi_signal_strength",
        name="WiFi Signal Strength",
        native_unit_of_measurement="dBm",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PowerSensorEntityDescription(
        key="signal_strength",
        name="Signal Strength",
        native_unit_of_measurement="dBm",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)

_FIXED_MAP = {desc.key: desc for desc in FIXED_DESCRIPTORS}


def resolve_description(key: str) -> PowerSensorEntityDescription | None:
    """Resolve a key to its descriptor."""
    return _FIXED_MAP.get(key)
