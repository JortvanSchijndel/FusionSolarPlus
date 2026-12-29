"""Module diagnostics from the existing query-battery-dc responses."""

from unittest.mock import AsyncMock

import pytest
from homeassistant.const import EntityCategory

from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.battery import (
    get_battery_data,
)
from custom_components.fusionsolarplus.descriptors import (
    is_entity_included_for_mode,
    resolve_descriptor,
)


def pack(slot, number, soc, voltage, low, high, module=1):
    return [
        {
            "id": slot * 10 + i,
            "name": f"[Module {module}] [Battery pack {slot}] {name}",
            "realValue": str(value),
            "latestTime": 1700000000,
            "unit": unit,
        }
        for i, (name, value, unit) in enumerate(
            [
                ("No.", number, ""),
                ("SOC", soc, "%"),
                ("Voltage", voltage, "V"),
                ("Minimum temperature", low, "℃"),
                ("Maximum temperature", high, "℃"),
            ]
        )
    ]


def sample():
    return (
        pack(1, 1, 93, 53.1, 23.1, 26.2)
        + pack(2, 2, 91, 53, 25.4, 28.3)
        + pack(3, 0, 0, 0, 0, 0)
    )


async def read(*modules):
    client = AsyncMock()
    responses = [[], *modules] + [[]] * (4 - len(modules))
    client.get.side_effect = [{"success": True, "data": rows} for rows in responses]
    result = await get_battery_data(client, "dn", "Battery", "test")
    assert client.get.await_count == 5
    return result["values"]


@pytest.mark.asyncio
async def test_pack_spreads():
    values = await read(sample()[::-1])
    assert values["module_1_bp_1_soc"] == 93
    assert "module_1_bp_3_soc" not in values
    for metric, expected, unit in [
        ("soc", 2, "pp"),
        ("voltage", 0.1, "V"),
        ("temperature", 5.2, "°C"),
    ]:
        key = f"module_1_pack_{metric}_spread"
        assert values[key] == expected
        desc = resolve_descriptor("battery", key)
        assert desc.native_unit_of_measurement == unit
        assert desc.entity_category == EntityCategory.DIAGNOSTIC
        assert desc.state_class == "measurement"
        assert not is_entity_included_for_mode("battery", key, "simple")
        assert is_entity_included_for_mode("battery", key, "complex")


@pytest.mark.asyncio
async def test_three_packs_and_separate_modules():
    second = []
    for n in (1, 2, 3):
        second.extend(pack(n, n, 0 if n == 3 else 100, 52, -3, 1, module=2))
    values = await read(sample(), second)
    assert values["module_1_pack_soc_spread"] == 2
    assert values["module_2_pack_soc_spread"] == 100
    assert values["module_2_pack_voltage_spread"] == 0
    assert values["module_2_pack_temperature_spread"] == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [None, "--", "NaN", "inf", "-1", "101", True])
async def test_bad_soc_only_affects_soc(bad):
    rows = sample()
    rows[6]["realValue"] = bad
    values = await read(rows)
    assert values.get("module_1_pack_soc_spread") is None
    assert values["module_1_pack_voltage_spread"] == 0.1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "index,change,metric",
    [
        (7, {"unit": "mV"}, "voltage"),
        (7, {"realValue": "0"}, "voltage"),
        (8, {"realValue": "29"}, "temperature"),
        (9, {"latestTime": 1699999999}, "temperature"),
        (6, {"latestTime": None}, "soc"),
    ],
)
async def test_invalid_pair(index, change, metric):
    rows = sample()
    rows[index].update(change)
    values = await read(rows)
    assert values[f"module_1_pack_{metric}_spread"] is None


@pytest.mark.asyncio
async def test_no_partial_spread():
    rows = sample()
    for incomplete in [
        rows[:5] + rows[10:],
        rows[:10],
        rows + [rows[0]],
        [*rows[:5], *pack(2, 0, 0, 0, 0, 0), *rows[10:]],
    ]:
        assert not any(key.endswith("_spread") for key in await read(incomplete))
    for missing in [rows[:6] + rows[7:], rows + [rows[6]]]:
        assert (await read(missing)).get("module_1_pack_soc_spread") is None


@pytest.mark.asyncio
async def test_missing_third_soc_does_not_reduce_the_comparison_to_two_packs():
    third = pack(3, 3, 80, 53.2, 20, 29)
    values = await read(sample()[:10] + [third[0], *third[2:]])
    assert values["module_1_pack_soc_spread"] is None
    assert values["module_1_pack_voltage_spread"] == 0.2
    assert values["module_1_pack_temperature_spread"] == 9


@pytest.mark.asyncio
@pytest.mark.parametrize("first,second,empty", [(1, 3, 2), (2, 3, 1)])
async def test_nonconsecutive_slots_with_independent_metric_timestamps(
    first, second, empty
):
    rows = (
        pack(first, first, 93, 53.1, 23.1, 26.2)
        + pack(second, second, 91, 53, 25.4, 28.3)
        + pack(empty, 0.0, 0, 0, 0, 0)
    )
    for row in rows:
        if row["unit"] == "V":
            row["latestTime"] += 1
        elif row["unit"] == "℃":
            row["latestTime"] += 2
    values = await read(rows)
    assert values["module_1_pack_soc_spread"] == 2
    assert values["module_1_pack_voltage_spread"] == 0.1
    assert values["module_1_pack_temperature_spread"] == 5.2
