"""Descriptors for Battery entities."""

import re
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory

from ..const import ENTITY_MODE_COMPLEX, ENTITY_MODE_SIMPLE


@dataclass(frozen=True, kw_only=True)
class BatteryEntityDescription(SensorEntityDescription):
    """Describes FusionSolar Battery sensor entity."""

    platform: str = "sensor"
    can_reset: bool = False
    entity_mode: str = ENTITY_MODE_COMPLEX


@dataclass(frozen=True, kw_only=True)
class BatteryPatternDescription(BatteryEntityDescription):
    """Describes FusionSolar Battery sensor entity using regex pattern."""

    key: str = ""
    pattern: str
    name_template: str


FIXED_DESCRIPTORS = (
    BatteryEntityDescription(
        key="37000",
        name="Running Status",
        device_class=SensorDeviceClass.ENUM,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BatteryEntityDescription(
        key="37001",
        name="Charge/Discharge Power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BatteryEntityDescription(
        key="37003",
        name="Bus Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryEntityDescription(
        key="37004",
        name="SOC",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BatteryEntityDescription(
        key="37007",
        name="Total Charge Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BatteryEntityDescription(
        key="37008",
        name="Total Discharge Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BatteryEntityDescription(
        key="37015",
        name="Daily Charge Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BatteryEntityDescription(
        key="37016",
        name="Daily Discharge Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BatteryEntityDescription(
        key="37022",
        name="Battery Temperature",
        native_unit_of_measurement="°C",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    # Legacy / alternate battery status signal IDs (100xx / 230320678)
    BatteryEntityDescription(
        key="10001",
        name="Daily Charge Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BatteryEntityDescription(
        key="10002",
        name="Daily Discharge Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BatteryEntityDescription(
        key="10003",
        name="Operating Status",
        device_class=SensorDeviceClass.ENUM,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BatteryEntityDescription(
        key="10004",
        name="Charge/Discharge Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BatteryEntityDescription(
        key="10005",
        name="Bus Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryEntityDescription(
        key="10006",
        name="SOC",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BatteryEntityDescription(
        key="10008",
        name="Charge/Discharge Mode",
        device_class=SensorDeviceClass.ENUM,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BatteryEntityDescription(
        key="10013",
        name="Rated Capacity",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    BatteryEntityDescription(
        key="10015",
        name="Backup Time",
        native_unit_of_measurement="min",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryEntityDescription(
        key="230320678",
        name="Battery Health Check",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    BatteryEntityDescription(
        key="47086",
        name="Rated Capacity",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
)

PATTERN_DESCRIPTORS = (
    # Battery Pack level patterns
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_bp_(\d+)_voltage$",
        name_template="[Module {n} - BP {bp}] Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_bp_(\d+)_soc$",
        name_template="[Module {n} - BP {bp}] SOC",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_bp_(\d+)_charge_discharge_power$",
        name_template="[Module {n} - BP {bp}] Charge/Discharge Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_bp_(\d+)_maximum_temperature$",
        name_template="[Module {n} - BP {bp}] Maximum Temperature",
        native_unit_of_measurement="°C",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_bp_(\d+)_minimum_temperature$",
        name_template="[Module {n} - BP {bp}] Minimum Temperature",
        native_unit_of_measurement="°C",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_bp_(\d+)_total_discharge_energy$",
        name_template="[Module {n} - BP {bp}] Total Discharge Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_bp_(\d+)_operating_status$",
        name_template="[Module {n} - BP {bp}] Operating Status",
        device_class=SensorDeviceClass.ENUM,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_bp_(\d+)_battery_health_check$",
        name_template="[Module {n} - BP {bp}] Battery Health Check",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_bp_(\d+)_heating_status$",
        name_template="[Module {n} - BP {bp}] Heating Status",
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_bp_(\d+)_current$",
        name_template="[Module {n} - BP {bp}] Current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_bp_(\d+)_(.*)$",
        name_template="[Module {n} - BP {bp}] {prop}",
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_pack_soc_spread$",
        name_template="[Module {n}] Battery Pack SOC Spread",
        native_unit_of_measurement="pp",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_pack_voltage_spread$",
        name_template="[Module {n}] Battery Pack Voltage Spread",
        native_unit_of_measurement="V",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.VOLTAGE,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_pack_temperature_spread$",
        name_template="[Module {n}] Battery Pack Temperature Spread",
        native_unit_of_measurement="°C",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        device_class=getattr(SensorDeviceClass, "TEMPERATURE_DELTA", None),
    ),
    # Module level patterns
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_soc$",
        name_template="[Module {n}] SOC",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_charge_and_discharge_power$",
        name_template="[Module {n}] Charge/Discharge Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_internal_temperature$",
        name_template="[Module {n}] Internal Temperature",
        native_unit_of_measurement="°C",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_daily_charge_energy$",
        name_template="[Module {n}] Daily Charge Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_daily_discharge_energy$",
        name_template="[Module {n}] Daily Discharge Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_total_discharge_energy$",
        name_template="[Module {n}] Total Discharge Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_total_charge_energy$",
        name_template="[Module {n}] Total Charge Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_bus_voltage$",
        name_template="[Module {n}] Bus Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_bus_current$",
        name_template="[Module {n}] Bus Current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_working_status$",
        name_template="[Module {n}] Working Status",
        device_class=SensorDeviceClass.ENUM,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_fe_connection$",
        name_template="[Module {n}] FE Connection",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    BatteryPatternDescription(
        pattern=r"^module_(\d+)_(.*)$",
        name_template="[Module {n}] {prop}",
    ),
)

_FIXED_MAP = {desc.key: desc for desc in FIXED_DESCRIPTORS}
_COMPILED_PATTERNS = [(re.compile(desc.pattern), desc) for desc in PATTERN_DESCRIPTORS]


def resolve_description(key: str) -> BatteryEntityDescription | None:
    """Resolve a key to its descriptor."""
    if key in _FIXED_MAP:
        return _FIXED_MAP[key]

    for pattern, desc in _COMPILED_PATTERNS:
        match = pattern.match(key)
        if match:
            n = match.group(1)
            format_kwargs = {"n": n}

            # Dynamically build formatting arguments based on template placeholders
            if "{bp}" in desc.name_template:
                format_kwargs["bp"] = match.group(2)
                if "{prop}" in desc.name_template:
                    format_kwargs["prop"] = match.group(3).replace("_", " ").title()
            elif "{prop}" in desc.name_template:
                format_kwargs["prop"] = match.group(2).replace("_", " ").title()

            name = desc.name_template.format(**format_kwargs)

            return BatteryEntityDescription(
                key=key,
                name=name,
                platform=desc.platform,
                native_unit_of_measurement=desc.native_unit_of_measurement,
                device_class=desc.device_class,
                state_class=desc.state_class,
                entity_category=desc.entity_category,
                can_reset=desc.can_reset,
                icon=desc.icon,
            )

    return None
