"""Descriptors for EMMA entities."""

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)

from ..const import ENTITY_MODE_COMPLEX, ENTITY_MODE_SIMPLE


@dataclass(frozen=True, kw_only=True)
class EmmaEntityDescription(SensorEntityDescription):
    """Describes FusionSolar EMMA sensor entity."""

    platform: str = "sensor"
    can_reset: bool = False
    entity_mode: str = ENTITY_MODE_COMPLEX


FIXED_DESCRIPTORS = (
    EmmaEntityDescription(
        key="forward_active_energy",
        name="Forward Active Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    EmmaEntityDescription(
        key="reverse_active_energy",
        name="Reverse Active Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    EmmaEntityDescription(
        key="reactive_power",
        name="Reactive Power",
        native_unit_of_measurement="kvar",
        device_class=SensorDeviceClass.REACTIVE_POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="active_power",
        name="Active Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    EmmaEntityDescription(
        key="power_factor",
        name="Power Factor",
        native_unit_of_measurement=None,
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="active_power_pa",
        name="Active Power Pa",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="active_power_pb",
        name="Active Power Pb",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="active_power_pc",
        name="Active Power Pc",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="phase_a_voltage",
        name="Phase A Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="phase_b_voltage",
        name="Phase B Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="phase_c_voltage",
        name="Phase C Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="phase_a_current",
        name="Phase A Current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="phase_b_current",
        name="Phase B Current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="phase_c_current",
        name="Phase C Current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="peak_shaving",
        name="Peak Shaving",
        native_unit_of_measurement=None,
        device_class=SensorDeviceClass.ENUM,
        state_class=None,
        options=[
            "Disable",
            "No control",
            "Active power limit",
            "Apparent power limit",
        ],
    ),
    EmmaEntityDescription(
        key="backup_power_soc_for_peak_shaving",
        name="Backup Power SOC for Peak Shaving",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="peak_power",
        name="Peak Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="allowed_ac_charge_power",
        name="Allowed AC Charge Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="working_mode",
        name="Working Mode",
        native_unit_of_measurement=None,
        device_class=SensorDeviceClass.ENUM,
        state_class=None,
        options=[
            "Maximum self-consumption",
            "Fully fed to grid",
            "TOU",
            "Third-party dispatch",
        ],
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    EmmaEntityDescription(
        key="charge_from_ac",
        name="Charge from AC",
        native_unit_of_measurement=None,
        device_class=SensorDeviceClass.ENUM,
        state_class=None,
        options=["Disable", "Enable"],
    ),
    EmmaEntityDescription(
        key="grid_charge_cutoff_soc",
        name="Grid Charge Cutoff SOC",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="active_power_control_mode",
        name="Active Power Control Mode",
        native_unit_of_measurement=None,
        device_class=SensorDeviceClass.ENUM,
        state_class=None,
        options=[
            "Unlimited",
            "Zero Export Limitation",
            "Limited Power Grid(kW)",
            "Limited Power Grid(%)",
        ],
    ),
    EmmaEntityDescription(
        key="max_grid_feed_in_power",
        name="Max Grid Feed-in Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="maximum_mains_power",
        name="Maximum Mains Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    EmmaEntityDescription(
        key="pv_power_priority",
        name="PV Power Priority",
        native_unit_of_measurement=None,
        device_class=SensorDeviceClass.ENUM,
        state_class=None,
        options=["Battery first", "Appliances first"],
    ),
)

_FIXED_MAP = {desc.key: desc for desc in FIXED_DESCRIPTORS}


def resolve_description(key: str) -> EmmaEntityDescription | None:
    """Resolve a key to its descriptor."""
    return _FIXED_MAP.get(key)
