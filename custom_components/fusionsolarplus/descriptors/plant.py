"""Descriptors for Plant entities."""

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)

from ..const import ENTITY_MODE_COMPLEX, ENTITY_MODE_SIMPLE


@dataclass(frozen=True, kw_only=True)
class PlantEntityDescription(SensorEntityDescription):
    """Describes FusionSolar Plant sensor entity."""

    platform: str = "sensor"
    can_reset: bool = False
    entity_mode: str = ENTITY_MODE_COMPLEX


FIXED_DESCRIPTORS = (
    PlantEntityDescription(
        key="realTimePower",
        name="Real-time Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="monthEnergy",
        name="Current Month Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="cumulativeEnergy",
        name="Lifetime Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="dailyIncome",
        name="Today Income",
        native_unit_of_measurement=None,
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="dailyEnergy",
        name="Today Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="yearEnergy",
        name="Year Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="totalSelfUseEnergy",
        name="Today Self Used Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="dailyUseEnergy",
        name="Today Consumption",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="pvSelfConsumptionEnergy",
        name="Today PV Self Consumption",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="totalFeedInEnergy",
        name="Today PV Feed-In Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="totalGridImportEnergy",
        name="Today Imported Grid Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="totalConsumptionEnergy",
        name="Today Total Consumption",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="gridImportRatio",
        name="Today Grid Import Ratio",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PlantEntityDescription(
        key="pvSelfConsumptionRatio",
        name="Today Self Consumption Ratio",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PlantEntityDescription(
        key="pvSelfConsumptionRatioByProduction",
        name="Today Self Consumption Ratio (by PV production)",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PlantEntityDescription(
        key="flow_solar_power",
        name="Energy Flow Solar Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="flow_battery_power",
        name="Energy Flow Battery Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="flow_load_power",
        name="Energy Flow Load Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    PlantEntityDescription(
        key="flow_grid_power",
        name="Energy Flow Grid Power",
        native_unit_of_measurement="kW",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_mode=ENTITY_MODE_SIMPLE,
    ),
    # Additional daily energy-balance metrics (timeDim=2)
    PlantEntityDescription(
        key="daily_production_energy",
        name="Today Production Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
    ),
    PlantEntityDescription(
        key="daily_feed_in_ratio",
        name="Today Feed-In Ratio",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PlantEntityDescription(
        key="daily_generator_energy",
        name="Today Generator Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
    ),
    PlantEntityDescription(
        key="daily_business_generator_energy",
        name="Today Business Generator Energy",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        can_reset=True,
    ),
    PlantEntityDescription(
        key="daily_generator_ratio",
        name="Today Generator Energy Ratio",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    PlantEntityDescription(
        key="daily_business_generator_ratio",
        name="Today Business Generator Energy Ratio",
        native_unit_of_measurement="%",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
    ),
)


def _build_energy_balance_descriptors() -> tuple[PlantEntityDescription, ...]:
    """Generate descriptors for timeDim 3 (Previous Month), 4 (Month), 5 (Year), and 6 (Lifetime)."""
    periods = (
        ("prev_month", "Previous Month", SensorStateClass.TOTAL, False),
        ("month", "Current Month", SensorStateClass.TOTAL_INCREASING, True),
        ("year", "Year", SensorStateClass.TOTAL_INCREASING, True),
        ("lifetime", "Lifetime", SensorStateClass.TOTAL_INCREASING, False),
    )
    energy_metrics = (
        ("production_energy", "Production Energy"),
        ("self_use_energy", "Self Used Energy"),
        ("feed_in_energy", "Feed-In Energy"),
        ("grid_import_energy", "Imported Grid Energy"),
        ("consumption_energy", "Consumption Energy"),
        ("pv_self_consumption_energy", "PV Self Consumption"),
        ("generator_energy", "Generator Energy"),
        ("business_generator_energy", "Business Generator Energy"),
    )
    ratio_metrics = (
        ("feed_in_ratio", "Feed-In Ratio"),
        ("grid_import_ratio", "Grid Import Ratio"),
        ("self_consumption_ratio", "Self Consumption Ratio"),
        (
            "self_consumption_ratio_by_production",
            "Self Consumption Ratio (by PV production)",
        ),
        ("generator_ratio", "Generator Energy Ratio"),
        ("business_generator_ratio", "Business Generator Energy Ratio"),
    )

    descriptors: list[PlantEntityDescription] = []
    for prefix, label, energy_state_class, can_reset in periods:
        for key_suffix, name_suffix in energy_metrics:
            descriptors.append(
                PlantEntityDescription(
                    key=f"{prefix}_{key_suffix}",
                    name=f"{label} {name_suffix}",
                    native_unit_of_measurement="kWh",
                    device_class=SensorDeviceClass.ENERGY,
                    state_class=energy_state_class,
                    can_reset=can_reset,
                )
            )
        for key_suffix, name_suffix in ratio_metrics:
            descriptors.append(
                PlantEntityDescription(
                    key=f"{prefix}_{key_suffix}",
                    name=f"{label} {name_suffix}",
                    native_unit_of_measurement="%",
                    device_class=SensorDeviceClass.POWER_FACTOR,
                    state_class=SensorStateClass.MEASUREMENT,
                )
            )
    return tuple(descriptors)


FIXED_DESCRIPTORS = FIXED_DESCRIPTORS + _build_energy_balance_descriptors()

_FIXED_MAP = {desc.key: desc for desc in FIXED_DESCRIPTORS}


def resolve_description(key: str) -> PlantEntityDescription | None:
    """Resolve a key to its descriptor."""
    return _FIXED_MAP.get(key)
