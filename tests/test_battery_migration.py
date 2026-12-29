"""Check v2 battery module IDs against the entities exposed by the v3 endpoint."""

from unittest.mock import AsyncMock

import pytest

from custom_components.fusionsolarplus.api.constants import MODULE_SIGNALS
from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.battery import (
    get_battery_data,
)
from custom_components.fusionsolarplus.descriptors import resolve_descriptor
from custom_components.fusionsolarplus.migration import map_v2_unique_id_to_v3


def _map(module, signal):
    return map_v2_unique_id_to_v3("Battery", "NE=3", f"NE=3_module{module}_{signal}")


@pytest.mark.parametrize("module", ["1", "2", "3", "4"])
def test_module_signals_have_distinct_targets(module):
    """Each module has eleven readings plus nine for each of its three packs."""
    targets = set()
    for signal in MODULE_SIGNALS[module]:
        target = _map(module, signal)
        if target is None:
            continue
        platform, uid = target
        assert platform == "sensor"
        assert uid.startswith(f"NE=3_module_{module}_")
        assert resolve_descriptor("battery", uid.removeprefix("NE=3_")) is not None
        assert uid not in targets
        targets.add(uid)
    assert len(targets) == 11 + 3 * 9


@pytest.mark.parametrize(
    ("module", "signal"),
    [
        ("2", "230320211"),  # Pack 2 firmware, not pack 1 discharge energy
        ("3", "230320536"),  # Module serial number
        ("4", "230320641"),  # Module number
        ("3", "230320463"),  # Module 1 signal with a different module prefix
        ("4", "999999999"),
    ],
)
def test_unsupported_module_signal_has_no_target(module, signal):
    assert _map(module, signal) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("module", "signal", "name", "key"),
    [
        ("1", "230320463", "SOC", "soc"),
        ("2", "230320468", "SOC", "soc"),
        (
            "2",
            "230320199",
            "[Battery pack 1] Operating Status",
            "bp_1_operating_status",
        ),
        ("2", "230320200", "[Battery pack 1] SOC", "bp_1_soc"),
        (
            "2",
            "230320209",
            "[Battery pack 1] Total Discharge Energy",
            "bp_1_total_discharge_energy",
        ),
        ("3", "230320529", "SOC", "soc"),
        ("3", "230320546", "[Battery pack 1] Capacity", "bp_1_capacity"),
        ("3", "230320553", "[Battery pack 1] SOC", "bp_1_soc"),
        ("4", "230320609", "[Battery pack 1] Current", "bp_1_current"),
        ("4", "230320610", "[Battery pack 1] SOC", "bp_1_soc"),
        ("4", "230320585", "[DC/DC] Bus Voltage", "bus_voltage"),
    ],
)
async def test_migrated_module_matches_realtime_key(module, signal, name, key):
    """A migrated registry entry must receive updates from the same measurement."""
    prefix = f"[Module {module}] "
    pack_numbers = {
        "1": "230320265",
        "2": "230320268",
        "3": "230320646",
        "4": "230320649",
    }
    signals = [
        {
            "id": pack_numbers[module],
            "name": prefix + "[Battery pack 1] No.",
            "realValue": "1",
        },
        {"id": signal, "name": prefix + name, "realValue": "42"},
    ]
    client = AsyncMock()
    client.get.side_effect = [
        {"success": True, "data": []},
        *[
            {"success": True, "data": signals if index == module else []}
            for index in ("1", "2", "3", "4")
        ],
    ]
    data = await get_battery_data(client, "NE=3", "Battery", "NE=3")
    expected = f"module_{module}_{key}"
    assert data["values"][expected] == 42
    assert _map(module, signal) == ("sensor", f"NE=3_{expected}")
