"""Tests for FusionSolarPlus v2 -> v3 migration and repairs."""

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.fusionsolarplus import async_setup_entry
from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.inverter import (
    get_inverter_data,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.exceptions import (
    AuthenticationException,
)
from custom_components.fusionsolarplus.const import DOMAIN
from custom_components.fusionsolarplus.migration import (
    group_v2_entries_by_account,
    is_v2_entry,
    map_v2_unique_id_to_v3,
    migrate_entity_registry_for_entries,
)
from custom_components.fusionsolarplus.repairs import (
    MigrationRepairFlow,
    async_create_fix_flow,
)


def _make_v2_entry(
    entry_id: str,
    device_type: str,
    device_id: str,
    device_name: str,
    username: str = "user@test.com",
    subdomain: str = "region01eu5",
) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        entry_id=entry_id,
        title=device_name,
        data={
            "username": username,
            "password": "secret",
            "subdomain": subdomain,
            "installer": False,
            "device_type": device_type,
            "device_id": device_id,
            "device_name": device_name,
        },
    )


def test_is_v2_entry_detection():
    """v2 entries have device_id without login_type; v3 entries have login_type."""
    v2 = _make_v2_entry("v2_inv", "Inverter", "NE=123", "My Inverter")
    v3 = MockConfigEntry(
        domain=DOMAIN,
        entry_id="v3_plant",
        data={"login_type": "credentials", "plant_id": "NE=999"},
    )
    assert is_v2_entry(v2) is True
    assert is_v2_entry(v3) is False


def test_group_v2_entries_by_account():
    """Entries with the same (username, subdomain) are grouped together."""
    e1 = _make_v2_entry("e1", "Plant", "NE=1", "Plant")
    e2 = _make_v2_entry("e2", "Inverter", "NE=2", "Inv")
    e3 = _make_v2_entry(
        "e3", "Plant", "NE=3", "Other", username="other@test.com", subdomain="uni001eu5"
    )
    grouped = group_v2_entries_by_account([e1, e2, e3])
    assert len(grouped) == 2
    assert len(grouped[("user@test.com", "region01eu5")]) == 2
    assert len(grouped[("other@test.com", "uni001eu5")]) == 1


@pytest.mark.parametrize(
    ("device_type", "device_id", "old_uid", "orig_name", "expected"),
    [
        ("Plant", "NE=1", "NE=1_dailyEnergy", None, ("sensor", "NE=1_dailyEnergy")),
        ("Inverter", "NE=2", "NE=2_10025", None, ("sensor", "NE=2_inverter_status")),
        (
            "Inverter",
            "NE=2",
            "NE=2_10023",
            None,
            ("sensor", "NE=2_internal_temperature"),
        ),
        ("Inverter", "NE=2", "NE=2_11001", None, ("sensor", "NE=2_pv1_voltage")),
        ("Inverter", "NE=2", "NE=2_11003", None, ("sensor", "NE=2_pv1_power")),
        ("Inverter", "NE=2", "NE=2_11005", None, ("sensor", "NE=2_pv2_current")),
        ("Inverter", "NE=2", "NE=2_11060", None, ("sensor", "NE=2_pv20_power")),
        ("Inverter", "NE=2", "NE=2_11061", None, None),
        ("Inverter", "NE=2", "NE=2_pv_11001", None, ("sensor", "NE=2_pv1_voltage")),
        ("Inverter", "NE=2", "NE=2_pv_11005", None, ("sensor", "NE=2_pv2_current")),
        (
            "Inverter",
            "NE=2",
            "NE=2_1-1-1_outputPower",
            None,
            ("sensor", "NE=2_opt_1_1_1_power"),
        ),
        (
            "Inverter",
            "NE=2",
            "NE=2_power_switch",
            None,
            ("switch", "NE=2_power_switch"),
        ),
        ("Battery", "NE=3", "NE=3_37004", None, ("sensor", "NE=3_37004")),
        ("Battery", "NE=3", "NE=3_10006", None, ("sensor", "NE=3_37004")),
        (
            "Battery",
            "NE=3",
            "NE=3_module1_230320463",
            None,
            ("sensor", "NE=3_module_1_soc"),
        ),
        (
            "Battery",
            "NE=3",
            "NE=3_module2_230320219",
            None,
            ("sensor", "NE=3_module_2_bp_2_charge_discharge_power"),
        ),
        (
            "Battery",
            "NE=3",
            "NE=3_module2_230320220",
            None,
            ("sensor", "NE=3_module_2_bp_2_voltage"),
        ),
        ("Power Sensor", "NE=4", "NE=4_10004", None, ("sensor", "NE=4_active_power")),
        ("SmartAssistant", "NE=5", "NE=5_11207", None, ("sensor", "NE=5_active_power")),
        ("BackupBox", "NE=6", "NE=6_10001", None, ("sensor", "NE=6_status")),
        (
            "Charger",
            "NE=7",
            "NE=7_pile_10004",
            "Status",
            ("sensor", "NE=7_status"),
        ),
        (
            "Charger",
            "NE=7",
            "NE=7_dev_10003",
            "Rated Power",
            ("sensor", "NE=7_rated_power"),
        ),
        (
            "Charger",
            "NE=7",
            "NE=7_pile_10003",
            "Rated Output Power",
            ("sensor", "NE=7_rated_output_power"),
        ),
    ],
)
def test_map_v2_unique_id_to_v3(device_type, device_id, old_uid, orig_name, expected):
    """All 7 v2 device types map accurately to their v3 platform and unique_id."""
    assert (
        map_v2_unique_id_to_v3(device_type, device_id, old_uid, original_name=orig_name)
        == expected
    )


