"""Tests for FusionSolar Plus V3 sensor platform."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components.fusionsolarplus.descriptors.emma import (
    resolve_description as resolve_emma_desc,
)
from custom_components.fusionsolarplus.descriptors.inverter import (
    resolve_description as resolve_inverter_desc,
)
from custom_components.fusionsolarplus.descriptors.plant import (
    resolve_description as resolve_plant_desc,
)
from custom_components.fusionsolarplus.sensor import (
    FusionSolarSensor,
    async_setup_entry,
)


@pytest.fixture
def mock_coordinator(hass: HomeAssistant):
    coord = MagicMock()
    coord.hass = hass
    coord.data = {
        "INV_1": {
            "device_type": "inverter",
            "device_name": "SUN2000 Inverter",
            "model": "SUN2000-5KTL",
            "sw_version": "V100",
            "sn": "SN12345",
            "values": {
                "active_power": 4.5,
                "daily_energy": 12.3,
                "cumulative_energy": 10500.0,
                "inverter_status": "Normal",
                "non_existent_key": 999.0,
                "null_value_key": None,
            },
        },
        "PLANT_1": {
            "device_type": "plant",
            "device_name": "Home Plant",
            "currency": 4,
            "values": {
                "dailyIncome": 2.50,
                "dailyEnergy": 12.3,
            },
        },
    }
    coord.async_add_listener = MagicMock()
    return coord


class TestSensorCreationAndSetup:
    """Test setup of sensor platform and filtering."""

    @pytest.mark.asyncio
    async def test_async_setup_entry_adds_entities(
        self, hass: HomeAssistant, mock_coordinator
    ):
        entry = MagicMock()
        entry.runtime_data = mock_coordinator
        entry.async_on_unload = MagicMock()

        added_entities = []

        def async_add_entities(entities):
            added_entities.extend(entities)

        await async_setup_entry(hass, entry, async_add_entities)

        # Entities should be created for known keys with non-null values
        keys = [e._key for e in added_entities]
        assert "active_power" in keys
        assert "daily_energy" in keys
        assert "cumulative_energy" in keys
        assert "inverter_status" in keys
        assert "dailyIncome" in keys

        # Keys with no descriptor or null values are omitted
        assert "non_existent_key" not in keys
        assert "null_value_key" not in keys


class TestSensorNativeValueAndFiltering:
    """Test sensor value reading, enum parsing, and total_increasing drop guard."""

    def test_float_measurement_value(self, hass: HomeAssistant, mock_coordinator):
        desc = resolve_inverter_desc("active_power")
        sensor = FusionSolarSensor(
            coordinator=mock_coordinator,
            device_id="INV_1",
            device_name="SUN2000",
            key="active_power",
            description=desc,
            device_info_data=mock_coordinator.data["INV_1"],
        )
        assert sensor.native_value == 4.5
        assert sensor.native_unit_of_measurement == "kW"

    def test_enum_string_value(self, hass: HomeAssistant, mock_coordinator):
        desc = resolve_inverter_desc("inverter_status")
        sensor = FusionSolarSensor(
            coordinator=mock_coordinator,
            device_id="INV_1",
            device_name="SUN2000",
            key="inverter_status",
            description=desc,
            device_info_data=mock_coordinator.data["INV_1"],
        )
        assert sensor.native_value == "Normal"

    def test_total_increasing_cumulative_drop_guard(
        self, hass: HomeAssistant, mock_coordinator
    ):
        desc = resolve_inverter_desc("cumulative_energy")
        sensor = FusionSolarSensor(
            coordinator=mock_coordinator,
            device_id="INV_1",
            device_name="SUN2000",
            key="cumulative_energy",
            description=desc,
            device_info_data=mock_coordinator.data["INV_1"],
        )

        # Initial valid reading
        assert sensor.native_value == 10500.0
        assert sensor._last_valid_value == 10500.0

        # Normal increase
        mock_coordinator.data["INV_1"]["values"]["cumulative_energy"] = 10505.0
        assert sensor.native_value == 10505.0
        assert sensor._last_valid_value == 10505.0

        # Fake drop (e.g. glitch to 0.0 or 15.0) -> BLOCKED, last valid value is held
        mock_coordinator.data["INV_1"]["values"]["cumulative_energy"] = 0.0
        assert sensor.native_value == 10505.0
        assert sensor._last_valid_value == 10505.0  # Preserved!

        mock_coordinator.data["INV_1"]["values"]["cumulative_energy"] = 15.0
        assert sensor.native_value == 10505.0
        assert sensor._last_valid_value == 10505.0  # Preserved!

        # Recovery to real value
        mock_coordinator.data["INV_1"]["values"]["cumulative_energy"] = 10512.0
        assert sensor.native_value == 10512.0
        assert sensor._last_valid_value == 10512.0

    def test_total_increasing_resettable_daily_energy(
        self, hass: HomeAssistant, mock_coordinator
    ):
        desc = resolve_inverter_desc("daily_energy")
        sensor = FusionSolarSensor(
            coordinator=mock_coordinator,
            device_id="INV_1",
            device_name="SUN2000",
            key="daily_energy",
            description=desc,
            device_info_data=mock_coordinator.data["INV_1"],
        )

        # Initial value 12.3
        assert sensor.native_value == 12.3
        assert sensor._last_valid_value == 12.3

        # Drop to 5.0 (60% drop, above 1.0 threshold) -> BLOCKED, last valid value is held
        mock_coordinator.data["INV_1"]["values"]["daily_energy"] = 5.0
        assert sensor.native_value == 12.3
        assert sensor._last_valid_value == 12.3

        # Midnight reset to 0.0 (near-zero <= 1.0) -> ALLOWED
        mock_coordinator.data["INV_1"]["values"]["daily_energy"] = 0.0
        assert sensor.native_value == 0.0
        assert sensor._last_valid_value == 0.0

    def test_income_sensor_currency_mapping(
        self, hass: HomeAssistant, mock_coordinator
    ):
        desc = resolve_plant_desc("dailyIncome")
        sensor = FusionSolarSensor(
            coordinator=mock_coordinator,
            device_id="PLANT_1",
            device_name="Plant",
            key="dailyIncome",
            description=desc,
            device_info_data=mock_coordinator.data["PLANT_1"],
        )

        # Currency 4 in CURRENCY_MAP is EUR
        assert sensor.native_unit_of_measurement == "EUR"

        # Change currency to 2 (USD)
        mock_coordinator.data["PLANT_1"]["currency"] = 2
        assert sensor.native_unit_of_measurement == "USD"

        # Change currency to unknown ID 999 -> fallback to string "999"
        mock_coordinator.data["PLANT_1"]["currency"] = 999
        assert sensor.native_unit_of_measurement == "999"

    @pytest.mark.asyncio
    async def test_restore_state_on_startup(
        self, hass: HomeAssistant, mock_coordinator
    ):
        desc = resolve_inverter_desc("cumulative_energy")
        sensor = FusionSolarSensor(
            coordinator=mock_coordinator,
            device_id="INV_1",
            device_name="SUN2000",
            key="cumulative_energy",
            description=desc,
            device_info_data=mock_coordinator.data["INV_1"],
        )

        mock_last_state = MagicMock()
        mock_last_state.state = "10450.0"

        with patch.object(
            sensor, "async_get_last_state", AsyncMock(return_value=mock_last_state)
        ):
            await sensor.async_added_to_hass()
            assert sensor._last_valid_value == 10450.0


class TestSensorEntityIdAndMigration:
    """Test entity ID generation format (sensor.fsp_...) and entity registry migration."""

    def test_entity_id_format(self, hass: HomeAssistant, mock_coordinator):
        desc = resolve_inverter_desc("active_power")
        sensor = FusionSolarSensor(
            coordinator=mock_coordinator,
            device_id="INV_1",
            device_name="SUN2000",
            key="active_power",
            description=desc,
            device_info_data=mock_coordinator.data["INV_1"],
        )
        assert sensor.entity_id == "sensor.fsp_inv_1_active_power"
        assert sensor._attr_suggested_object_id == "fsp_inv_1_active_power"
        assert (
            sensor.internal_integration_suggested_object_id == "fsp_inv_1_active_power"
        )

    def test_entity_id_format_special_characters(
        self, hass: HomeAssistant, mock_coordinator
    ):
        pv_desc = resolve_inverter_desc("pv1_current")
        sensor_pv = FusionSolarSensor(
            coordinator=mock_coordinator,
            device_id="NE=1001",
            device_name="Inverter",
            key="pv1_current",
            description=pv_desc,
            device_info_data={"sn": "NE=1001"},
        )
        assert sensor_pv.entity_id == "sensor.fsp_ne_1001_pv_1_input_current"

        opt_desc = resolve_inverter_desc("opt_1_1_1_power")
        sensor_opt = FusionSolarSensor(
            coordinator=mock_coordinator,
            device_id="INV-001",
            device_name="Inverter",
            key="opt_1_1_1_power",
            description=opt_desc,
            device_info_data={"sn": "INV-001"},
        )
        assert sensor_opt.entity_id == "sensor.fsp_inv_001_optimizer_1_1_1_output_power"

    @pytest.mark.asyncio
    async def test_legacy_entity_id_migration(
        self, hass: HomeAssistant, mock_coordinator
    ):
        from homeassistant.helpers import entity_registry as er

        entity_reg = er.async_get(hass)
        # Register a legacy entity ID in registry
        legacy_entry = entity_reg.async_get_or_create(
            "sensor",
            "fusionsolarplus",
            "INV_1_active_power",
            suggested_object_id="inverter_1_active_power",
        )
        assert legacy_entry.entity_id == "sensor.inverter_1_active_power"

        entry = MagicMock()
        entry.runtime_data = mock_coordinator
        entry.async_on_unload = MagicMock()

        added_entities = []

        def async_add_entities(entities):
            added_entities.extend(entities)

        await async_setup_entry(hass, entry, async_add_entities)

        # Existing custom/legacy entity IDs must be preserved on setup/restart
        updated_entry = entity_reg.async_get_entity_id(
            "sensor", "fusionsolarplus", "INV_1_active_power"
        )
        assert updated_entry == "sensor.inverter_1_active_power"

    def test_emma_peak_shaving_disable_option(
        self, hass: HomeAssistant, mock_coordinator
    ):
        desc = resolve_emma_desc("peak_shaving")
        assert desc is not None
        assert "Disable" in desc.options
        mock_coordinator.data["EMMA_1"] = {
            "device_type": "emma",
            "device_name": "EMMA",
            "values": {"peak_shaving": "Disable"},
        }
        sensor = FusionSolarSensor(
            coordinator=mock_coordinator,
            device_id="EMMA_1",
            device_name="EMMA",
            key="peak_shaving",
            description=desc,
            device_info_data=mock_coordinator.data["EMMA_1"],
        )
        assert sensor.native_value == "Disable"
        assert "Disable" in sensor.options

    def test_inverter_shutdown_time_non_timestamp_returns_none(
        self, hass: HomeAssistant, mock_coordinator
    ):
        desc = resolve_inverter_desc("inverter_shutdown_time")
        assert desc is not None
        for bad_val in (None, "-", "", "--"):
            mock_coordinator.data["INV_1"]["values"]["inverter_shutdown_time"] = bad_val
            sensor = FusionSolarSensor(
                coordinator=mock_coordinator,
                device_id="INV_1",
                device_name="SUN2000",
                key="inverter_shutdown_time",
                description=desc,
                device_info_data=mock_coordinator.data["INV_1"],
            )
            assert sensor.native_value is None

    @pytest.mark.asyncio
    async def test_inverter_lifecycle_entities_created_when_none(
        self, hass: HomeAssistant, mock_coordinator
    ):
        mock_coordinator.data["INV_1"]["values"]["inverter_startup_time"] = None
        mock_coordinator.data["INV_1"]["values"]["inverter_shutdown_time"] = None

        entry = MagicMock()
        entry.runtime_data = mock_coordinator
        entry.async_on_unload = MagicMock()

        added_entities = []
        await async_setup_entry(hass, entry, added_entities.extend)

        keys = [e._key for e in added_entities]
        assert "inverter_startup_time" in keys
        assert "inverter_shutdown_time" in keys

    @pytest.mark.asyncio
    async def test_inverter_shutdown_time_restores_last_state(
        self, hass: HomeAssistant, mock_coordinator
    ):
        import datetime

        desc = resolve_inverter_desc("inverter_shutdown_time")
        mock_coordinator.data["INV_1"]["values"]["inverter_shutdown_time"] = None
        sensor = FusionSolarSensor(
            coordinator=mock_coordinator,
            device_id="INV_1",
            device_name="SUN2000",
            key="inverter_shutdown_time",
            description=desc,
            device_info_data=mock_coordinator.data["INV_1"],
        )

        last_state = MagicMock()
        last_state.state = "2026-11-30T16:57:59+00:00"
        with patch.object(
            sensor, "async_get_last_state", AsyncMock(return_value=last_state)
        ):
            await sensor.async_added_to_hass()

        assert sensor.native_value == datetime.datetime(
            2026, 11, 30, 16, 57, 59, tzinfo=datetime.UTC
        )

    @pytest.mark.asyncio
    async def test_simple_mode_filters_complex_entities(
        self, hass: HomeAssistant, mock_coordinator
    ):
        mock_coordinator.data["INV_1"]["values"]["output_reactive_power"] = 0.5
        mock_coordinator.data["INV_1"]["values"]["opt_1_1_power"] = 300.0

        entry = MagicMock()
        entry.runtime_data = mock_coordinator
        entry.data = {"entity_mode": "simple"}
        entry.options = {}
        entry.async_on_unload = MagicMock()

        added_entities = []
        await async_setup_entry(hass, entry, added_entities.extend)

        keys = [e._key for e in added_entities]
        assert "active_power" in keys
        assert "daily_energy" in keys
        assert "output_reactive_power" not in keys
        assert "opt_1_1_power" not in keys


@pytest.mark.parametrize("key", ["daily_energy", "cumulative_energy"])
def test_confirmation_counts_polls_not_property_reads(mock_coordinator, key):
    """Repeated state serialization must not confirm a single dropped sample."""
    sensor = FusionSolarSensor(
        mock_coordinator,
        "INV_1",
        "SUN2000",
        key,
        resolve_inverter_desc(key),
        mock_coordinator.data["INV_1"],
    )
    original = sensor.native_value
    for expected in (original, original, 3.0):
        device = mock_coordinator.data["INV_1"]
        mock_coordinator.data = {"INV_1": {**device, "values": {key: 3.0}}}
        for _ in range(5):
            assert sensor.native_value == expected
            assert sensor._last_valid_value == expected


def test_counter_recovery_discards_a_pending_drop(mock_coordinator):
    key = "cumulative_energy"
    sensor = FusionSolarSensor(
        mock_coordinator,
        "INV_1",
        "SUN2000",
        key,
        resolve_inverter_desc(key),
        mock_coordinator.data["INV_1"],
    )
    assert sensor.native_value == 10500.0
    for value, expected in [
        (0, 10500),
        (10501, 10501),
        (0, 10501),
        (0, 10501),
        (0, 0),
    ]:
        mock_coordinator.data = {"INV_1": {"values": {key: value}}}
        assert sensor.native_value == expected
        assert sensor.native_value == expected


@pytest.mark.parametrize(
    ("readings", "expected"),
    [
        pytest.param([6.10, 6.09, 6.09, 6.09], [6.10, 6.10, 6.10, 6.09], id="tiny-dip"),
        pytest.param([40.0, 32.0, 32.0, 32.0], [40.0, 40.0, 40.0, 32.0], id="20%-drop"),
        pytest.param([22.39, 21.24, 0.0], [22.39, 22.39, 0.0], id="midnight-reset"),
    ],
)
def test_resettable_counter_holds_last_value_during_drop(
    mock_coordinator, readings, expected
):
    """A drop awaiting confirmation keeps the last valid value, never unknown."""
    key = "daily_energy"
    sensor = FusionSolarSensor(
        mock_coordinator,
        "INV_1",
        "SUN2000",
        key,
        resolve_inverter_desc(key),
        mock_coordinator.data["INV_1"],
    )
    results = []
    for value in readings:
        mock_coordinator.data = {"INV_1": {"values": {key: value}}}
        results.append(sensor.native_value)
    assert results == expected
