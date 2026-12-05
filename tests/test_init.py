"""Tests for FusionSolar Plus V2 component setup and unload."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components.fusionsolarplus import (
    async_setup_entry,
    async_unload_entry,
)


@pytest.fixture
def mock_entry():
    entry = MagicMock()
    entry.entry_id = "test_entry_id"
    entry.data = {
        "login_type": "credentials",
        "username": "user@test.com",
        "password": "secret_password",
        "subdomain": "region01eu5",
        "plant_id": "NE=11111111",
    }
    entry.runtime_data = None
    return entry


@pytest.mark.asyncio
async def test_setup_entry_unsupported_login_type(hass: HomeAssistant, mock_entry):
    mock_entry.data["login_type"] = "unsupported_type"
    result = await async_setup_entry(hass, mock_entry)
    assert result is False


@pytest.mark.asyncio
async def test_setup_entry_kiosk_success(hass: HomeAssistant, mock_entry):
    mock_entry.data = {
        "login_type": "kiosk",
        "kiosk_url": "https://region01eu5.fusionsolar.huawei.com/pvmswebsite/nologin/assets/build/index.html#/kiosk?kk=TESTKEY123",
        "kiosk_id": "TESTKEY123",
        "plant_id": "kiosk_TESTKEY123",
        "plant_name": "Kiosk Plant",
    }
    with (
        patch(
            "custom_components.fusionsolarplus.FusionSolarKioskCoordinator.async_config_entry_first_refresh",
            AsyncMock(),
        ),
        patch.object(
            hass.config_entries,
            "async_forward_entry_setups",
            AsyncMock(return_value=True),
        ) as mock_forward,
    ):
        result = await async_setup_entry(hass, mock_entry)

        assert result is True
        assert mock_entry.runtime_data is not None
        mock_forward.assert_called_once()


@pytest.mark.asyncio
async def test_setup_entry_success(hass: HomeAssistant, mock_entry):
    with (
        patch(
            "custom_components.fusionsolarplus.FusionSolarCoordinator.async_config_entry_first_refresh",
            AsyncMock(),
        ),
        patch.object(
            hass.config_entries,
            "async_forward_entry_setups",
            AsyncMock(return_value=True),
        ) as mock_forward,
    ):
        result = await async_setup_entry(hass, mock_entry)

        assert result is True
        assert mock_entry.runtime_data is not None
        mock_forward.assert_called_once()


@pytest.mark.asyncio
async def test_unload_entry_success(hass: HomeAssistant, mock_entry):
    mock_client = MagicMock()
    mock_client.close = AsyncMock()

    mock_coordinator = MagicMock()
    mock_coordinator.client = mock_client
    mock_entry.runtime_data = mock_coordinator

    with patch.object(
        hass.config_entries,
        "async_unload_platforms",
        AsyncMock(return_value=True),
    ) as mock_unload:
        result = await async_unload_entry(hass, mock_entry)

        assert result is True
        mock_unload.assert_called_once()
        mock_client.close.assert_called_once()