@pytest.mark.asyncio
async def test_migrate_entity_registry_preserves_custom_entity_id(hass: HomeAssistant):
    """Custom user entity_id and friendly name are preserved when migrating in place."""
    old_entry = _make_v2_entry("old_inv", "Inverter", "NE=2", "Inverter")
    new_entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id="new_plant",
        data={"login_type": "credentials", "plant_id": "NE=1"},
    )
    old_entry.add_to_hass(hass)
    new_entry.add_to_hass(hass)

    ent_reg = er.async_get(hass)
    reg_entry = ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        "NE=2_10025",
        config_entry=old_entry,
        suggested_object_id="my_custom_solar_power",
    )
    ent_reg.async_update_entity(reg_entry.entity_id, name="My Solar Power")

    stats = migrate_entity_registry_for_entries(
        hass,
        [old_entry],
        new_entry,
        {},
        keep_legacy_entity_ids=True,
    )
    assert stats["migrated"] == 1

    updated = ent_reg.async_get("sensor.my_custom_solar_power")
    assert updated is not None
    assert updated.unique_id == "NE=2_inverter_status"
    assert updated.config_entry_id == new_entry.entry_id
    assert updated.name == "My Solar Power"


@pytest.mark.asyncio
async def test_migrate_entity_registry_unchanged_unique_id(hass: HomeAssistant):
    """Entities whose v3 unique_id matches v2 (e.g. Plant) migrate without conflict."""
    old_entry = _make_v2_entry("old_plant", "Plant", "NE=136600037", "FusionSolar")
    new_entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id="new_plant",
        data={"login_type": "credentials", "plant_id": "NE=136600037"},
    )
    old_entry.add_to_hass(hass)
    new_entry.add_to_hass(hass)

    ent_reg = er.async_get(hass)
    reg_entry = ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        "NE=136600037_flow_solar_power",
        config_entry=old_entry,
        suggested_object_id="fsp_ne_136600037_flow_solar_power",
    )

    stats = migrate_entity_registry_for_entries(
        hass,
        [old_entry],
        new_entry,
        {},
        keep_legacy_entity_ids=True,
    )
    assert stats["migrated"] == 1
    assert stats["skipped_conflict"] == 0

    updated = ent_reg.async_get(reg_entry.entity_id)
    assert updated is not None
    assert updated.unique_id == "NE=136600037_flow_solar_power"
    assert updated.config_entry_id == new_entry.entry_id


