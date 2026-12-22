"""Tests for FusionSolarCoordinator."""

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.fusionsolarplus.api.fusionsolar_web.exceptions import (
    AuthenticationException,
)
from custom_components.fusionsolarplus.coordinator import FusionSolarCoordinator


@pytest.fixture
def mock_config_entry():
    entry = MagicMock()
    entry.entry_id = "entry_123"
    entry.data = {
        "plant_id": "NE=11111111",
        "username": "user@example.com",
        "password": "pwd",
        "subdomain": "region01eu5",
        "manual_devices": [],
    }
    return entry


@pytest.fixture
def mock_client():
    client = MagicMock()
    client.subdomain = "region01eu5"
    client.close = AsyncMock()
    return client


@pytest.fixture
def mock_auth():
    auth = MagicMock()
    auth.is_session_active = AsyncMock(return_value=True)
    auth.keep_alive = AsyncMock(return_value="token123")
    auth.login = AsyncMock()
    return auth


@pytest.fixture
def coordinator(hass: HomeAssistant, mock_client, mock_auth, mock_config_entry):
    return FusionSolarCoordinator(
        hass=hass,
        client=mock_client,
        auth=mock_auth,
        config_entry=mock_config_entry,
    )


class TestCoordinatorSessionManagement:
    """Test session checks, keep-alive, re-auth, and error handling."""

    @pytest.mark.asyncio
    async def test_coordinator_init(self, coordinator):
        assert coordinator.plant_id == "NE=11111111"
        assert coordinator.update_interval == timedelta(seconds=60)

    @pytest.mark.asyncio
    async def test_session_alive_calls_keep_alive_not_login(
        self, coordinator, mock_auth
    ):
        mock_auth.is_session_active.return_value = True

        with patch.object(
            coordinator, "_execute_fetches", AsyncMock(return_value={"res": 1})
        ):
            res = await coordinator._async_update_data()
            assert res == {"res": 1}
            mock_auth.keep_alive.assert_called_once()
            mock_auth.login.assert_not_called()

    @pytest.mark.asyncio
    async def test_session_expired_triggers_login(self, coordinator, mock_auth):
        mock_auth.is_session_active.return_value = False

        with patch.object(coordinator, "_execute_fetches", AsyncMock(return_value={})):
            await coordinator._async_update_data()
            mock_auth.login.assert_called_once()

    @pytest.mark.asyncio
    async def test_hard_auth_failure_raises_config_entry_auth_failed(
        self, coordinator, mock_auth
    ):
        mock_auth.is_session_active.return_value = False
        mock_auth.login.side_effect = AuthenticationException("Bad credentials")

        with pytest.raises(ConfigEntryAuthFailed):
            await coordinator._async_update_data()

    @pytest.mark.asyncio
    async def test_captcha_auth_failure_raises_update_failed(
        self, coordinator, mock_auth
    ):
        mock_auth.is_session_active.return_value = False
        mock_auth.login.side_effect = AuthenticationException(
            "Captcha verification required"
        )

        with pytest.raises(UpdateFailed) as exc_info:
            await coordinator._async_update_data()
        assert "Temporary authentication failure" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_recovery_on_fetch_auth_failure(self, coordinator, mock_auth):
        mock_auth.is_session_active.return_value = True

        # First fetch raises AuthenticationException, second fetch succeeds
        with patch.object(
            coordinator,
            "_execute_fetches",
            AsyncMock(
                side_effect=[
                    AuthenticationException("Session dropped mid-flight"),
                    {"recovered": True},
                ]
            ),
        ) as mock_fetch:
            res = await coordinator._async_update_data()
            assert res == {"recovered": True}
            mock_auth.login.assert_called_once()
            assert mock_fetch.call_count == 2

    @pytest.mark.asyncio
    async def test_recovery_fetch_captcha_failure_raises_update_failed(
        self, coordinator, mock_auth
    ):
        mock_auth.is_session_active.return_value = True

        with patch.object(
            coordinator,
            "_execute_fetches",
            AsyncMock(side_effect=AuthenticationException("Session dropped")),
        ):
            mock_auth.login.side_effect = AuthenticationException(
                "verification code error"
            )
            with pytest.raises(UpdateFailed):
                await coordinator._async_update_data()


