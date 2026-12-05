"""Descriptors for Inverter entities."""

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
class InverterEntityDescription(SensorEntityDescription):
    """Describes FusionSolar Inverter sensor entity."""

    platform: str = "sensor"
    can_reset: bool = False
    entity_mode: str = ENTITY_MODE_COMPLEX


@dataclass(frozen=True, kw_only=True)
class InverterPatternDescription(InverterEntityDescription):
    """Describes FusionSolar Inverter sensor entity using regex pattern."""

    key: str = ""
    pattern: str
    name_template: str


FIXED_DESCRIPTORS = (
    InverterEntityDescription(
        key="active_power",
        name="Active power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    InverterEntityDescription(
        key="cumulative_energy",
        name="Cumulative energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    InverterEntityDescription(
        key="daily_energy",
        name="Daily energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    InverterEntityDescription(
        key="grid_frequency",
        name="Grid frequency",
        native_unit_of_measurement="Hz",
        device_class=SensorDeviceClass.FREQUENCY,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterEntityDescription(
        key="grid_phase_a_current",
        name="Grid phase A current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterEntityDescription(
        key="grid_phase_b_current",
        name="Grid phase B current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterEntityDescription(
        key="grid_phase_c_current",
        name="Grid phase C current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterEntityDescription(
        key="grid_voltage",
        name="Grid voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterEntityDescription(
        key="insulation_resistance",
        name="Insulation resistance",
        native_unit_of_measurement="MΩ",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    InverterEntityDescription(
        key="internal_temperature",
        name="Internal temperature",
        native_unit_of_measurement="°C",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    InverterEntityDescription(
        key="inverter_efficiency",
        name="Inverter efficiency",
        native_unit_of_measurement="%",
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    InverterEntityDescription(
        key="inverter_rated_power",
        name="Inverter rated power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    InverterEntityDescription(
        key="inverter_startup_time",
        name="Inverter startup time",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    InverterEntityDescription(
        key="inverter_shutdown_time",
        name="Inverter shutdown time",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    InverterEntityDescription(
        key="inverter_status",
        name="Inverter status",
        device_class=SensorDeviceClass.ENUM,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    InverterEntityDescription(
        key="output_mode",
        name="Output mode",
        device_class=SensorDeviceClass.ENUM,
    ),
    InverterEntityDescription(
        key="output_reactive_power",
        name="Output reactive power",
        native_unit_of_measurement="kvar",
        device_class=SensorDeviceClass.REACTIVE_POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterEntityDescription(
        key="phase_a_voltage",
        name="Phase A voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterEntityDescription(
        key="phase_b_voltage",
        name="Phase B voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterEntityDescription(
        key="phase_c_voltage",
        name="Phase C voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterEntityDescription(
        key="power_factor",
        name="Power factor",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
    ),
)


PATTERN_DESCRIPTORS = (
    InverterPatternDescription(
        pattern=r"^pv(\d+)_power$",
        name_template="[PV {n}] Input Power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterPatternDescription(
        pattern=r"^pv(\d+)_voltage$",
        name_template="[PV {n}] Input Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterPatternDescription(
        pattern=r"^pv(\d+)_current$",
        name_template="[PV {n}] Input Current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterPatternDescription(
        pattern=r"^opt_(.+)_power$",
        name_template="[Optimizer {n}] Output Power",
        native_unit_of_measurement="W",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterPatternDescription(
        pattern=r"^opt_(.+)_total_energy$",
        name_template="[Optimizer {n}] Total Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    InverterPatternDescription(
        pattern=r"^opt_(.+)_input_voltage$",
        name_template="[Optimizer {n}] Input Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterPatternDescription(
        pattern=r"^opt_(.+)_status$",
        name_template="[Optimizer {n}] Running Status",
    ),
    InverterPatternDescription(
        pattern=r"^opt_(.+)_temperature$",
        name_template="[Optimizer {n}] Temperature",
        native_unit_of_measurement="°C",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterPatternDescription(
        pattern=r"^opt_(.+)_input_current$",
        name_template="[Optimizer {n}] Input Current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterPatternDescription(
        pattern=r"^opt_(.+)_output_voltage$",
        name_template="[Optimizer {n}] Output Voltage",
        native_unit_of_measurement="V",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    InverterPatternDescription(
        pattern=r"^opt_(.+)_output_current$",
        name_template="[Optimizer {n}] Output Current",
        native_unit_of_measurement="A",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
)


_FIXED_MAP = {desc.key: desc for desc in FIXED_DESCRIPTORS}
_COMPILED_PATTERNS = [(re.compile(desc.pattern), desc) for desc in PATTERN_DESCRIPTORS]


def resolve_description(key: str) -> InverterEntityDescription | None:
    """Resolve a key to its descriptor, formatting patterns if needed."""
    if key in _FIXED_MAP:
        return _FIXED_MAP[key]

    for pattern, desc in _COMPILED_PATTERNS:
        match = pattern.match(key)
        if match:
            n = match.group(1)
            # Make the optimizer name look nice if it's like 1_1_1
            display_n = n.replace("_", "-")

            # Create a concrete description from the pattern
            return InverterEntityDescription(
                key=key,
                name=desc.name_template.format(n=display_n),
                platform=desc.platform,
                native_unit_of_measurement=desc.native_unit_of_measurement,
                device_class=desc.device_class,
                state_class=desc.state_class,
                can_reset=desc.can_reset,
                icon=desc.icon,
            )

    return None
