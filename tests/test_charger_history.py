"""Charger history service and PVMS response tests."""

from datetime import date, datetime
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.fusionsolarplus import _register_services
from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.car_charger import (
    get_car_charger_data,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.charger_history import (
    get_charger_history,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.exceptions import (
    FusionSolarException,
)
from custom_components.fusionsolarplus.const import DOMAIN
from custom_components.fusionsolarplus.coordinator import FusionSolarCoordinator

pytestmark = pytest.mark.asyncio
ZONE = ZoneInfo("Europe/Copenhagen")
DAY = date(2026, 12, 19)
START = 1797634800


def response(signal, *pairs):
    return {
        "success": True,
        "data": {
            signal: {
                "pmDataList": [
                    {"startTime": ts, "counterValue": value} for ts, value in pairs
                ]
            }
        },
    }


@pytest.mark.parametrize(
    "children,expected",
    [
        ([{"elementId": 11, "elementDn": "NE=99"}], "NE=99"),
        ([{"elementId": 11}], None),
        ([{"elementId": 11, "elementDn": "NE=1"}], None),
        (
            [
                {"elementId": 11, "elementDn": "NE=99"},
                {"elementId": 12, "elementDn": "NE=98"},
            ],
            None,
        ),
    ],
)
async def test_connector_identity(children, expected):
    client = AsyncMock()
    client.get.return_value = {"data": {"mo": {"dnId": 22}}}
    client.post.side_effect = [
        {"childList": children},
        {"11": [{"id": 10013, "value": 0}]},
    ]
    result = await get_car_charger_data(client, "NE=1", "Wallbox", "charger")
    assert result["connector_dn"] == expected
    assert result["values"]["output_power"] == 0
    assert client.get.await_count == 1


async def test_sparse_counter_and_idle_power():
    client = AsyncMock()
    client.get.side_effect = [
        response(
            "30003",
            (START + 3600, 17.1),
            (START + 300, 1.7976931348623157e308),
            (START, 7.0),
            (START + 86400, 42),
        ),
        response(
            "30020",
            (START, 0),
            (START + 300, 10.3),
            (START + 300, 10.3),
            (START + 600, None),
            (START + 900, float("nan")),
            (START + 1200, False),
        ),
    ]
    data = await get_charger_history(client, "NE=99", DAY, ZONE)
    assert data == {
        "date": "2026-12-19",
        "total_energy_kwh": [
            {"start": "2026-12-19T00:00:00+01:00", "value": 7.0},
            {"start": "2026-12-19T01:00:00+01:00", "value": 17.1},
        ],
        "output_power_kw": [
            {"start": "2026-12-19T00:00:00+01:00", "value": 0},
            {"start": "2026-12-19T00:05:00+01:00", "value": 10.3},
        ],
    }
    for call, signal in zip(
        client.get.await_args_list, ("30003", "30020"), strict=True
    ):
        assert call.args == ("/rest/pvms/web/device/v1/device-history-data",)
        assert call.kwargs["params"] == {
            "deviceDn": "NE=99",
            "date": 1797678000000,
            "signalIds": signal,
        }


async def test_repeated_hour_and_empty_series():
    day = date(2026, 10, 25)
    first = int(datetime(2026, 10, 25, 2, tzinfo=ZONE, fold=0).timestamp())
    client = AsyncMock()
    client.get.side_effect = [
        response("30003", (first, 2), (first + 3600, 3)),
        response("30020"),
    ]
    result = await get_charger_history(client, "NE=99", day, ZONE)
    assert [s["start"] for s in result["total_energy_kwh"]] == [
        "2026-10-25T02:00:00+02:00",
        "2026-10-25T02:00:00+01:00",
    ]
    assert result["output_power_kw"] == []


@pytest.mark.parametrize(
    "payload",
    [
        b"invalid",
        {"success": False},
        response("30002"),
        response("30003", (START, 0), (START, 1)),
    ],
)
async def test_invalid_history(payload):
    client = AsyncMock()
    client.get.return_value = payload
    with pytest.raises(FusionSolarException):
        await get_charger_history(client, "NE=99", DAY, ZONE)
    client.get.assert_awaited_once()


async def test_history_action(hass):
    entry = MockConfigEntry(
        domain=DOMAIN, data={"plant_id": "NE=1", "login_type": "credentials"}
    )
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "charger")}
    )
    client = AsyncMock()
    coord = FusionSolarCoordinator(hass, client, MagicMock(), entry)
    coord.data = {
        "charger": {"device_type": "car_charger", "connector_dn": "NE=99", "values": {}}
    }
    entry.runtime_data = coord
    _register_services(hass)
    _register_services(hass)

    async def fetch():
        return await hass.services.async_call(
            DOMAIN,
            "get_charger_history",
            {"device_id": device.id, "date": "2026-12-19"},
            blocking=True,
            return_response=True,
        )

    client.get.side_effect = [response("30003"), response("30020")]
    assert await fetch() == {
        "date": "2026-12-19",
        "total_energy_kwh": [],
        "output_power_kw": [],
    }
    assert client.get.await_args.kwargs["params"]["deviceDn"] == "NE=99"
    client.get.side_effect = TimeoutError()
    with pytest.raises(HomeAssistantError):
        await fetch()
    coord.data["charger"]["connector_dn"] = None
    with pytest.raises(ServiceValidationError):
        await fetch()
    assert client.get.await_count == 3
    client.post.assert_not_awaited()
