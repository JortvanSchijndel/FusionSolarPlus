"""Tests for FusionSolar Plus V3 config flow."""

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries, data_entry_flow
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.fusionsolarplus import config_flow  # noqa: F401
from custom_components.fusionsolarplus.api.fusionsolar_web.exceptions import (
    AuthenticationException,
    FusionSolarException,
)
from custom_components.fusionsolarplus.const import DOMAIN


@pytest.fixture
def mock_station_list():
    return [
        {"dn": "NE=11111111", "name": "Main Plant"},
        {"dn": "NE=22222222", "name": "Second Plant"},
    ]


@pytest.fixture
def mock_device_list():
    return [
        {
            "type": "Inverter",
            "device_id": "INV_1",
            "name": "SUN2000 Inverter",
        }
    ]


class TestConfigFlowSteps:
    """Test config flow menu and branches."""

    @pytest.mark.asyncio
    async def test_step_user_menu(self, hass: HomeAssistant):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] == data_entry_flow.FlowResultType.MENU
        assert result["step_id"] == "user"
        assert "credentials" in result["menu_options"]
        assert "kiosk" in result["menu_options"]

    @pytest.mark.asyncio
    async def test_step_kiosk_form_display(self, hass: HomeAssistant):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "kiosk"}
        )
        assert result["type"] == data_entry_flow.FlowResultType.FORM
        assert result["step_id"] == "kiosk"

    @pytest.mark.asyncio
    async def test_step_kiosk_success(self, hass: HomeAssistant):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "kiosk"}
        )
        with patch(
            "custom_components.fusionsolarplus.config_flow.FusionSolarKiosk.async_get_data",
            AsyncMock(
                return_value={
                    "realTimePower": 1.5,
                    "dailyEnergy": 4.2,
                }
            ),
        ):
            result2 = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                user_input={
                    "kiosk_url": "https://region01eu5.fusionsolar.huawei.com/pvmswebsite/nologin/assets/build/index.html#/kiosk?kk=TESTKEY123"
                },
            )
            assert result2["type"] == data_entry_flow.FlowResultType.CREATE_ENTRY
            assert result2["data"]["login_type"] == "kiosk"
            assert result2["data"]["kiosk_id"] == "TESTKEY123"

    @pytest.mark.asyncio
    async def test_step_kiosk_duplicate(self, hass: HomeAssistant):
        url = (
            "https://region01eu5.fusionsolar.huawei.com/pvmswebsite/nologin/"
            "assets/build/index.html#/kiosk?kk=TESTKEY123"
        )
        MockConfigEntry(
            domain=DOMAIN,
            unique_id="kiosk_TESTKEY123",
            data={"login_type": "kiosk", "kiosk_url": url, "kiosk_id": "TESTKEY123"},
        ).add_to_hass(hass)
        flow = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "kiosk"}
        )
        with patch(
            "custom_components.fusionsolarplus.config_flow.FusionSolarKiosk.async_get_data",
            new_callable=AsyncMock,
        ):
            result = await hass.config_entries.flow.async_configure(
                flow["flow_id"], user_input={"kiosk_url": url}
            )
        assert result["type"] == data_entry_flow.FlowResultType.ABORT
        assert result["reason"] == "already_configured"

    @pytest.mark.asyncio
    async def test_step_kiosk_invalid_url(self, hass: HomeAssistant):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "kiosk"}
        )
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={"kiosk_url": "https://example.com/no-key"},
        )
        assert result2["type"] == data_entry_flow.FlowResultType.FORM
        assert result2["errors"]["base"] == "invalid_kiosk_url"

    @pytest.mark.asyncio
    async def test_credentials_form_initial_display(self, hass: HomeAssistant):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "credentials"}
        )
        assert result["type"] == data_entry_flow.FlowResultType.FORM
        assert result["step_id"] == "credentials"

    @pytest.mark.asyncio
    async def test_credentials_auth_failed(self, hass: HomeAssistant):
        with patch(
            "custom_components.fusionsolarplus.config_flow.FusionSolarAuth.login",
            AsyncMock(side_effect=AuthenticationException("Wrong password")),
        ):
            result = await hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": "credentials"},
                data={
                    "username": "user@example.com",
                    "password": "wrongpassword",
                    "subdomain": "region01eu5",
                },
            )
            assert result["type"] == data_entry_flow.FlowResultType.FORM
            assert result["errors"] == {"base": "auth_failed"}

    @pytest.mark.asyncio
    async def test_credentials_cannot_connect(self, hass: HomeAssistant):
        with patch(
            "custom_components.fusionsolarplus.config_flow.FusionSolarAuth.login",
            AsyncMock(side_effect=FusionSolarException("Connection timeout")),
        ):
            result = await hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": "credentials"},
                data={
                    "username": "user@example.com",
                    "password": "password",
                    "subdomain": "region01eu5",
                },
            )
            assert result["type"] == data_entry_flow.FlowResultType.FORM
            assert result["errors"] == {"base": "cannot_connect"}

    @pytest.mark.asyncio
    async def test_credentials_no_plants_found(self, hass: HomeAssistant):
        with (
            patch(
                "custom_components.fusionsolarplus.config_flow.FusionSolarAuth.login",
                AsyncMock(),
            ),
            patch(
                "custom_components.fusionsolarplus.config_flow.get_station_list",
                AsyncMock(return_value=[]),
            ),
        ):
            result = await hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": "credentials"},
                data={
                    "username": "user@example.com",
                    "password": "password",
                    "subdomain": "region01eu5",
                },
            )
            assert result["type"] == data_entry_flow.FlowResultType.FORM
            assert result["errors"] == {"base": "no_plants"}

    @pytest.mark.asyncio
    async def test_happy_path_to_entry_creation(
        self, hass: HomeAssistant, mock_station_list, mock_device_list
    ):
        with (
            patch(
                "custom_components.fusionsolarplus.config_flow.FusionSolarAuth.login",
                AsyncMock(),
            ),
            patch(
                "custom_components.fusionsolarplus.config_flow.get_station_list",
                AsyncMock(return_value=mock_station_list),
            ),
            patch(
                "custom_components.fusionsolarplus.config_flow.get_devices_for_plant",
                AsyncMock(return_value=mock_device_list),
            ),
        ):
            # Step 1: Credentials
            result = await hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": "credentials"},
                data={
                    "username": "user@example.com",
                    "password": "password",
                    "subdomain": "region01eu5",
                },
            )
            assert result["type"] == data_entry_flow.FlowResultType.FORM
            assert result["step_id"] == "select_plant"

            # Step 2: Select Plant
            result2 = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                user_input={"plant_id": "NE=11111111"},
            )
            assert result2["type"] == data_entry_flow.FlowResultType.FORM
            assert result2["step_id"] == "confirm_devices"

            # Step 3: Confirm Devices
            result3 = await hass.config_entries.flow.async_configure(
                result2["flow_id"],
                user_input={"add_detected_devices": True},
            )
            assert result3["type"] == data_entry_flow.FlowResultType.CREATE_ENTRY
            assert result3["title"] == "Main Plant"
            assert result3["data"]["plant_id"] == "NE=11111111"
            assert result3["data"]["username"] == "user@example.com"
            assert result3["data"]["subdomain"] == "region01eu5"

    @pytest.mark.asyncio
    async def test_manual_device_branch(
        self, hass: HomeAssistant, mock_station_list, mock_device_list
    ):
        with (
            patch(
                "custom_components.fusionsolarplus.config_flow.FusionSolarAuth.login",
                AsyncMock(),
            ),
            patch(
                "custom_components.fusionsolarplus.config_flow.get_station_list",
                AsyncMock(return_value=mock_station_list),
            ),
            patch(
                "custom_components.fusionsolarplus.config_flow.get_devices_for_plant",
                AsyncMock(return_value=mock_device_list),
            ),
        ):
            # Credentials
            result = await hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": "credentials"},
                data={
                    "username": "user@example.com",
                    "password": "password",
                    "subdomain": "region01eu5",
                },
            )
            # Select Plant
            result2 = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                user_input={"plant_id": "NE=11111111"},
            )
            # Choose manual device branch
            result3 = await hass.config_entries.flow.async_configure(
                result2["flow_id"],
                user_input={"add_detected_devices": False},
            )
            assert result3["type"] == data_entry_flow.FlowResultType.FORM
            assert result3["step_id"] == "manual_device"

            # Enter manual device
            result4 = await hass.config_entries.flow.async_configure(
                result3["flow_id"],
                user_input={
                    "device_id": "CUSTOM_INV_1",
                    "device_type": "inverter",
                },
            )
            assert result4["type"] == data_entry_flow.FlowResultType.CREATE_ENTRY
            assert len(result4["data"]["manual_devices"]) == 1
            assert result4["data"]["manual_devices"][0]["device_id"] == "CUSTOM_INV_1"

    @pytest.mark.asyncio
    async def test_options_flow_updates_entity_mode_for_credentials(
        self, hass: HomeAssistant
    ):
        from custom_components.fusionsolarplus.const import (
            CONF_ENTITY_MODE,
            ENTITY_MODE_COMPLEX,
            ENTITY_MODE_SIMPLE,
        )

        entry = MockConfigEntry(
            domain=DOMAIN,
            entry_id="entry_opts_1",
            data={
                "login_type": "credentials",
                "username": "user",
                "password": "pw",
                "subdomain": "uni001eu5",
                "plant_id": "NE=1",
                CONF_ENTITY_MODE: ENTITY_MODE_COMPLEX,
            },
            options={},
        )
        entry.add_to_hass(hass)

        with (
            patch.object(hass.config_entries, "async_update_entry") as mock_update,
            patch.object(
                hass.config_entries, "async_reload", AsyncMock()
            ) as mock_reload,
        ):
            from custom_components.fusionsolarplus.config_flow import (
                FusionSolarOptionsFlow,
            )

            flow = FusionSolarOptionsFlow()
            flow.hass = hass
            flow.handler = entry.entry_id
            flow._config_entry = entry

            result = await flow.async_step_init(
                user_input={CONF_ENTITY_MODE: ENTITY_MODE_SIMPLE}
            )
            assert result["type"] == data_entry_flow.FlowResultType.CREATE_ENTRY
            mock_update.assert_called_once()
            assert (
                mock_update.call_args.kwargs["data"][CONF_ENTITY_MODE]
                == ENTITY_MODE_SIMPLE
            )
            mock_reload.assert_awaited_once_with(entry.entry_id)
