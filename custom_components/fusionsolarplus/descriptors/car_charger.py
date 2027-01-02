"""Descriptors for Car Charger entities."""

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory

from ..const import ENTITY_MODE_COMPLEX, ENTITY_MODE_SIMPLE


@dataclass(frozen=True, kw_only=True)
class CarChargerEntityDescription(SensorEntityDescription):
    """Describes FusionSolar Car Charger sensor entity."""

    platform: str = "sensor"
    can_reset: bool = False
    entity_mode: str = ENTITY_MODE_COMPLEX


FIXED_DESCRIPTORS = (
    CarChargerEntityDescription(
        key="charged_today",
        name="Energy Charged Today",
        icon="mdi:ev-station",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    CarChargerEntityDescription(
        key="charged_this_month",
        name="Energy Charged This Month",
        icon="mdi:calendar-month",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    CarChargerEntityDescription(
        key="last_charge_energy",
        name="Last Charge Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    CarChargerEntityDescription(
        key="last_charge_start",
        name="Last Charge Start",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    CarChargerEntityDescription(
        key="last_charge_end",
        name="Last Charge End",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    CarChargerEntityDescription(
        key="last_charge_mode",
        name="Last Charge Mode",
        icon="mdi:information-outline",
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    CarChargerEntityDescription(
        key="charge_status",
        name="Charge Status",
        icon="mdi:ev-station",
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    CarChargerEntityDescription(
        key="next_trip_time",
        name="Next Ride",
        icon="mdi:car-clock",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    CarChargerEntityDescription(
        key="next_trip_energy",
        name="Next Ride Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    CarChargerEntityDescription(
        key="dynamic_power_limit",
        name="Dynamic Charging Power Limit",
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
    ),
    CarChargerEntityDescription(
        key="fixed_power_limit",
        name="Fixed Maximum Charging Power",
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
    ),
    CarChargerEntityDescription(
        key="configured_working_mode",
        name="Configured Working Mode",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    CarChargerEntityDescription(
        key="maximum_charge_current",
        name="Maximum Charge Current",
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
    ),
    CarChargerEntityDescription(
        key="automatic_phase_switching",
        name="Automatic Phase Switching",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    CarChargerEntityDescription(
        key="connector_locking_mode",
        name="Connector Locking Mode",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    CarChargerEntityDescription(
        key="pv_grid_power_limit",
        name="Maximum Grid Power in PV Mode",
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
    ),
    CarChargerEntityDescription(
        key="pv_start_threshold",
        name="PV Surplus Start Threshold",
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
    ),
    CarChargerEntityDescription(
        key="dynamic_charge_power_enabled",
        name="Dynamic Charging Power Enabled",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # Connector (charging pile) signals
    CarChargerEntityDescription(
        key="connector_number",
        name="Connector Number",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    CarChargerEntityDescription(
        key="connector_type",
        name="Connector Type",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    CarChargerEntityDescription(
        key="rated_output_power",
        name="Rated Output Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    CarChargerEntityDescription(
        key="status",
        name="Status",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    CarChargerEntityDescription(
        key="relay_status",
        name="Relay Status",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    CarChargerEntityDescription(
        key="connector_temp",
        name="Connector Temperature",
        native_unit_of_measurement="°C",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    CarChargerEntityDescription(
        key="phase_a_current",
        name="Phase A Current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    CarChargerEntityDescription(
        key="phase_b_current",
        name="Phase B Current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    CarChargerEntityDescription(
        key="phase_c_current",
        name="Phase C Current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    CarChargerEntityDescription(
        key="output_power",
        name="Output Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    CarChargerEntityDescription(
        key="pwm_duty",
        name="PWM Duty",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    CarChargerEntityDescription(
        key="connector_lock",
        name="Connector Lock",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
    ),
    CarChargerEntityDescription(
        key="working_mode",
        name="Working Mode",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
    ),
    CarChargerEntityDescription(
        key="departure_time",
        name="Departure Time",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
    ),
    CarChargerEntityDescription(
        key="planned_charge_energy",
        name="Planned Charge Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
    ),
    CarChargerEntityDescription(
        key="connection_status",
        name="Connection Status",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    CarChargerEntityDescription(
        key="charging_duration",
        name="Charging Duration",
        native_unit_of_measurement="s",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    CarChargerEntityDescription(
        key="energy_charged",
        name="Energy Charged",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    # Charger device signals
    CarChargerEntityDescription(
        key="hw_version",
        name="Hardware Version",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    CarChargerEntityDescription(
        key="rated_power",
        name="Rated Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=None,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    CarChargerEntityDescription(
        key="phase_a_voltage",
        name="Phase A Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=None,
    ),
    CarChargerEntityDescription(
        key="phase_b_voltage",
        name="Phase B Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=None,
    ),
    CarChargerEntityDescription(
        key="phase_c_voltage",
        name="Phase C Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=None,
    ),
    CarChargerEntityDescription(
        key="total_energy",
        name="Total Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    CarChargerEntityDescription(
        key="charger_temp",
        name="Charger Temperature",
        native_unit_of_measurement="°C",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    CarChargerEntityDescription(
        key="port_count",
        name="Port Count",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    CarChargerEntityDescription(
        key="bluetooth_name",
        name="Bluetooth Name",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    CarChargerEntityDescription(
        key="device_status",
        name="Device Status",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
)

_FIXED_MAP = {desc.key: desc for desc in FIXED_DESCRIPTORS}


def resolve_description(key: str) -> CarChargerEntityDescription | None:
    """Resolve a key to its descriptor."""
    return _FIXED_MAP.get(key)
