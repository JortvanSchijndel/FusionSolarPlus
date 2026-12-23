"""Tests for API endpoints in FusionSolar Plus V3."""

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.backup_box import (
    normalize_backup_box_values,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.battery import (
    get_battery_data,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.car_charger import (
    get_car_charger_data,
    normalize_car_charger_values,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.inverter import (
    get_inverter_data,
    normalize_inverter_values,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.plant import (
    get_devices_for_plant,
    get_plant_data,
    get_station_list,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.power_sensor import (
    get_power_sensor_data,
    normalize_power_sensor_values,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.exceptions import (
    FusionSolarException,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / name).read_text())


class TestInverterEndpoint:
    """Test inverter data normalization and fetching."""

    def test_normalize_inverter_normal_readings(self):
        raw = load_fixture("inverter_realtime.json")
        values = normalize_inverter_values(raw)

        assert values["active_power"] == 5.123
        assert values["cumulative_energy"] == 10234.5
        assert values["daily_energy"] == 15.3
        assert values["grid_frequency"] == 50.01
        assert values["inverter_status"] == "Normal"
        assert values["grid_voltage"] == 230.5
        assert values["internal_temperature"] == 42.0

    def test_normalize_inverter_offline_and_hyphen_status(self):
        raw = load_fixture("inverter_realtime_offline.json")
        values = normalize_inverter_values(raw)

        assert values["active_power"] is None
        assert values["cumulative_energy"] is None
        assert values["daily_energy"] is None
        # "-" on status signal is normalized to "Shutdown"
        assert values["inverter_status"] == "Shutdown"
        assert values["grid_frequency"] is None

    def test_normalize_inverter_ln_mode_mirrors_grid_voltage(self):
        raw = load_fixture("inverter_realtime_ln_mode.json")
        values = normalize_inverter_values(raw)

        assert values["output_mode"] == "L/N"
        assert values["grid_voltage"] == 230.5
        assert values["phase_a_voltage"] == 230.5

    @pytest.mark.asyncio
    async def test_get_inverter_data_success_with_pvs_and_optimizers(self):
        client = MagicMock()
        client.get = AsyncMock()
        realtime_raw = load_fixture("inverter_realtime.json")
        pv_raw = {
            "success": True,
            "data": {
                "signalList": [
                    {"name": "PV1 Voltage", "value": "350.2", "unit": "V"},
                    {"name": "PV1 Current", "value": "8.5", "unit": "A"},
                    {"name": "PV2 Voltage", "value": "345.1", "unit": "V"},
                ]
            },
        }
        pv_kpi_raw = {
            "success": True,
            "data": {
                "signals": {
                    "11001": {"realValue": "350.2"},
                    "11002": {"realValue": "8.5"},
                    "11004": {"realValue": "345.1"},
                    "11005": {"realValue": "8.0"},
                }
            },
        }
        opt_raw = {
            "success": True,
            "data": [
                {
                    "optNumber": "1-1-1",
                    "runningStatus": "Normal",
                    "outputPower": "320.0",
                }
            ],
        }
        client.get.side_effect = [realtime_raw, pv_raw, pv_kpi_raw, opt_raw]

        data = await get_inverter_data(client, "NE=1001", "Inverter 1", "INV123")

        assert data["device_type"] == "inverter"
        assert data["device_name"] == "Inverter 1"
        assert data["device_id"] == "INV123"
        assert data["values"]["active_power"] == 5.123
        assert data["values"]["pv1_voltage"] == 350.2
        assert data["values"]["pv1_current"] == 8.5
        assert data["values"]["pv2_voltage"] == 345.1
        assert data["values"]["opt_1_1_1_status"] == "Normal"
        assert data["values"]["opt_1_1_1_power"] == 320.0

    @pytest.mark.asyncio
    async def test_get_inverter_data_fetches_internal_temp_and_efficiency_from_kpi(
        self,
    ):
        client = MagicMock()
        client.get = AsyncMock()
        # Simulate realtime response without 10023 (Internal temperature) or 10022
        realtime_raw = {
            "success": True,
            "data": [
                {
                    "groupName": "Others",
                    "signals": [
                        {"id": 10018, "value": "1.200", "unit": "kW"},
                    ],
                }
            ],
        }
        pv_raw = {"success": True, "data": {"signalList": []}}
        kpi_raw = {
            "success": True,
            "data": {
                "signals": {
                    "10023": {"realValue": "19.7", "value": "19.7"},
                    "10022": {"realValue": "100.00", "value": "100.00"},
                }
            },
        }
        opt_raw = {"success": True, "data": []}
        client.get.side_effect = [realtime_raw, pv_raw, kpi_raw, opt_raw]

        data = await get_inverter_data(client, "NE=184426366", "Inverter 1", "INV1")
        assert data["values"]["internal_temperature"] == 19.7
        assert data["values"]["inverter_efficiency"] == 100.0

    @pytest.mark.asyncio
    async def test_get_inverter_data_realtime_failure_returns_empty_values(self):
        client = MagicMock()
        client.get = AsyncMock(return_value={"success": False, "code": 500})

        data = await get_inverter_data(client, "NE=1001", "Inverter 1", "INV123")
        assert data["values"] == {}


class TestPlantEndpoint:
    """Test plant station list, device discovery, and data calculation."""

    @pytest.mark.asyncio
    async def test_get_station_list_success(self):
        client = MagicMock()
        client.post = AsyncMock(return_value=load_fixture("station_list.json"))

        plants = await get_station_list(client)
        assert len(plants) == 2
        assert plants[0]["dn"] == "NE=11111111"
        assert plants[0]["stationName"] == "Home Solar"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("size", "metadata"), [(0, {"total": 0}), (100, {"total": 100}), (1, {})]
    )
    async def test_single_station_page_needs_no_followup(self, size, metadata):
        stations = [{"dn": f"NE={i}"} for i in range(size)]
        client = MagicMock()
        client.post = AsyncMock(
            return_value={"success": True, "data": {"list": stations, **metadata}}
        )
        assert await get_station_list(client) == stations
        client.post.assert_awaited_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("total", [-1, True, 1.5, "unknown"])
    async def test_invalid_station_count_raises(self, total):
        client = MagicMock()
        client.post = AsyncMock(
            return_value={"success": True, "data": {"list": [], "total": total}}
        )
        with pytest.raises(FusionSolarException, match="Invalid station count"):
            await get_station_list(client)

    @pytest.mark.asyncio
    async def test_station_pages_share_query_time_and_preserve_order(self):
        stations = [{"dn": f"NE={i}"} for i in range(102)]
        client = MagicMock()
        client.post = AsyncMock(
            side_effect=[
                {"success": True, "data": {"list": stations[:100], "total": "102"}},
                {"code": 0, "data": {"list": stations[99:], "total": 102}},
            ]
        )

        assert await get_station_list(client) == stations
        first, second = [call.kwargs["json"] for call in client.post.await_args_list]
        assert first["curPage"] == 1
        assert second == {**first, "curPage": 2}

    @pytest.mark.asyncio
    async def test_station_list_respects_smaller_server_page_size(self):
        client = MagicMock()
        client.post = AsyncMock(
            side_effect=[
                {"success": True, "data": {"list": [{"dn": "A"}], "total": 2}},
                {"success": True, "data": {"list": [{"dn": "B"}]}},
            ]
        )
        assert await get_station_list(client) == [{"dn": "A"}, {"dn": "B"}]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "last",
        [
            {"success": False},
            {"success": True, "data": None},
            {"success": True, "data": {"list": []}},
            {"success": True, "data": {"list": [{"dn": "A"}]}},
        ],
    )
    async def test_incomplete_station_list_does_not_hide_plants(self, last):
        client = MagicMock()
        client.post = AsyncMock(
            side_effect=[
                {"success": True, "data": {"list": [{"dn": "A"}], "total": 2}},
                last,
            ]
        )
        with pytest.raises(FusionSolarException):
            await get_station_list(client)
        assert client.post.await_count == 2

    @pytest.mark.asyncio
    async def test_get_station_list_failure_raises(self):
        client = MagicMock()
        client.post = AsyncMock(return_value={"success": False, "code": -1})

        with pytest.raises(FusionSolarException):
            await get_station_list(client)

    @pytest.mark.asyncio
    async def test_get_devices_for_plant_success(self):
        client = MagicMock()
        client.get = AsyncMock(return_value=load_fixture("device_list.json"))

        devices = await get_devices_for_plant(client, "NE=11111111")
        assert len(devices) == 3
        inverter = devices[0]
        assert inverter["type"] == "Inverter"
        assert inverter["deviceDn"] == "NE=1001"
        assert inverter["name"] == "SUN2000-5KTL-M1"
        assert inverter["device_id"] == "INV123456789"
        assert inverter["model"] == "SUN2000-5KTL-M1"
        assert inverter["sw_version"] == "V100R001C00SPC140"
        assert inverter["sn"] == "INV123456789"

    @pytest.mark.asyncio
    async def test_get_devices_for_plant_failure_raises(self):
        client = MagicMock()
        client.get = AsyncMock(return_value=None)

        with pytest.raises(FusionSolarException):
            await get_devices_for_plant(client, "NE=11111111")

    @pytest.mark.asyncio
    async def test_get_devices_for_plant_fetches_children_when_has_child(self):
        client = MagicMock()
        client.get = AsyncMock()
        parent_resp = {
            "code": 0,
            "data": [
                {
                    "dn": "NE=138957388",
                    "name": "Inverter-1",
                    "mocTypeName": "Inverter",
                    "hasChild": True,
                    "paramValues": {"50012": "HV2030110926"},
                }
            ],
        }
        children_resp = {
            "code": 0,
            "data": [
                {
                    "dn": "NE=400110864",
                    "name": "Meter-1",
                    "mocTypeName": "Power Sensor",
                    "hasChild": False,
                    "paramValues": {},
                }
            ],
        }
        client.get.side_effect = [parent_resp, children_resp]

        devices = await get_devices_for_plant(client, "NE=138957386")
        assert len(devices) == 2
        assert devices[0]["deviceDn"] == "NE=138957388"
        assert devices[1]["deviceDn"] == "NE=400110864"
        assert devices[1]["type"] == "Power Sensor"
        assert devices[1]["name"] == "Meter-1"

    @pytest.mark.asyncio
    async def test_get_plant_data_with_meter_and_energy_flow(self):
        client = MagicMock()
        client.get = AsyncMock()
        kpi_raw = load_fixture("plant_kpi.json")
        energy_raw = load_fixture("plant_energy_balance.json")
        flow_raw = load_fixture("plant_energy_flow.json")
        lifetime_raw = {
            "success": True,
            "data": {
                "existMeter": True,
                "totalProductPower": "8742.77",
                "totalSelfUsePower": "8742.77",
                "totalOnGridPower": "0.00",
                "totalBuyPower": "10957.23",
                "totalUsePower": "19556.61",
                "selfProvide": "8599.38",
                "totalGeneratorPower": "--",
                "totalBusinessGeneratorPower": "--",
                "onGridPowerRatio": "0.00",
                "selfUsePowerRatioByProduct": "100.00",
                "buyPowerRatio": "56.03",
                "selfUsePowerRatioByUse": "43.97",
                "generatorEnergyRatioByUse": "--",
                "businessGeneratorEnergyRatioByUse": "--",
            },
        }
        empty_dim = {"success": True, "data": {}}

        client.get.side_effect = [
            kpi_raw,
            energy_raw,
            flow_raw,
            empty_dim,  # timeDim=3
            empty_dim,  # timeDim=4
            empty_dim,  # timeDim=5
            lifetime_raw,  # timeDim=6
        ]

        plant_data = await get_plant_data(client, "NE=11111111", "My Plant")
        values = plant_data["values"]

        assert plant_data["device_type"] == "plant"
        assert plant_data["currency"] == 4
        assert values["dailyIncome"] == 3.85
        assert values["dayPower"] == 15.4
        assert values["flow_grid_power"] == 1.2
        assert values["flow_battery_power"] == -1.5
        assert values["totalSelfUseEnergy"] == 8.2
        assert values["totalFeedInEnergy"] == 7.2
        assert values["lifetime_production_energy"] == 8742.77
        assert values["lifetime_grid_import_energy"] == 10957.23
        assert values["lifetime_self_consumption_ratio"] == 43.97
        assert "lifetime_generator_energy" not in values

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "payload",
        [
            None,
            {"flow": None},
            {"flow": {"nodes": None, "links": None}},
            {"flow": {"nodes": [None, {"name": "neteco.pvms.devTypeLangKey.meter"}]}},
        ],
    )
    async def test_incomplete_flow_keeps_kpis_and_energy(self, payload):
        client = MagicMock()
        client.get = AsyncMock(
            side_effect=[
                load_fixture("plant_kpi.json"),
                load_fixture("plant_energy_balance.json"),
                {"success": True, "data": payload},
            ]
            + [{"success": True, "data": {}}] * 4
        )
        values = (await get_plant_data(client, "NE=11111111", "Home"))["values"]
        assert values["dayPower"] == 15.4
        assert values["totalFeedInEnergy"] == 7.2
        assert "flow_grid_power" not in values

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("meter", "raw", "export", "expected"),
        [
            (False, "--", True, None),
            (False, "n/a", False, None),
            (False, "NaN", True, None),
            (False, True, False, None),
            (False, {}, True, None),
            (False, 0, True, 0),
            (False, "1.5", True, -1.5),
            (False, "1.5", False, 1.5),
            (True, None, True, None),
            (True, "1.5 kW", True, -1.5),
            (True, "0.0001 kW", False, 0),
            (True, "inf kW", False, None),
        ],
    )
    async def test_grid_flow_readings(self, meter, raw, export, expected):
        response = load_fixture("plant_energy_flow.json")
        flow = response["data"]["flow"]
        link = flow["links"][0]
        if meter:
            link["description"] = {"value": raw} if raw is not None else None
        else:
            flow["nodes"].pop(1)
            flow["nodes"][0]["value"] = raw
            link["toNode"] = "inv_1"
        if export:
            link["fromNode"], link["toNode"] = link["toNode"], link["fromNode"]
        client = MagicMock()
        client.get = AsyncMock(
            side_effect=[
                load_fixture("plant_kpi.json"),
                load_fixture("plant_energy_balance.json"),
                response,
            ]
            + [{"success": True, "data": {}}] * 4
        )
        values = (await get_plant_data(client, "NE=11111111", "Home"))["values"]
        assert values["dayPower"] == 15.4
        assert values["flow_load_power"] == 3.5
        if expected is None:
            assert "flow_grid_power" not in values
        else:
            assert values["flow_grid_power"] == expected

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("overrides", "flow_power", "expected"),
        [
            ({"chargePower": [0, None]}, "2.5", 2.5),
            ({"dischargePower": [3, None]}, None, None),
            ({"chargePower": None}, "2.5", 2.5),
            ({"dischargePower": None}, None, None),
            ({"xAxis": None}, "2.5", 2.5),
            ({"chargePower": [0, "--"], "dischargePower": [3, "--"]}, "2.5", 3),
            ({"chargePower": [0, 5], "dischargePower": [0, 0]}, "2.5", -5),
            ({"chargePower": [0, 1], "dischargePower": [0, 3]}, "2.5", 2),
            ({"chargePower": "12"}, "2.5", 2.5),
            ({"dischargePower": 12}, "2.5", 2.5),
            ({"chargePower": [4.1], "dischargePower": [0, 3]}, "2.5", -4.1),
            ({"chargePower": [0, "nan"]}, "2.5", 2.5),
            ({"chargePower": [0, True]}, "2.5", 2.5),
            ({"dischargePower": [0, -1]}, "2.5", 2.5),
            ({"chargePower": [0, 0], "dischargePower": [3, 0]}, "2.5", 0),
        ],
    )
    async def test_plant_battery_power_fallback(self, overrides, flow_power, expected):
        energy = load_fixture("plant_energy_balance.json")
        energy["data"].update(
            xAxis=["10:00", "10:05"], chargePower=[0, 1], dischargePower=[3, 2]
        )
        energy["data"].update(overrides)
        flow = load_fixture("plant_energy_flow.json")
        if flow_power is not None:
            flow["data"]["flow"]["nodes"].append(
                {
                    "name": "neteco.pvms.devTypeLangKey.energy_store",
                    "id": "bat",
                    "value": flow_power,
                }
            )
            flow["data"]["flow"]["links"].append(
                {"fromNode": "bat", "toNode": "inv_1", "flowing": "FORWARD"}
            )
        client = MagicMock()
        client.get = AsyncMock(
            side_effect=[load_fixture("plant_kpi.json"), energy, flow]
            + [{"success": True, "data": {}}] * 4
        )

        plant = await get_plant_data(client, "NE=11111111", "My Plant")
        values = plant["values"]

        assert values["dayPower"] == 15.4
        assert values["flow_grid_power"] == 1.2
        if expected is None:
            assert "flow_battery_power" not in values
        else:
            assert values["flow_battery_power"] == expected

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("power", "directions", "expected"),
        [
            ("4.1", ["in"], -4.1),
            ("4.1", ["out"], 4.1),
            ("-4.1", ["in"], -4.1),
            ("-4.1", ["out"], 4.1),
            ("0", [], 0.0),
            ("4.1", [], None),
            ("4.1", ["in", "out"], None),
            ("4.1", ["inactive"], None),
            ("--", ["in"], None),
            ("inf", ["out"], None),
            (True, ["out"], None),
        ],
    )
    async def test_battery_flow_direction(self, power, directions, expected):
        """Use only the battery's own active links when balance data is absent."""
        flow = load_fixture("plant_energy_flow.json")
        graph = flow["data"]["flow"]
        graph["nodes"].append(
            {
                "name": "neteco.pvms.devTypeLangKey.energy_store",
                "id": "bat",
                "value": power,
            }
        )
        for direction in directions:
            graph["links"].append(
                {
                    "fromNode": "bat" if direction == "out" else "inv_1",
                    "toNode": "inv_1" if direction == "out" else "bat",
                    "flowing": "NONE" if direction == "inactive" else "FORWARD",
                }
            )
        energy = load_fixture("plant_energy_balance.json")
        energy["data"]["xAxis"] = []
        client = MagicMock()
        client.get = AsyncMock(
            side_effect=[load_fixture("plant_kpi.json"), energy, flow]
            + [{"success": True, "data": {}}] * 4
        )
        values = (await get_plant_data(client, "NE=11111111", "Home"))["values"]
        assert values["flow_grid_power"] == 1.2
        assert values["totalConsumptionEnergy"] == 11.7
        if expected is None:
            assert "flow_battery_power" not in values
        else:
            assert values["flow_battery_power"] == expected

    @pytest.mark.asyncio
    async def test_get_plant_data_without_meter_drops_meter_keys(self):
        client = MagicMock()
        client.get = AsyncMock()
        kpi_raw = load_fixture("plant_kpi.json")
        energy_raw = load_fixture("plant_energy_balance.json")
        energy_raw["data"]["existMeter"] = False
        flow_raw = {"data": {"nodes": [], "links": []}}
        empty_dim = {"success": True, "data": {"existMeter": False}}

        client.get.side_effect = [
            kpi_raw,
            energy_raw,
            flow_raw,
            empty_dim,
            empty_dim,
            empty_dim,
            empty_dim,
        ]

        plant_data = await get_plant_data(client, "NE=11111111", "My Plant")
        values = plant_data["values"]

        assert "totalGridImportEnergy" not in values
        assert "totalConsumptionEnergy" not in values
        assert "pvSelfConsumptionEnergy" not in values
        assert "gridImportRatio" not in values