@pytest.mark.asyncio
async def test_setup_v2_entry_creates_repair_and_skips_load(hass: HomeAssistant):
    """Loading a v2 entry returns False and raises a consolidated repair issue."""
    v2_entry = _make_v2_entry("old_1", "Inverter", "NE=2", "Inverter")
    v2_entry.add_to_hass(hass)

    result = await async_setup_entry(hass, v2_entry)
    assert result is False

    issue_reg = ir.async_get(hass)
    issue = issue_reg.async_get_issue(DOMAIN, "migrate_v2_to_v3")
    assert issue is not None
    assert issue.is_fixable is True


@pytest.mark.asyncio
async def test_migration_repair_flow_auto_login_and_fallback(hass: HomeAssistant):
    """MigrationRepairFlow creates v3 import flow on success and prompts on auth failure."""
    v2_entry = _make_v2_entry("old_1", "Plant", "NE=1", "My Plant")
    v2_entry.add_to_hass(hass)

    flow = await async_create_fix_flow(hass, "migrate_v2_to_v3", None)
    assert isinstance(flow, MigrationRepairFlow)
    flow.hass = hass

    # Initial step receives issue metadata dict from RepairsFlowManager and must show form
    res = await flow.async_step_init({"issue_id": "migrate_v2_to_v3"})
    assert res["type"] == "form"
    assert res["step_id"] == "confirm"

    # Auth failure falls back to credentials step
    with patch(
        "custom_components.fusionsolarplus.repairs.FusionSolarAuth.login",
        AsyncMock(side_effect=AuthenticationException("bad creds")),
    ):
        res = await flow.async_step_confirm(
            {
                "keep_legacy_entity_ids": True,
                "entity_mode": "complex",
            }
        )
        assert res["type"] == "form"
        assert res["step_id"] == "credentials"
        assert res["errors"]["base"] == "auth_failed"

    # Valid credentials trigger SOURCE_IMPORT flow
    with (
        patch(
            "custom_components.fusionsolarplus.repairs.FusionSolarAuth.login",
            AsyncMock(),
        ),
        patch(
            "custom_components.fusionsolarplus.repairs.get_station_list",
            AsyncMock(return_value=[{"dn": "NE=1", "name": "My Plant"}]),
        ),
        patch.object(
            hass.config_entries.flow,
            "async_init",
            AsyncMock(return_value={"type": "create_entry"}),
        ) as mock_init,
    ):
        res = await flow.async_step_credentials(
            {
                "username": "user@test.com",
                "password": "new_password",
                "subdomain": "region01eu5",
                "installer": False,
            }
        )
        assert res["type"] == "create_entry"
        mock_init.assert_called_once()
        call_data = mock_init.call_args.kwargs["data"]
        assert call_data["plant_id"] == "NE=1"
        assert call_data["keep_legacy_entity_ids"] is True
        assert call_data["_v2_migrate_entry_ids"] == ["old_1"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("values", "expected_suffix"),
    [
        ({"10006": 11.0}, "10006"),
        ({"10006": None}, "10006"),
        ({"10006": 0.0, "37004": 35.0}, "10006"),
        ({"37004": 35.0}, "37004"),
        ({}, "37004"),
    ],
)
async def test_battery_setup_migrates_to_reported_signal(
    hass: HomeAssistant, values, expected_suffix
):
    """The first refresh determines which SOC sensor keeps the user's history."""
    old = _make_v2_entry("old_battery", "Battery", "NE=3", "Battery")
    new = MockConfigEntry(
        domain=DOMAIN,
        entry_id="new_plant",
        data={
            "login_type": "credentials",
            "plant_id": "NE=1",
            "username": "user@test.com",
            "password": "secret",
            "subdomain": "region01eu5",
            "_v2_migrate_entry_ids": [old.entry_id],
        },
    )
    old.add_to_hass(hass)
    new.add_to_hass(hass)
    registry = er.async_get(hass)
    previous = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        "NE=3_10006",
        config_entry=old,
        suggested_object_id="house_soc",
    )
    registry.async_update_entity(previous.entity_id, name="House battery")

    with (
        patch(
            "custom_components.fusionsolarplus.FusionSolarCoordinator"
        ) as coordinator,
        patch.object(hass.config_entries, "async_forward_entry_setups", AsyncMock()),
        patch.object(hass.config_entries, "async_remove", AsyncMock()) as remove,
    ):
        coordinator.return_value.async_config_entry_first_refresh = AsyncMock()
        coordinator.return_value.data = {
            "NE=3": {"device_type": "battery", "values": values},
            "NE=4": {"device_type": "battery", "values": {"10006": 73.0}},
        }
        assert await async_setup_entry(hass, new)
        remove.assert_awaited_once_with(old.entry_id)

    unique_id = f"NE=3_{expected_suffix}"
    assert (
        registry.async_get_entity_id("sensor", DOMAIN, unique_id) == previous.entity_id
    )
    updated = registry.async_get(previous.entity_id)
    assert updated is not None
    assert updated.config_entry_id == new.entry_id
    assert updated.name == "House battery"


