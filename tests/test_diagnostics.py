"""Tests for FusionSolar Plus V2 diagnostics."""

import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.fusionsolarplus.const import DOMAIN
from custom_components.fusionsolarplus.coordinator import FusionSolarCoordinator
from custom_components.fusionsolarplus.diagnostics import (
    async_get_config_entry_diagnostics,
    async_get_device_diagnostics,
)


def _make_entry_and_coordinator(hass: HomeAssistant):
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id="entry_123",
        title="My Plant",
        version=1,
        minor_version=1,
        data={
            "login_type": "credentials",
            "username": "secret_user",
            "password": "secret_password",
            "subdomain": "uni001eu5",
            "plant_id": "NE=100",
            "plant_name": "Home Plant",
        },
        options={},
    )
    entry.add_to_hass(hass)

    client = MagicMock()
    client.subdomain = "uni001eu5"
    client.get = AsyncMock(
        return_value={
            "success": True,
            "data": [{"signals": [{"id": 10018, "value": "1.2"}]}],
        }
    )
    auth = MagicMock()
    coordinator = FusionSolarCoordinator(hass, client, auth, entry)
    coordinator.last_update_success = True
    coordinator._devices = [
        {
            "device_id": "NE=200",
            "deviceDn": "NE=200",
            "type": "Inverter",
            "name": "SUN2000",
            "model": "SUN2000-10KTL",
            "sw_version": "V100",
            "sn": "SN123",
        }
    ]
    coordinator.data = {
        "NE=200": {
            "device_type": "inverter",
            "device_name": "SUN2000",
            "model": "SUN2000-10KTL",
            "sw_version": "V100",
            "sn": "SN123",
            "values": {
                "active_power": 1.2,
                "inverter_startup_time": datetime.datetime(
                    2026, 12, 1, 8, 0, tzinfo=datetime.UTC
                ),
                "999999": "unmapped_val",
            },
        }
    }
    entry.runtime_data = coordinator
    return entry, coordinator


class TestDiagnostics:
    """Test config entry and device diagnostics."""

    @pytest.mark.asyncio
    async def test_config_entry_diagnostics_redacts_secrets(self, hass: HomeAssistant):
        entry, _ = _make_entry_and_coordinator(hass)
        diag = await async_get_config_entry_diagnostics(hass, entry)

        assert diag["config_entry"]["data"]["username"] == "**REDACTED**"
        assert diag["config_entry"]["data"]["password"] == "**REDACTED**"
        assert diag["config_entry"]["data"]["subdomain"] == "uni001eu5"
        assert diag["coordinator"]["plant_id"] == "NE=100"
        assert "NE=200" in diag["coordinator"]["data"]

    @pytest.mark.asyncio
    async def test_device_diagnostics_includes_full_device_info(
        self, hass: HomeAssistant
    ):
        entry, _ = _make_entry_and_coordinator(hass)
        dev_reg = dr.async_get(hass)
        ent_reg = er.async_get(hass)

        device = dev_reg.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, "NE=200")},
            name="SUN2000",
            manufacturer="Huawei",
            model="SUN2000-10KTL",
            serial_number="SN123",
        )
        ent_reg.async_get_or_create(
            "sensor",
            DOMAIN,
            "NE=200_active_power",
            config_entry=entry,
            device_id=device.id,
        )

        diag = await async_get_device_diagnostics(hass, entry, device)

        assert diag["device_registry"]["serial_number"] == "SN123"
        assert diag["discovery_metadata"]["deviceDn"] == "NE=200"
        assert diag["coordinator_data"]["values"]["active_power"] == 1.2
        assert diag["unresolved_keys"] == {"999999": "unmapped_val"}
        assert len(diag["entities"]) == 1
        assert diag["raw_api_realtime_data"]["success"] is True