class TestBatteryEndpoint:
    """Test battery endpoint normalization."""

    @pytest.mark.asyncio
    async def test_get_battery_data_success(self):
        client = MagicMock()
        client.get = AsyncMock()
        realtime_raw = load_fixture("battery_realtime.json")
        client.get.side_effect = [
            realtime_raw,  # get_battery_status
            {"data": []},  # module 1 stats
            {"data": []},  # module 2 stats
            {"data": []},  # module 3 stats
            {"data": []},  # module 4 stats
        ]

        data = await get_battery_data(client, "NE=1002", "Battery 1", "BAT987")
        assert data["device_type"] == "battery"
        assert data["device_id"] == "BAT987"
        assert data["values"]["47081"] == 78.5  # SOC
        assert data["values"]["47082"] == 2.4  # Power
        assert data["values"]["47000"] == "Running"


class TestPowerSensorEndpoint:
    """Test power sensor normalization."""

    def test_normalize_power_sensor_values(self):
        raw = load_fixture("power_sensor_realtime.json")
        values = normalize_power_sensor_values(raw)

        assert values["meter_status"] == "Normal"
        assert values["active_power"] == 1.25
        assert values["reactive_power"] == 0.15
        assert values["power_factor"] == "0.98"
        assert values["grid_frequency"] == 50.00
        assert values["positive_active_energy"] == 1520.4
        assert values["negative_active_energy"] == 890.2
        assert values["phase_a_voltage"] == 231.2
        assert values["phase_a_current"] == 5.41

    @pytest.mark.asyncio
    async def test_get_power_sensor_data(self):
        client = MagicMock()
        client.get = AsyncMock(return_value=load_fixture("power_sensor_realtime.json"))

        data = await get_power_sensor_data(client, "NE=1003", "Meter 1", "MET555")
        assert data["device_type"] == "power_sensor"
        assert data["values"]["active_power"] == 1.25