@pytest.mark.parametrize(
    ("signal", "fallback"),
    [
        ("10001", "37015"),
        ("10002", "37016"),
        ("10003", "37000"),
        ("10004", "37001"),
        ("10005", "37003"),
        ("10006", "37004"),
    ],
)
def test_battery_mapping_prefers_a_reported_legacy_key(signal, fallback):
    """Use the original ID only if the same signal is present on this device."""
    uid = f"NE=3_{signal}"
    assert map_v2_unique_id_to_v3("Battery", "NE=3", uid, reported_keys={signal}) == (
        "sensor",
        uid,
    )
    assert map_v2_unique_id_to_v3("Battery", "NE=3", uid, reported_keys={fallback}) == (
        "sensor",
        f"NE=3_{fallback}",
    )


@pytest.mark.asyncio
async def test_optimizer_migration_translates_name_to_number(hass: HomeAssistant):
    """v2 used optName and v3 uses optNumber, so migration must translate them."""
    client = AsyncMock()
    client.get.side_effect = lambda url, **_: (
        {
            "success": True,
            "data": [
                {"optName": "Optimizer-1", "optNumber": "1-1-2", "outputPower": "320"},
                {"optName": "Optimizer-2", "optNumber": "1-1-1", "outputPower": "310"},
                {"optNumber": "1-1-3", "outputPower": "300"},
            ],
        }
        if url.endswith("/optimizer-info")
        else {"success": True, "data": {}}
    )
    data = await get_inverter_data(client, "NE=2", "Inverter", "NE=2")

    old = _make_v2_entry("old_inv", "Inverter", "NE=2", "Inverter")
    new = MockConfigEntry(domain=DOMAIN, entry_id="new_plant", data={})
    old.add_to_hass(hass)
    new.add_to_hass(hass)
    registry = er.async_get(hass)
    expected = {}
    for v2_name, v3_key in (
        ("Optimizer-1", "opt_1_1_2_power"),
        ("Optimizer-2", "opt_1_1_1_power"),
        ("1-1-3", "opt_1_1_3_power"),
    ):
        entity = registry.async_get_or_create(
            "sensor", DOMAIN, f"NE=2_{v2_name}_outputPower", config_entry=old
        )
        assert v3_key in data["values"]
        expected[f"NE=2_{v3_key}"] = entity.entity_id

    stats = migrate_entity_registry_for_entries(
        hass, [old], new, {}, True, device_data={"NE=2": data}
    )

    assert stats == {"migrated": 3, "skipped_unmapped": 0, "skipped_conflict": 0}
    assert {
        entity.unique_id: entity.entity_id
        for entity in er.async_entries_for_config_entry(registry, new.entry_id)
    } == expected
