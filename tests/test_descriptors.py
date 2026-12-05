"""Tests for entity descriptors in FusionSolar Plus V2."""

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass

from custom_components.fusionsolarplus.descriptors.backup_box import (
    resolve_description as resolve_backup_box_desc,
)
from custom_components.fusionsolarplus.descriptors.battery import (
    resolve_description as resolve_battery_desc,
)
from custom_components.fusionsolarplus.descriptors.car_charger import (
    resolve_description as resolve_car_charger_desc,
)
from custom_components.fusionsolarplus.descriptors.emma import (
    resolve_description as resolve_emma_desc,
)
from custom_components.fusionsolarplus.descriptors.inverter import (
    resolve_description as resolve_inverter_desc,
)
from custom_components.fusionsolarplus.descriptors.plant import (
    resolve_description as resolve_plant_desc,
)
from custom_components.fusionsolarplus.descriptors.power_sensor import (
    resolve_description as resolve_power_sensor_desc,
)


class TestInverterDescriptors:
    """Test inverter entity descriptors."""

    def test_fixed_descriptors_known_keys(self):
        desc = resolve_inverter_desc("active_power")
        assert desc is not None
        assert desc.name == "Active power"
        assert desc.native_unit_of_measurement == "kW"
        assert desc.device_class == SensorDeviceClass.POWER
        assert desc.state_class == SensorStateClass.MEASUREMENT
        assert desc.can_reset is False

        desc_daily = resolve_inverter_desc("daily_energy")
        assert desc_daily is not None
        assert desc_daily.native_unit_of_measurement == "kWh"
        assert desc_daily.device_class == SensorDeviceClass.ENERGY
        assert desc_daily.state_class == SensorStateClass.TOTAL_INCREASING
        assert desc_daily.can_reset is True

        desc_cum = resolve_inverter_desc("cumulative_energy")
        assert desc_cum is not None
        assert desc_cum.native_unit_of_measurement == "kWh"
        assert desc_cum.device_class == SensorDeviceClass.ENERGY
        assert desc_cum.state_class == SensorStateClass.TOTAL_INCREASING
        assert desc_cum.can_reset is False

    def test_pv_string_pattern_matching(self):
        desc_v = resolve_inverter_desc("pv1_voltage")
        assert desc_v is not None
        assert desc_v.name == "[PV 1] Input Voltage"
        assert desc_v.native_unit_of_measurement == "V"
        assert desc_v.device_class == SensorDeviceClass.VOLTAGE

        desc_c = resolve_inverter_desc("pv2_current")
        assert desc_c is not None
        assert desc_c.name == "[PV 2] Input Current"
        assert desc_c.native_unit_of_measurement == "A"
        assert desc_c.device_class == SensorDeviceClass.CURRENT

        desc_p = resolve_inverter_desc("pv12_power")
        assert desc_p is not None
        assert desc_p.name == "[PV 12] Input Power"
        assert desc_p.native_unit_of_measurement == "W"
        assert desc_p.device_class == SensorDeviceClass.POWER

    def test_optimizer_pattern_matching(self):
        desc_opt = resolve_inverter_desc("opt_1_1_1_power")
        assert desc_opt is not None
        assert desc_opt.name == "[Optimizer 1-1-1] Output Power"
        assert desc_opt.native_unit_of_measurement == "W"

        desc_opt_status = resolve_inverter_desc("opt_2_status")
        assert desc_opt_status is not None
        assert desc_opt_status.name == "[Optimizer 2] Running Status"

    def test_unknown_key_returns_none(self):
        assert resolve_inverter_desc("totally_invalid_inverter_key") is None
        assert resolve_inverter_desc("pv_voltage_invalid") is None