class TestBackupBoxAndCarChargerEndpoints:
    """Test backup box and car charger value normalizers."""

    def test_normalize_backup_box_values(self):
        raw = {
            "data": [
                {
                    "signals": [
                        {"id": 10001, "name": "Status", "value": "Normal"},
                        {"id": 10007, "name": "Grid A", "value": "230.1", "unit": "V"},
                        {"id": 10061, "name": "Temp", "value": "35.5", "unit": "°C"},
                    ]
                }
            ]
        }
        values = normalize_backup_box_values(raw)
        assert values["status"] == "Normal"
        assert values["grid_a_phase_voltage"] == 230.1
        assert values["internal_ambient_temperature"] == 35.5

    def test_normalize_car_charger_values(self):
        raw_data = {
            "conn_1": [
                {"id": 10004, "value": "Charging"},
                {"id": 10013, "value": "7.4", "unit": "kW"},
                {"id": 10035, "value": "18.5", "unit": "kWh"},
            ]
        }
        id_map = {"dn_id_1": "conn_1", "dn_id_2": "dev_1"}
        values = normalize_car_charger_values(raw_data, id_map)
        assert values["status"] == "Charging"
        assert values["output_power"] == 7.4
        assert values["energy_charged"] == 18.5

    @pytest.mark.parametrize("extra_first", [True, False])
    def test_car_charger_ignores_unrelated_groups(self, extra_first):
        requested = {
            "11": [
                {"id": 10004, "realValue": "PV Power Charging"},
                {"id": 10013, "value": "7.4"},
                {"id": 10001, "value": "1"},
            ],
            "22": [{"id": 10001, "value": "FW-A"}],
        }
        extra = {
            "33": [
                {"id": 10004, "realValue": "Idle"},
                {"id": 10013, "value": "0"},
                {"id": 10001, "value": "FW-B"},
                {"id": 455770003, "value": "unrelated-serial"},
            ]
        }
        raw_data = extra | requested if extra_first else requested | extra

        assert normalize_car_charger_values(
            raw_data, {"dn_id_1": 11, "dn_id_2": 22}
        ) == {
            "status": "PV Power Charging",
            "output_power": 7.4,
            "connector_number": 1,
            "fw_version": "FW-A",
        }

    def test_car_charger_fallback_without_matching_groups(self):
        raw_data = {"other": [{"id": 10013, "value": "7.4"}]}
        assert normalize_car_charger_values(
            raw_data, {"dn_id_1": "conn_1", "dn_id_2": "dev_1"}
        ) == {"output_power": 7.4}

    def test_car_charger_partial_response_does_not_invent_device_identity(self):
        raw_data = {
            11: [{"id": 10004, "value": "Charging"}],
            33: [{"id": 455770003, "value": "unrelated-serial"}],
        }
        assert normalize_car_charger_values(
            raw_data, {"dn_id_1": "11", "dn_id_2": "22"}
        ) == {"status": "Charging"}

    @pytest.mark.parametrize("known_id", ["dn_id_1", "dn_id_2"])
    def test_car_charger_missing_id_is_not_a_group(self, known_id):
        raw_data = {
            "11": [],
            "None": [
                {"id": 455770003, "value": "unrelated-serial"},
                {"id": 10004, "value": "Idle"},
            ],
        }
        assert normalize_car_charger_values(raw_data, {known_id: 11}) == {}

    @pytest.mark.parametrize(
        "connector, device", [({}, {"dnId": 22}), ({"elementId": 11}, {})]
    )
    @pytest.mark.asyncio
    async def test_car_charger_requires_both_ids(self, connector, device):
        client = MagicMock()
        client.post = AsyncMock(return_value={"childList": [connector]})
        client.get = AsyncMock(return_value={"data": {"mo": device}})

        result = await get_car_charger_data(client, "dn", "Charger", "original")

        client.post.assert_awaited_once()
        assert result["device_id"] == "original"
        assert result["values"] == {}

    @pytest.mark.asyncio
    async def test_car_charger_uses_only_requested_serial_number(self):
        client = MagicMock()
        client.post = AsyncMock(
            side_effect=[
                {"childList": [{"elementId": 11}]},
                {
                    "22": [{"id": 455770003, "value": "expected-serial"}],
                    "33": [{"id": 455770003, "value": "unrelated-serial"}],
                },
            ]
        )
        client.get = AsyncMock(return_value={"data": {"mo": {"dnId": 22}}})

        result = await get_car_charger_data(client, "dn", "Charger", "original")

        assert client.post.await_args.kwargs["json"]["conditions"] == [
            {"dnId": "11", "queryAll": True},
            {"dnId": "22", "queryAll": True},
        ]
        assert result["device_id"] == "expected-serial"
