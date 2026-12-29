"""Tests for EMMA write endpoints, select, switch, and number platforms."""

from types import MappingProxyType
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.emma import (
    set_emma_config_signal,
)
from custom_components.fusionsolarplus.const import CONF_INSTALLER
from custom_components.fusionsolarplus.number import (
    EmmaConfigNumber,
)
from custom_components.fusionsolarplus.number import (
    async_setup_entry as async_setup_numbers,
)
from custom_components.fusionsolarplus.select import (
    EmmaConfigSelect,
)
from custom_components.fusionsolarplus.select import (
    async_setup_entry as async_setup_selects,
)
from custom_components.fusionsolarplus.switch import (
    EmmaConfigSwitch,
)
from custom_components.fusionsolarplus.switch import (
    async_setup_entry as async_setup_switches,
)


def _make_emma_coord(hass: HomeAssistant):
    coord = MagicMock()
    coord.hass = hass
    coord.client = MagicMock()
    coord.client.post = AsyncMock(return_value={"code": 0})
    coord.async_request_refresh = AsyncMock()
    coord.async_add_listener = MagicMock()
    coord.last_update_success = True
    coord.data = {
        "EMMA_1": {
            "device_type": "emma",
            "device_name": "EMMA-BT2520391766",
            "device_dn": "NE=184423472",
            "model": "EMMA-A02",
            "sw_version": "V100",
            "sn": "BT2520391766",
            "values": {
                "active_power_control_mode": "Zero Export Limitation",
                "peak_shaving": "Disable",
                "working_mode": "Maximum self-consumption",
                "pv_power_priority": "Appliances first",
                "charge_from_ac": "Disable",
                "seamless_switchover": "Enable",
                "shutdown_at_high_feed_in_power": "Disable",
                "max_grid_power_during_battery_discharge": 0,
                "maximum_mains_power": 0.5,
            },
        }
    }
    return coord


@pytest.mark.asyncio
async def test_set_emma_config_signal_success():
    client = MagicMock()
    client.post = AsyncMock(return_value={"code": 0, "data": []})

    resp = await set_emma_config_signal(client, "NE=184423472", 21021, "5")
    assert resp["code"] == 0
    args, kwargs = client.post.call_args
    assert args[0] == "/rest/pvms/web/device/v1/deviceExt/set-config-signals"
    assert kwargs["data"]["dn"] == "NE=184423472"
    assert '"21021"' in kwargs["data"]["changeValues"]


@pytest.mark.asyncio
async def test_emma_controls_created_with_mapping_proxy(hass: HomeAssistant):
    coord = _make_emma_coord(hass)
    entry = MagicMock()
    entry.runtime_data = coord
    entry.data = MappingProxyType(
        {"login_type": "credentials", "password": "pw", CONF_INSTALLER: True}
    )
    entry.options = MappingProxyType({})
    entry.async_on_unload = MagicMock()

    added_sel = []
    added_sw = []
    added_num = []
    await async_setup_selects(hass, entry, added_sel.extend)
    await async_setup_switches(hass, entry, added_sw.extend)
    await async_setup_numbers(hass, entry, added_num.extend)

    assert len(added_sel) == 4
    assert len(added_sw) == 3
    assert len(added_num) == 2

    working_mode = next(
        e
        for e in added_sel
        if isinstance(e, EmmaConfigSelect)
        and e.entity_description.key == "working_mode"
    )
    assert working_mode.current_option == "Maximum self-consumption"
    with patch.object(working_mode, "async_write_ha_state"):
        await working_mode.async_select_option("TOU")
    assert working_mode.current_option == "TOU"

    charge_ac = next(
        e
        for e in added_sw
        if isinstance(e, EmmaConfigSwitch)
        and e.entity_description.key == "charge_from_ac"
    )
    assert charge_ac.is_on is False
    with patch.object(charge_ac, "async_write_ha_state"):
        await charge_ac.async_turn_on()
    assert charge_ac.is_on is True

    mains_num = next(
        e
        for e in added_num
        if isinstance(e, EmmaConfigNumber)
        and e.entity_description.key == "maximum_mains_power"
    )
    assert mains_num.native_min_value == 0.0
    assert mains_num.native_max_value == 25.0
    assert mains_num.native_value == 0.5
    with patch.object(mains_num, "async_write_ha_state"):
        await mains_num.async_set_native_value(3.5)
    assert mains_num.native_value == 3.5
