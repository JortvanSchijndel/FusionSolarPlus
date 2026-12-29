"""Tests for Battery config numbers and forced charge/discharge service."""

import json
from types import MappingProxyType
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from custom_components.fusionsolarplus import _register_services
from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.battery import (
    _parse_battery_config_signals,
    forced_charge_discharge,
)
from custom_components.fusionsolarplus.const import CONF_INSTALLER, DOMAIN
from custom_components.fusionsolarplus.coordinator import FusionSolarCoordinator
from custom_components.fusionsolarplus.number import (
    BatteryConfigNumber,
)
from custom_components.fusionsolarplus.number import (
    async_setup_entry as async_setup_numbers,
)


def _sample_battery_config_response():
    return {
        "code": 0,
        "data": [
            {
                "configSignalDisplayList": [
                    {
                        "id": 10011,
                        "dataType": "UINT",
                        "value": "10000",
                        "valueRange": {
                            "ranges": [{"minValue": 200.0, "maxValue": 10000.0}]
                        },
                    },
                    {
                        "id": 10012,
                        "dataType": "UINT",
                        "value": "5500",
                        "valueRange": {
                            "ranges": [{"minValue": 200.0, "maxValue": 5500.0}]
                        },
                    },
                    {
                        "id": 230320277,
                        "dataType": "FLOAT",
                        "value": "100.0",
                        "valueRange": {
                            "ranges": [{"minValue": 90.0, "maxValue": 100.0}]
                        },
                    },
                    {
                        "id": 230320278,
                        "dataType": "FLOAT",
                        "value": "5.0",
                        "valueRange": {"ranges": [{"minValue": 0.0, "maxValue": 20.0}]},
                    },
                ]
            }
        ],
    }


def test_parse_battery_config_signals():
    values, ranges = _parse_battery_config_signals(_sample_battery_config_response())
    assert values == {
        "max_charge_power": 10000,
        "max_discharge_power": 5500,
        "end_of_charge_soc": 100.0,
        "end_of_discharge_soc": 5.0,
    }
    assert ranges["max_discharge_power"] == {"min": 200.0, "max": 5500.0}
    assert ranges["end_of_charge_soc"] == {"min": 90.0, "max": 100.0}


@pytest.mark.asyncio
async def test_forced_charge_discharge_payloads():
    client = MagicMock()
    client.post = AsyncMock(return_value={"code": 0, "data": []})

    await forced_charge_discharge(
        client, "NE=184426368", mode="charge", power_kw=5.5, duration_minutes=120
    )
    _, kwargs = client.post.call_args
    changes = json.loads(kwargs["data"]["changeValues"])
    assert changes == [
        {"id": "230320245", "value": "1"},
        {"id": "230320257", "value": "0"},
        {"id": "230320258", "value": "5.500"},
        {"id": "230320281", "value": "120"},
    ]

    await forced_charge_discharge(
        client, "NE=184426368", mode="discharge", power_kw=3.0, duration_minutes=60
    )
    _, kwargs = client.post.call_args
    changes = json.loads(kwargs["data"]["changeValues"])
    assert changes == [
        {"id": "230320245", "value": "2"},
        {"id": "230320257", "value": "0"},
        {"id": "230320259", "value": "3.000"},
        {"id": "230320281", "value": "60"},
    ]

    await forced_charge_discharge(client, "NE=184426368", mode="stop")
    _, kwargs = client.post.call_args
    changes = json.loads(kwargs["data"]["changeValues"])
    assert changes == [{"id": "230320245", "value": "0"}]

    await forced_charge_discharge(
        client,
        "NE=184426368",
        mode="charge",
        power_kw=5.0,
        target_soc=80.0,
        setting_mode="soc",
    )
    _, kwargs = client.post.call_args
    changes = json.loads(kwargs["data"]["changeValues"])
    assert changes == [
        {"id": "230320245", "value": "1"},
        {"id": "230320257", "value": "1"},
        {"id": "230320258", "value": "5.000"},
        {"id": "230320246", "value": "80.0"},
    ]


@pytest.mark.asyncio
async def test_battery_number_entities_created_and_writable(hass: HomeAssistant):
    coord = MagicMock()
    coord.hass = hass
    coord.client = MagicMock()
    coord.client.post = AsyncMock(return_value={"code": 0})
    coord.async_request_refresh = AsyncMock()
    coord.async_add_listener = MagicMock()
    coord.last_update_success = True
    coord.data = {
        "BAT_1": {
            "device_type": "battery",
            "device_name": "Battery-1",
            "device_dn": "NE=184426368",
            "config_ranges": {
                "max_charge_power": {"min": 200.0, "max": 10000.0},
                "max_discharge_power": {"min": 200.0, "max": 5500.0},
                "end_of_charge_soc": {"min": 90.0, "max": 100.0},
                "end_of_discharge_soc": {"min": 0.0, "max": 20.0},
            },
            "values": {
                "max_charge_power": 10000,
                "max_discharge_power": 5500,
                "end_of_charge_soc": 100.0,
                "end_of_discharge_soc": 5.0,
            },
        }
    }

    entry = MagicMock()
    entry.runtime_data = coord
    entry.data = MappingProxyType(
        {"login_type": "credentials", "password": "pw", CONF_INSTALLER: True}
    )
    entry.options = MappingProxyType({})
    entry.async_on_unload = MagicMock()

    added = []
    await async_setup_numbers(hass, entry, added.extend)
    assert len(added) == 4

    discharge_num = next(
        e
        for e in added
        if isinstance(e, BatteryConfigNumber)
        and e.entity_description.key == "max_discharge_power"
    )
    assert discharge_num.native_max_value == 5500.0
    assert discharge_num.native_value == 5500.0
    with patch.object(discharge_num, "async_write_ha_state"):
        await discharge_num.async_set_native_value(4000.0)
    assert discharge_num.native_value == 4000.0


@pytest.mark.asyncio
async def test_forced_charge_discharge_service(hass: HomeAssistant):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id="bat_entry_1",
        data={
            "login_type": "credentials",
            "plant_id": "NE=1",
            CONF_INSTALLER: True,
        },
    )
    entry.add_to_hass(hass)

    client = MagicMock()
    client.post = AsyncMock(return_value={"code": 0})
    coord = FusionSolarCoordinator(hass, client, MagicMock(), entry)
    coord.async_request_refresh = AsyncMock()
    coord.data = {
        "BAT_1": {
            "device_type": "battery",
            "device_name": "Battery-1",
            "device_dn": "NE=184426368",
            "values": {},
        }
    }
    entry.runtime_data = coord

    _register_services(hass)

    await hass.services.async_call(
        DOMAIN,
        "forced_charge_discharge",
        {"mode": "charge", "power_kw": 4.5, "duration_minutes": 90},
        blocking=True,
    )
    client.post.assert_awaited_once()
    coord.async_request_refresh.assert_awaited_once()

    await hass.services.async_call(
        DOMAIN,
        "forced_charge_discharge",
        {
            "mode": "discharge",
            "setting_mode": "soc",
            "power_kw": 3.0,
            "target_soc": 20.0,
        },
        blocking=True,
    )
    assert client.post.await_count == 2

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "forced_charge_discharge",
            {"mode": "charge"},
            blocking=True,
        )