class TestCoordinatorFetchesAndDispatch:
    """Test device fetching, plant addition, manual devices, and dispatcher."""

    @pytest.mark.asyncio
    async def test_fetches_adds_plant_device_and_dispatches(
        self, coordinator, mock_client
    ):
        discovered_devices = [
            {
                "type": "Inverter",
                "device_id": "INV_01",
                "deviceDn": "NE=INV_01",
                "name": "My Inverter",
                "model": "SUN2000",
                "sw_version": "V1",
                "sn": "INV_SN_01",
            }
        ]

        with (
            patch(
                "custom_components.fusionsolarplus.coordinator.get_devices_for_plant",
                AsyncMock(return_value=discovered_devices),
            ),
            patch(
                "custom_components.fusionsolarplus.coordinator.get_inverter_data",
                AsyncMock(
                    return_value={
                        "device_id": "INV_01",
                        "device_type": "inverter",
                        "values": {"active_power": 5.0},
                    }
                ),
            ),
            patch(
                "custom_components.fusionsolarplus.coordinator.get_plant_data",
                AsyncMock(
                    return_value={
                        "device_id": "NE=11111111",
                        "device_type": "plant",
                        "values": {"dailyEnergy": 12.0},
                    }
                ),
            ),
        ):
            data = await coordinator._execute_fetches()

            assert "NE=11111111" in data
            assert data["NE=11111111"]["values"]["dailyEnergy"] == 12.0

            assert "INV_01" in data
            inv_data = data["INV_01"]
            assert inv_data["model"] == "SUN2000"
            assert inv_data["sw_version"] == "V1"
            assert inv_data["sn"] == "INV_SN_01"

    @pytest.mark.asyncio
    async def test_fetches_includes_manual_devices(
        self, hass: HomeAssistant, mock_client, mock_auth
    ):
        entry = MagicMock()
        entry.entry_id = "entry_123"
        entry.data = {
            "plant_id": "NE=PLANT_1",
            "manual_devices": [
                {
                    "device_id": "MANUAL_INV",
                    "deviceDn": "NE=MANUAL_INV",
                    "device_type": "inverter",
                    "name": "Manual Inverter",
                }
            ],
        }
        coord = FusionSolarCoordinator(hass, mock_client, mock_auth, entry)

        with (
            patch(
                "custom_components.fusionsolarplus.coordinator.get_devices_for_plant",
                AsyncMock(return_value=[]),
            ),
            patch(
                "custom_components.fusionsolarplus.coordinator.get_inverter_data",
                AsyncMock(
                    return_value={
                        "device_id": "MANUAL_INV",
                        "device_type": "inverter",
                        "values": {},
                    }
                ),
            ),
            patch(
                "custom_components.fusionsolarplus.coordinator.get_plant_data",
                AsyncMock(
                    return_value={
                        "device_id": "NE=PLANT_1",
                        "device_type": "plant",
                        "values": {},
                    }
                ),
            ),
        ):
            data = await coord._execute_fetches()
            assert "MANUAL_INV" in data
            assert "NE=PLANT_1" in data

    @pytest.mark.asyncio
    async def test_fetches_skips_duplicate_manual_devices_if_discovered(
        self, hass: HomeAssistant, mock_client, mock_auth
    ):
        entry = MagicMock()
        entry.entry_id = "entry_123"
        entry.data = {
            "plant_id": "NE=PLANT_1",
            "manual_devices": [
                {
                    "device_id": "NE=1001",
                    "deviceDn": "NE=1001",
                    "device_type": "inverter",
                    "name": "Manual Inverter",
                }
            ],
        }
        coord = FusionSolarCoordinator(hass, mock_client, mock_auth, entry)

        discovered = [
            {
                "type": "Inverter",
                "device_id": "INV_SN_123",
                "deviceDn": "NE=1001",
                "name": "Discovered Inverter",
                "sn": "INV_SN_123",
            }
        ]

        with (
            patch(
                "custom_components.fusionsolarplus.coordinator.get_devices_for_plant",
                AsyncMock(return_value=discovered),
            ),
            patch(
                "custom_components.fusionsolarplus.coordinator.get_inverter_data",
                AsyncMock(
                    return_value={
                        "device_id": "INV_SN_123",
                        "device_type": "inverter",
                        "values": {},
                    }
                ),
            ),
            patch(
                "custom_components.fusionsolarplus.coordinator.get_plant_data",
                AsyncMock(
                    return_value={
                        "device_id": "NE=PLANT_1",
                        "device_type": "plant",
                        "values": {},
                    }
                ),
            ),
        ):
            data = await coord._execute_fetches()
            # Only the discovered inverter should be present, not the duplicate manual one
            assert "INV_SN_123" in data
            assert "NE=1001" not in data

    @pytest.mark.asyncio
    async def test_periodic_discovery_raises_repair_for_new_device(
        self, hass: HomeAssistant, coordinator
    ):
        initial_devices = [
            {
                "type": "Inverter",
                "device_id": "INV_01",
                "deviceDn": "NE=INV_01",
                "name": "My Inverter",
                "sn": "INV_SN_01",
            }
        ]
        new_meter = {
            "type": "Power Sensor",
            "device_id": "MET_01",
            "deviceDn": "NE=MET_01",
            "name": "DTSU666-H",
            "sn": "MET_SN_01",
        }

        with (
            patch(
                "custom_components.fusionsolarplus.coordinator.get_devices_for_plant",
                AsyncMock(side_effect=[initial_devices, [*initial_devices, new_meter]]),
            ),
            patch(
                "custom_components.fusionsolarplus.coordinator.get_inverter_data",
                AsyncMock(return_value={"device_type": "inverter", "values": {}}),
            ),
            patch(
                "custom_components.fusionsolarplus.coordinator.get_plant_data",
                AsyncMock(return_value={"device_type": "plant", "values": {}}),
            ),
            patch(
                "custom_components.fusionsolarplus.coordinator.ir.async_create_issue"
            ) as mock_create_issue,
        ):
            # First run discovers INV_01
            await coordinator._execute_fetches()
            mock_create_issue.assert_not_called()

            # Simulate discovery interval elapsed -> discovers MET_01
            coordinator._device_discovery_interval = 0.0
            await coordinator._execute_fetches()

            mock_create_issue.assert_called_once()
            kwargs = mock_create_issue.call_args.kwargs
            assert kwargs["translation_key"] == "new_device_discovered"
            assert kwargs["is_fixable"] is True
            assert kwargs["translation_placeholders"]["device_id"] == "MET_01"

    @pytest.mark.asyncio
    async def test_startup_raises_repair_for_unregistered_device_on_existing_entry(
        self, hass: HomeAssistant, coordinator
    ):
        from homeassistant.helpers import device_registry as dr

        mock_reg_dev = MagicMock()
        mock_reg_dev.identifiers = {("fusionsolarplus", "INV_01")}
        mock_reg_dev.serial_number = "INV_SN_01"

        discovered = [
            {
                "type": "Inverter",
                "device_id": "INV_01",
                "deviceDn": "NE=INV_01",
                "name": "My Inverter",
                "sn": "INV_SN_01",
            },
            {
                "type": "Power Sensor",
                "device_id": "NE=400110864",
                "deviceDn": "NE=400110864",
                "name": "Meter-1",
                "sn": None,
            },
        ]

        with (
            patch.object(
                dr,
                "async_entries_for_config_entry",
                return_value=[mock_reg_dev],
            ),
            patch(
                "custom_components.fusionsolarplus.coordinator.get_devices_for_plant",
                AsyncMock(return_value=discovered),
            ),
            patch(
                "custom_components.fusionsolarplus.coordinator.get_inverter_data",
                AsyncMock(return_value={"device_type": "inverter", "values": {}}),
            ),
            patch(
                "custom_components.fusionsolarplus.coordinator.get_plant_data",
                AsyncMock(return_value={"device_type": "plant", "values": {}}),
            ),
            patch(
                "custom_components.fusionsolarplus.coordinator.ir.async_create_issue"
            ) as mock_create_issue,
        ):
            data = await coordinator._execute_fetches()

            assert "INV_01" in data
            assert "NE=400110864" not in data
            mock_create_issue.assert_called_once()
            kwargs = mock_create_issue.call_args.kwargs
            assert kwargs["translation_key"] == "new_device_discovered"
            assert kwargs["translation_placeholders"]["device_id"] == "NE=400110864"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "device_type_str,patch_target",
        [
            (
                "Battery",
                "custom_components.fusionsolarplus.coordinator.get_battery_data",
            ),
            (
                "energy_store",
                "custom_components.fusionsolarplus.coordinator.get_battery_data",
            ),
            ("EMMA", "custom_components.fusionsolarplus.coordinator.get_emma_data"),
            (
                "smartassistant",
                "custom_components.fusionsolarplus.coordinator.get_emma_data",
            ),
            (
                "backup_box",
                "custom_components.fusionsolarplus.coordinator.get_backup_box_data",
            ),
            (
                "car_charger",
                "custom_components.fusionsolarplus.coordinator.get_car_charger_data",
            ),
            (
                "power_sensor",
                "custom_components.fusionsolarplus.coordinator.get_power_sensor_data",
            ),
            (
                "meter",
                "custom_components.fusionsolarplus.coordinator.get_power_sensor_data",
            ),
        ],
    )
    async def test_device_type_dispatcher(
        self, coordinator, device_type_str, patch_target
    ):
        coordinator._devices = [
            {
                "device_id": "DEV_1",
                "deviceDn": "NE=DEV_1",
                "type": device_type_str,
                "name": "Dev 1",
            }
        ]

        with patch(
            patch_target, AsyncMock(return_value={"values": {}})
        ) as mock_endpoint:
            data = await coordinator._execute_fetches()
            mock_endpoint.assert_called_once()
            assert "DEV_1" in data

    def test_inverter_lifecycle_tracks_startup_and_shutdown(self, coordinator):
        import datetime

        t_start = datetime.datetime(2026, 11, 30, 7, 30, tzinfo=datetime.UTC)
        t_shutdown = datetime.datetime(2026, 11, 30, 17, 0, tzinfo=datetime.UTC)
        t_next_start = datetime.datetime(2026, 12, 1, 7, 45, tzinfo=datetime.UTC)

        # 1. Running during day: API provides startup_time, shutdown_time is None ("-")
        vals_day = {
            "inverter_status": "Grid connected",
            "inverter_startup_time": t_start,
            "inverter_shutdown_time": None,
        }
        coordinator._update_inverter_lifecycle("INV_1", vals_day)
        assert vals_day["inverter_startup_time"] == t_start
        assert vals_day["inverter_shutdown_time"] is None

        # 2. Transitions to Shutdown while API returns None for both timestamps
        vals_shutdown = {
            "inverter_status": "Shutdown",
            "inverter_startup_time": None,
            "inverter_shutdown_time": None,
        }
        with patch(
            "custom_components.fusionsolarplus.coordinator.dt_util.now",
            return_value=t_shutdown,
        ):
            coordinator._update_inverter_lifecycle("INV_1", vals_shutdown)
        assert vals_shutdown["inverter_startup_time"] == t_start
        assert vals_shutdown["inverter_shutdown_time"] == t_shutdown

        # 3. Subsequent polls while still in Shutdown preserve both timestamps
        vals_night = {
            "inverter_status": "Shutdown",
            "inverter_startup_time": None,
            "inverter_shutdown_time": None,
        }
        coordinator._update_inverter_lifecycle("INV_1", vals_night)
        assert vals_night["inverter_startup_time"] == t_start
        assert vals_night["inverter_shutdown_time"] == t_shutdown

        # 4. Wakes up next morning without API startup_time -> records transition time
        vals_morning = {
            "inverter_status": "Standby : sunlight detection",
            "inverter_startup_time": None,
            "inverter_shutdown_time": None,
        }
        with patch(
            "custom_components.fusionsolarplus.coordinator.dt_util.now",
            return_value=t_next_start,
        ):
            coordinator._update_inverter_lifecycle("INV_1", vals_morning)
        assert vals_morning["inverter_startup_time"] == t_next_start
        assert vals_morning["inverter_shutdown_time"] == t_shutdown

    def test_seed_inverter_timestamp_only_fills_when_empty(self, coordinator):
        import datetime

        t_restored = datetime.datetime(2026, 11, 30, 16, 55, tzinfo=datetime.UTC)
        t_live = datetime.datetime(2026, 11, 30, 17, 5, tzinfo=datetime.UTC)

        coordinator.seed_inverter_timestamp(
            "INV_1", "inverter_shutdown_time", t_restored
        )
        vals = {"inverter_status": "Shutdown", "inverter_shutdown_time": None}
        coordinator._update_inverter_lifecycle("INV_1", vals)
        assert vals["inverter_shutdown_time"] == t_restored

        # A newer API timestamp overwrites the seeded value
        vals2 = {"inverter_status": "Shutdown", "inverter_shutdown_time": t_live}
        coordinator._update_inverter_lifecycle("INV_1", vals2)
        assert vals2["inverter_shutdown_time"] == t_live


