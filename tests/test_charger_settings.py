"""Read-only Wallbox configuration, using synthetic portal responses."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.car_charger import (
    get_car_charger_data,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.charger_settings import (
    ChargerSettings,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.exceptions import (
    FusionSolarException,
)
from custom_components.fusionsolarplus.coordinator import FusionSolarCoordinator
from custom_components.fusionsolarplus.descriptors import (
    is_entity_included_for_mode,
    resolve_descriptor,
)

pytestmark = pytest.mark.asyncio


async def test_settings_are_scoped_to_the_requested_objects():
    client = AsyncMock()
    client.post.return_value = {
        "11": [
            {"id": 20001, "value": "9.5", "unit": "kW"},
            {"id": 538976598, "value": "11"},
            {"id": 20002, "value": "0"},
            {"id": 20034, "value": "private"},
        ],
        "22": [
            {"id": "20002", "value": "1", "realValue": "localized label"},
            {"id": 20003, "value": "16", "unit": "A"},
            {"id": 20004, "value": 0},
            {"id": 20005, "value": 2},
            {"id": 20006, "value": 0},
            {"id": 20007, "value": "1.5"},
            {"id": 538976529, "value": 1},
            {"id": 20001, "value": "99"},
        ],
        "33": [{"id": 20003, "value": "99"}],
    }
    values = await ChargerSettings().read(client, "box", "11", "22")
    assert values == {
        "dynamic_power_limit": 9.5,
        "fixed_power_limit": 11,
        "configured_working_mode": "PV preferred",
        "maximum_charge_current": 16,
        "automatic_phase_switching": "Disabled",
        "connector_locking_mode": "After plug-in",
        "pv_grid_power_limit": 0,
        "pv_start_threshold": 1.5,
        "dynamic_charge_power_enabled": "Enabled",
    }
    for key in values:
        assert resolve_descriptor("car_charger", key).entity_category == "diagnostic"
        assert is_entity_included_for_mode("car_charger", key, "complex")
        assert not is_entity_included_for_mode("car_charger", key, "simple")
    client.post.assert_awaited_once()
    request = client.post.await_args
    assert request.args == ("/rest/neteco/web/homemgr/v1/device/get-config-info",)
    assert request.kwargs["allow_redirects"] is False
    assert request.kwargs["json"] == {
        "conditions": [
            {"dnId": "11", "queryAll": False, "signals": [20001, 538976598]},
            {
                "dnId": "22",
                "queryAll": False,
                "signals": [20002, 20003, 20004, 20005, 20006, 20007, 538976529],
            },
        ],
        "verbose": True,
    }


async def test_invalid_or_duplicate_settings_are_omitted():
    client = AsyncMock()
    client.post.return_value = {
        "22": [
            None,
            {},
            {"id": 20002, "value": 7},
            {"id": 20003, "value": "NaN"},
            {"id": 20004, "value": 1},
            {"id": 20004, "value": 0},
            {"id": 20006, "value": "500", "unit": "W"},
            {"id": 20007, "value": "-"},
            {"id": 538976529, "value": 0},
        ]
    }
    assert await ChargerSettings().read(client, "box", "11", "22") == {
        "dynamic_charge_power_enabled": "Disabled"
    }


async def test_cache_expires_on_error_and_tracks_connector_replacement():
    client = AsyncMock()
    settings = ChargerSettings()
    client.post.side_effect = [
        {"22": [{"id": 20003, "value": "16"}]},
        TimeoutError(),
        {"23": [{"id": 20003, "value": "32"}]},
    ]
    with patch(
        "custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.charger_settings.time"
    ) as clock:
        clock.monotonic.return_value = 10
        assert await settings.read(client, "box", "11", "22") == {
            "maximum_charge_current": 16
        }
        clock.monotonic.return_value = 309
        assert await settings.read(client, "box", "11", "22") == {
            "maximum_charge_current": 16
        }
        clock.monotonic.return_value = 310
        assert await settings.read(client, "box", "11", "22") == {}
        assert await settings.read(client, "box", "11", "22") == {}
        assert await settings.read(client, "box", "11", "23") == {
            "maximum_charge_current": 32
        }
    assert client.post.await_count == 3


@pytest.mark.parametrize("connector", ["None", "11", "0", ""])
async def test_ambiguous_identity_skips_request(connector):
    client = AsyncMock()
    assert await ChargerSettings().read(client, "box", "11", connector) == {}
    client.post.assert_not_awaited()


@pytest.mark.parametrize("count, enabled", [(1, True), (1, False), (2, True)])
async def test_telemetry_survives_unavailable_settings(count, enabled):
    client = AsyncMock()
    client.get.return_value = {"data": {"mo": {"dnId": 11}}}
    client.post.side_effect = [
        {"childList": [{"elementId": 22 + i} for i in range(count)]},
        {"22": [{"id": 10013, "value": "3.5"}]},
        FusionSolarException("Access denied"),
    ]
    result = await get_car_charger_data(
        client, "box", "Test", "id", settings=ChargerSettings() if enabled else None
    )
    assert result["values"] == {"output_power": 3.5}
    assert client.post.await_count == (3 if enabled and count == 1 else 2)


@pytest.mark.parametrize("mode", ["simple", "complex"])
async def test_coordinator_settings_mode(hass, mode):

    client = AsyncMock()
    client.get.return_value = {"data": {"mo": {"dnId": 11}}}
    client.post.side_effect = [
        {"childList": [{"elementId": 22}]},
        {"22": [{"id": 10004, "realValue": "Charging"}]},
        *([{"22": [{"id": 20002, "value": "0"}]}] if mode == "complex" else []),
        {"22": [{"id": 20002, "value": "0"}]},  # wallbox control
        {"chargeStatus": 1},
        {"code": 0, "data": {"records": []}},
    ]
    entry = MagicMock(data={"plant_id": "test"}, options={"entity_mode": mode})
    coordinator = FusionSolarCoordinator(hass, client, MagicMock(), entry)
    _, data = await coordinator._fetch_device_data(
        {"deviceDn": "box", "type": "car_charger"}
    )
    assert data["values"]["status"] == "Charging"
    if mode == "complex":
        assert data["values"]["configured_working_mode"] == "Normal"
        assert client.post.await_count == 6
    else:
        assert "configured_working_mode" not in data["values"]
        assert client.post.await_count == 5