class TestPlantDescriptors:
    """Test plant entity descriptors."""

    def test_resettable_energy_descriptors(self):
        daily = resolve_plant_desc("dailyEnergy")
        assert daily is not None
        assert daily.can_reset is True
        assert daily.state_class == SensorStateClass.TOTAL_INCREASING

        month = resolve_plant_desc("monthEnergy")
        assert month is not None
        assert month.can_reset is True

        year = resolve_plant_desc("yearEnergy")
        assert year is not None
        assert year.can_reset is True

    def test_cumulative_energy_descriptor(self):
        cum = resolve_plant_desc("cumulativeEnergy")
        assert cum is not None
        assert cum.can_reset is False
        assert cum.state_class == SensorStateClass.TOTAL_INCREASING

    def test_income_and_flow_descriptors(self):
        income = resolve_plant_desc("dailyIncome")
        assert income is not None
        assert income.device_class == SensorDeviceClass.MONETARY

        solar_power = resolve_plant_desc("flow_solar_power")
        assert solar_power is not None
        assert solar_power.device_class == SensorDeviceClass.POWER
        assert solar_power.native_unit_of_measurement == "kW"

    def test_flow_power_descriptors(self):
        grid_power = resolve_plant_desc("flow_grid_power")
        assert grid_power is not None
        assert grid_power.device_class == SensorDeviceClass.POWER
        assert grid_power.state_class == SensorStateClass.MEASUREMENT

    def test_unknown_plant_key_returns_none(self):
        assert resolve_plant_desc("non_existent_plant_key") is None


class TestBatteryDescriptors:
    """Test battery entity descriptors."""

    def test_battery_fixed_descriptors(self):
        # Battery uses numeric string IDs for fixed signals
        soc = resolve_battery_desc("37004")
        assert soc is not None
        assert soc.name == "SOC"
        assert soc.device_class == SensorDeviceClass.BATTERY
        assert soc.native_unit_of_measurement == "%"

        power = resolve_battery_desc("37001")
        assert power is not None
        assert power.name == "Charge/Discharge Power"
        assert power.device_class == SensorDeviceClass.POWER

        charge_day = resolve_battery_desc("37015")
        assert charge_day is not None
        assert charge_day.name == "Daily Charge Energy"

        discharge_total = resolve_battery_desc("37008")
        assert discharge_total is not None
        assert discharge_total.name == "Total Discharge Energy"

    def test_battery_pack_pattern_descriptors(self):
        pack_soc = resolve_battery_desc("module_1_bp_1_soc")
        assert pack_soc is not None
        assert pack_soc.native_unit_of_measurement == "%"
        assert pack_soc.name == "[Module 1 - BP 1] SOC"

    def test_unknown_battery_key_returns_none(self):
        assert resolve_battery_desc("unknown_battery_stat") is None


class TestPowerSensorDescriptors:
    """Test power sensor (meter) entity descriptors."""

    def test_power_sensor_descriptors(self):
        p = resolve_power_sensor_desc("active_power")
        assert p is not None
        assert p.device_class == SensorDeviceClass.POWER

        freq = resolve_power_sensor_desc("grid_frequency")
        assert freq is not None
        assert freq.device_class == SensorDeviceClass.FREQUENCY

        pos_e = resolve_power_sensor_desc("positive_active_energy")
        assert pos_e is not None
        assert pos_e.device_class == SensorDeviceClass.ENERGY
        assert pos_e.state_class == SensorStateClass.TOTAL_INCREASING

    def test_unknown_meter_key_returns_none(self):
        assert resolve_power_sensor_desc("unknown_meter_metric") is None


class TestEmmaBackupBoxCarChargerDescriptors:
    """Test EMMA, Backup Box, and Car Charger entity descriptors."""

    def test_emma_descriptors(self):
        desc = resolve_emma_desc("active_power")
        assert desc is not None
        assert desc.device_class == SensorDeviceClass.POWER
        assert desc.native_unit_of_measurement == "kW"

        energy = resolve_emma_desc("forward_active_energy")
        assert energy is not None
        assert energy.device_class == SensorDeviceClass.ENERGY

        assert resolve_emma_desc("invalid_emma_key") is None

    def test_backup_box_descriptors(self):
        status = resolve_backup_box_desc("status")
        assert status is not None
        temp = resolve_backup_box_desc("internal_ambient_temperature")
        assert temp is not None
        assert temp.device_class == SensorDeviceClass.TEMPERATURE
        assert resolve_backup_box_desc("invalid_backup_key") is None

    def test_car_charger_descriptors(self):
        pwr = resolve_car_charger_desc("output_power")
        assert pwr is not None
        assert pwr.device_class == SensorDeviceClass.POWER

        energy = resolve_car_charger_desc("energy_charged")
        assert energy is not None
        assert energy.device_class == SensorDeviceClass.ENERGY
        assert resolve_car_charger_desc("invalid_charger_key") is None