@pytest.mark.parametrize(
    "field, before, after",
    [
        ("startup", "Shutdown", "Running"),
        ("shutdown", "Running", "Shutdown"),
    ],
)
def test_lagging_timestamp_does_not_undo_a_transition(
    coordinator, field, before, after
):
    """Allow a delayed device time to refine an estimated transition once."""
    import datetime

    key = f"inverter_{field}_time"
    now = datetime.datetime(2026, 12, 1, 8, tzinfo=datetime.UTC)
    old = now - timedelta(days=1)

    def update(status, timestamp):
        values = {"inverter_status": status, key: timestamp}
        coordinator._update_inverter_lifecycle("INV_1", values)
        return values[key]

    with patch(
        "custom_components.fusionsolarplus.coordinator.dt_util.now", return_value=now
    ):
        assert update(before, old) == old
        assert update(after, old) == now
        assert update(after, old) == now
        assert update(None, None) == now
        actual = now - timedelta(seconds=35)
        assert update(after, actual) == actual
        assert update(after, old) == actual
        assert update(after, None) == actual


@pytest.mark.parametrize(
    "field, before, after",
    [
        ("startup", "Shutdown", "Running"),
        ("shutdown", "Running", "Shutdown"),
    ],
)
def test_inverter_accepts_new_time_at_transition(coordinator, field, before, after):
    import datetime

    key = f"inverter_{field}_time"
    device_time = datetime.datetime(2026, 12, 1, 8, tzinfo=datetime.UTC)
    coordinator.seed_inverter_timestamp("INV_1", key, device_time - timedelta(days=1))
    coordinator._update_inverter_lifecycle("INV_1", {"inverter_status": before})
    values = {"inverter_status": after, key: device_time}
    coordinator._update_inverter_lifecycle("INV_1", values)
    assert values[key] == device_time
