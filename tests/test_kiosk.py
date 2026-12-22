"""Exercise both Kiosk endpoints with the same client used during setup."""

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.fusionsolarplus.api.kiosk.kiosk import (
    FusionSolarKiosk,
    FusionSolarKioskAuthError,
    FusionSolarKioskConnectionError,
    FusionSolarKioskException,
)

URL = "https://example.com/#/kiosk?kk=demo"


def response(payload, status=200):
    request = MagicMock()
    request.__aenter__.return_value.status = status
    decode = AsyncMock(return_value=payload)
    if isinstance(payload, Exception):
        decode.side_effect = payload
    request.__aenter__.return_value.json = decode
    return request


@pytest.mark.parametrize(
    "primary",
    [
        json.JSONDecodeError("html", "<html>", 0),
        ["unexpected"],
        {"success": True, "data": "{"},
        {"success": True, "data": "[]"},
        {"success": True, "data": {"realKpi": None}},
        {"success": True, "data": {"realKpi": ["bad"]}},
        {"success": True, "data": {"realKpi": {"unrelated": 3}}},
        {"success": False, "failCode": 17},
    ],
)
async def test_legacy_kiosk_recovers_unusable_primary(mock_session, primary):
    mock_session.get.return_value = response(primary)
    mock_session.post.return_value = response(
        {
            "failCode": 0,
            "data": {
                "stationOverview": {"stationName": "West"},
                "realKpi": {"curPower": 0, "dayEnergy": "2.3"},
            },
        }
    )
    client = FusionSolarKiosk(mock_session, URL)
    values = await client.async_get_data()
    assert client.plant_name == "West"
    assert values["realTimePower"] == 0
    assert values["dailyEnergy"] == 2.3
    assert mock_session.post.call_args.kwargs["json"] == {"kk": "demo"}


@pytest.mark.parametrize("envelope", [{"success": True}, {"failCode": 0}])
async def test_valid_kiosk_payload_needs_no_post(mock_session, envelope):
    body = json.dumps({"stationOverview": None, "realKpi": {"dailyEnergy": 0}}).replace(
        '"', "&quot;"
    )
    mock_session.get.return_value = response({**envelope, "data": body})
    client = FusionSolarKiosk(mock_session, URL)
    assert (await client.async_get_data())["dailyEnergy"] == 0
    mock_session.post.assert_not_called()


@pytest.mark.parametrize(
    "payload, status, error",
    [
        (None, 503, FusionSolarKioskConnectionError),
        ({"success": False, "failCode": 1}, 200, FusionSolarKioskAuthError),
        (json.JSONDecodeError("bad", "!", 0), 200, FusionSolarKioskException),
        ({"success": True, "data": "null"}, 200, FusionSolarKioskException),
    ],
)
async def test_broken_fallback_reports_its_own_failure(
    mock_session, payload, status, error
):
    mock_session.get.return_value = response({"success": False, "failCode": 9})
    mock_session.post.return_value = response(payload, status)
    with pytest.raises(error):
        await FusionSolarKiosk(mock_session, URL).async_get_data()


async def test_readable_alias_survives_invalid_values(mock_session):
    mock_session.get.return_value = response(
        {
            "success": True,
            "data": {
                "realKpi": {
                    "realTimePower": "--",
                    "curPower": 0,
                    "dailyEnergy": "NaN",
                    "monthCapacity": False,
                    "yearEnergy": "Infinity",
                    "cumulativeEnergy": "42",
                }
            },
        }
    )
    values = await FusionSolarKiosk(mock_session, URL).async_get_data()
    assert values == {
        "realTimePower": 0,
        "dailyEnergy": None,
        "monthEnergy": None,
        "yearEnergy": None,
        "cumulativeEnergy": 42,
    }
    mock_session.post.assert_not_called()
