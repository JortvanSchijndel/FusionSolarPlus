"""Tests for inverter write endpoints, switch platform, and number platform."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.inverter import (
    _parse_inverter_config_signals,
    set_inverter_config_signal,
    toggle_inverter_power,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.exceptions import (
    FusionSolarException,
)
from custom_components.fusionsolarplus.const import CONF_INSTALLER
from custom_components.fusionsolarplus.number import (
    InverterConfigNumber,
)
from custom_components.fusionsolarplus.number import (
    async_setup_entry as async_setup_numbers,
)
from custom_components.fusionsolarplus.switch import (
    InverterConfigSwitch,
    InverterPowerSwitch,
)
from custom_components.fusionsolarplus.switch import (
    async_setup_entry as async_setup_switches,
)


def _sample_config_response():
    return {
        "code": 0,
        "data": [
            {
                "configSignalDisplayList": [
                    {"id": 230221005, "dataType": "ENUM", "value": "1"},
                    {
                        "id": 230222089,
                        "dataType": "USHORT",
                        "value": "30",
                        "valueRange": {
                            "ranges": [{"minValue": 1.0, "maxValue": 120.0}]
                        },
                    },
                    {"id": 230222087, "dataType": "ENUM", "value": "0"},
                    {"id": 230222088, "dataType": "ENUM", "value": "1"},
                    {"id": 230222675, "dataType": "ENUM", "value": "1"},
                    {
                        "id": 21099,
                        "dataType": "FLOAT",
                        "value": "6.600",
                        "valueRange": {"ranges": [{"minValue": 0.1, "maxValue": 6.6}]},
                    },
                ]
            }
        ],
    }


def test_parse_inverter_config_signals():
    values, ranges = _parse_inverter_config_signals(_sample_config_response())
    assert values["auto_startup_grid_recovery"] == "1"
    assert values["comm_loss_shutdown_duration"] == 30
    assert values["auto_shutdown_comm_loss"] == "0"
    assert values["auto_startup_comm_recovery"] == "1"
    assert values["remote_power_schedule"] == "1"
    assert values["max_active_power"] == 6.6
    assert ranges["max_active_power"] == {"min": 0.1, "max": 6.6}
    assert ranges["comm_loss_shutdown_duration"] == {"min": 1.0, "max": 120.0}


@pytest.mark.asyncio
async def test_set_inverter_config_signal_success():
    client = MagicMock()
    client.post = AsyncMock(return_value={"code": 0, "data": []})

    resp = await set_inverter_config_signal(client, "NE=138957392", 230221005, "0")
    assert resp["code"] == 0
    client.post.assert_awaited_once()
    args, kwargs = client.post.call_args
    assert args[0] == "/rest/pvms/web/device/v1/deviceExt/set-config-signals"
    assert kwargs["data"]["dn"] == "NE=138957392"
    assert '"230221005"' in kwargs["data"]["changeValues"]


@pytest.mark.asyncio
async def test_toggle_inverter_power_success():
    client = MagicMock()
    client.post = AsyncMock(
        side_effect=[
            {"success": True, "data": {"check": "rand123"}},
            {"success": True, "code": 0},
        ]
    )

    resp = await toggle_inverter_power(client, "NE=138957392", "21010", "secret", "0")
    assert resp["success"] is True
    assert client.post.await_count == 2


@pytest.mark.asyncio
async def test_toggle_inverter_power_missing_random_val_raises():
    client = MagicMock()
    client.post = AsyncMock(return_value={"success": False, "data": {}})

    with pytest.raises(FusionSolarException):
        await toggle_inverter_power(client, "NE=138957392", "21010", "secret", "0")


def _make_coord(hass: HomeAssistant):
    coord = MagicMock()
    coord.hass = hass
    coord.client = MagicMock()
    coord.client.post = AsyncMock(return_value={"code": 0})
    coord.async_request_refresh = AsyncMock()
    coord.async_add_listener = MagicMock()
    coord.last_update_success = True
    coord.data = {
        "INV_1": {
            "device_type": "inverter",
            "device_name": "Inverter-2",
            "device_dn": "NE=138957392",
            "model": "SUN2000-6KTL-M0",
            "sw_version": "V100",
            "sn": "HV19A",
            "config_ranges": {"max_active_power": {"min": 0.1, "max": 6.6}},
            "values": {
                "inverter_status": "Grid connected",
                "auto_startup_grid_recovery": "1",
                "auto_shutdown_comm_loss": "0",
                "auto_startup_comm_recovery": "1",
                "remote_power_schedule": "1",
                "comm_loss_shutdown_duration": 30,
                "max_active_power": 6.6,
            },
        }
    }
    return coord


@pytest.mark.asyncio
async def test_platforms_require_installer_enabled(hass: HomeAssistant):
    coord = _make_coord(hass)
    entry = MagicMock()
    entry.runtime_data = coord
    entry.data = {"login_type": "credentials", CONF_INSTALLER: False}
    entry.options = {}
    entry.async_on_unload = MagicMock()

    added_sw = []
    added_num = []
    await async_setup_switches(hass, entry, added_sw.extend)
    await async_setup_numbers(hass, entry, added_num.extend)
    assert added_sw == []
    assert added_num == []


@pytest.mark.asyncio
async def test_platforms_add_entities_when_installer_enabled(hass: HomeAssistant):
    coord = _make_coord(hass)
    entry = MagicMock()
    entry.runtime_data = coord
    entry.data = {"login_type": "credentials", "password": "pw", CONF_INSTALLER: True}
    entry.options = {}
    entry.async_on_unload = MagicMock()

    added_sw = []
    added_num = []
    await async_setup_switches(hass, entry, added_sw.extend)
    await async_setup_numbers(hass, entry, added_num.extend)

    assert len(added_sw) == 5
    assert len(added_num) == 2

    power_sw = next(e for e in added_sw if isinstance(e, InverterPowerSwitch))
    assert power_sw.is_on is True
    coord.data["INV_1"]["values"]["inverter_status"] = "OFF : instructed shutdown"
    assert power_sw.is_on is False

    cfg_sw = next(
        e
        for e in added_sw
        if isinstance(e, InverterConfigSwitch)
        and e.entity_description.key == "auto_shutdown_comm_loss"
    )
    assert cfg_sw.is_on is False
    with patch.object(cfg_sw, "async_write_ha_state"):
        await cfg_sw.async_turn_on()
    assert cfg_sw.is_on is True

    max_power_num = next(
        e
        for e in added_num
        if isinstance(e, InverterConfigNumber)
        and e.entity_description.key == "max_active_power"
    )
    assert max_power_num.native_min_value == 0.1
    assert max_power_num.native_max_value == 6.6
    assert max_power_num.native_value == 6.6
    with patch.object(max_power_num, "async_write_ha_state"):
        await max_power_num.async_set_native_value(5.0)
    assert max_power_num.native_value == 5.0
