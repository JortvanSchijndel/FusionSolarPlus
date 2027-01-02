"""Wallbox control, run through Home Assistant against a simulated portal.

Request and reply shapes follow recordings of the FusionSolar app. IDs are made up.
"""

import datetime as dt
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints import (
    charger_control as api,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints.charger_statistics import (
    ChargerStatistics,
    summarize_records,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.exceptions import (
    AuthenticationException,
    FusionSolarException,
    PermissionDeniedException,
)
from custom_components.fusionsolarplus.charger_entities import (
    NO_CHOICE,
    next_departure,
    power_range,
)
from custom_components.fusionsolarplus.const import DOMAIN
from custom_components.fusionsolarplus.coordinator import localize_departure

CHARGER, CONNECTOR = "1001", "2002"
PKG = "custom_components.fusionsolarplus"
OLD_RIDE = 1798794017  # 01.01.2027 10:00:17 CET
RIDE = 1798869600  # 02.01.2027 07:00 CET


# As sent by the app. Reading returns the one-time window in milliseconds.
ONCE = {
    "isNotify": False,
    "maxChargePower": 11,
    "chargeMode": 0,
    "isRepeat": False,
    "isValid": True,
    "repeatPeriod": 0,
    "startTime": "1798891200",
    "stopTime": "1798895700",
}
WEEKLY = {
    "isNotify": False,
    "maxChargePower": 9,
    "chargeMode": 1,
    "isRepeat": True,
    "isValid": True,
    "repeatPeriod": 62,
    "startTime": "00:00",
    "stopTime": "04:30",
}


def record(start, stop, energy, mode):
    return {
        "startTime": str(start),
        "stopTime": str(stop),
        "totalPower": energy,
        "chargeMode": mode,
    }


class Cloud:
    """The part of the portal the wallbox uses."""

    def __init__(self):
        self.signals = {20002: "0", 20005: "1", 538976529: "0"}
        self.charger_signals = {
            20001: {"value": "11.0", "ranges": [{"maxValue": 11.0, "minValue": 4.1}]}
        }
        self.status = 1
        self.trip = {"chargingEnergy": 40.0, "nextTripTime": OLD_RIDE}
        self.writes = []
        self.ignore_writes = False
        self.auth_errors = 0
        self.control_down = False
        self.no_permission = False
        self.ride_statuses = []  # reported one after another once a ride is set
        self.ride_set = False
        self.switch_on = 0
        self.plans = [
            {
                **ONCE,
                "startTime": ONCE["startTime"] + "000",
                "stopTime": ONCE["stopTime"] + "000",
                "maxChargePower": 11.0,
            },
            {**WEEKLY, "maxChargePower": 9.0},
        ]
        self.lose_plans = 0
        self.reject = None
        self.records = [
            record(1798837816, 1798837840, 0.0, 2),  # cancelled ride
            record(1798802313, 1798829769, 1.42, 1),
            record(1798780836, 1798794042, 37.535, 2),
            record(1798289100, 1798296180, 20.439, 0),  # December
        ]
        self.today = "39.003"
        self.history_calls = 0

    async def request(self, method, path, **kw):
        body = kw.get("json") or {}
        if path.endswith("organization/v1/tree"):
            return {"childList": [{"elementId": CONNECTOR, "elementDn": "NE=2"}]}
        if path.endswith("mo-details"):
            return {"data": {"mo": {"dnId": int(CHARGER)}}}
        if path.endswith("get-realtime-info"):
            return {CONNECTOR: [{"id": 10013, "value": "0"}]}
        if path.endswith("smart-load-realtime"):
            assert kw["params"] == {"deviceDn": "NE=1"}
            data = {"todayElectricQuantity": self.today, "currentPower": "0.000"}
            return {"code": 0, "description": "SUCCESS", "data": data}
        if path.endswith("list-charge-record"):
            self.history_calls += 1
            assert body["timeZoneId"] == "Europe/Berlin"
            first = (body["pageNo"] - 1) * body["pageSize"]
            rows = self.records[first : first + body["pageSize"]]
            return {"code": 0, "data": {"records": rows, "total": len(self.records)}}
        if self.control_down:
            raise AuthenticationException("HTTP error 401")
        if path.endswith("get-config-info"):
            owners = {CONNECTOR: self.signals, CHARGER: self.charger_signals}
            return {
                str(c["dnId"]): [
                    {"id": s, **owners[str(c["dnId"])][s]}
                    if isinstance(owners[str(c["dnId"])][s], dict)
                    else {"id": s, "value": owners[str(c["dnId"])][s]}
                    for s in c["signals"]
                    if s in owners[str(c["dnId"])]
                ]
                for c in body["conditions"]
            }
        if path.endswith("charge-status"):
            assert str(body["dnId"]) == CHARGER
            if self.ride_set and self.ride_statuses:
                self.status = self.ride_statuses.pop(0)
            return {"chargeStatus": self.status}
        if self.no_permission and ("next-trip" in path or "start-charge" in path):
            raise PermissionDeniedException("no permission")
        if path.endswith("next-trip") and method == "GET":
            assert kw["params"] == {"dnId": CHARGER}
            return {"code": "0", "data": {**self.trip, "isSupportNextTrip": True}}

        if path.endswith("query-plan"):
            reply = {"isSupportMaxPower": True, "plans": self.plans}
            return {**reply, "switchOn": self.switch_on} if self.plans else reply

        if self.auth_errors:
            self.auth_errors -= 1
            raise AuthenticationException("HTTP error 401")
        if self.reject and path.endswith("config-plan"):
            raise FusionSolarException(self.reject)
        self.writes.append((path, kw.get("json"), kw.get("data")))
        if self.ignore_writes:
            return b""
        if path.endswith("set-config-info"):
            assert body["dnId"] == CONNECTOR
            for change in body["changeValues"]:
                self.signals[change["id"]] = change["value"]
            return b""
        if path.endswith("start-charge"):
            self.status = 8
            return b""
        if path.endswith("config-plan"):
            self.switch_on = int(body["switchOn"])
            self.plans = [
                p
                if p["isRepeat"]
                else {
                    **p,
                    "startTime": p["startTime"] + "000",
                    "stopTime": p["stopTime"] + "000",
                }
                for p in body["plans"]
            ]
            if self.lose_plans:
                self.lose_plans -= 1
                self.plans = self.plans[:1]
            return b""
        if path.endswith("confirm-auth"):
            assert self.switch_on
            self.status = 10
            return b""
        if path.endswith("stop-charge"):
            self.status = 1
            return b""
        if path.endswith("next-trip"):
            form = kw["data"]
            self.trip = {
                "chargingEnergy": float(form["chargingEnergy"]),
                "nextTripTime": int(form["nextTripTime"]),
            }
            self.ride_set = True
            if not self.ride_statuses:
                self.status = 10
            return {
                "code": "0",
                "data": 0,
                "description": '{"exceptionId":"dphomemgrservice.charge.0001"}',
            }
        raise AssertionError(path)


@pytest.fixture
async def cloud(hass, freezer):
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to("2027-01-01 20:11:00+00:00")
    cloud = Cloud()
    client = f"{PKG}.coordinator"
    with (
        patch(
            f"{PKG}.api.fusionsolar_web.http_client.FusionSolarHttpClient.request",
            side_effect=cloud.request,
        ),
        patch(f"{PKG}.FusionSolarAuth") as auth,
        patch(
            f"{client}.get_devices_for_plant",
            AsyncMock(
                return_value=[
                    {"deviceDn": "NE=1", "type": "charger", "name": "Wallbox"}
                ]
            ),
        ),
        patch(
            f"{client}.get_plant_data",
            AsyncMock(return_value={"device_type": "plant", "values": {}}),
        ),
        patch(f"{PKG}.charger_entities.CONFIRM_PAUSE", 0),
        patch(f"{PKG}.charger_entities.FOLLOW_PAUSE", 0),
        patch.object(api, "PLAN_PAUSE", 0),
    ):
        auth.return_value.is_session_active = AsyncMock(return_value=True)
        auth.return_value.keep_alive = AsyncMock()
        auth.return_value.login = AsyncMock()
        entry = MockConfigEntry(
            domain=DOMAIN,
            version=1,
            data={
                "login_type": "credentials",
                "username": "someone",
                "password": "x",
                "subdomain": "uni004eu5",
                "plant_id": "NE=0",
                "entity_mode": "simple",
                "wallbox_control": True,
            },
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        cloud.entry = entry
        yield cloud
        await hass.config_entries.async_unload(entry.entry_id)


def eid(platform, name):
    return f"{platform}.fsp_ne_1_{name}"


async def call(hass, domain, service, entity, **data):
    await hass.services.async_call(
        domain, service, {"entity_id": entity, **data}, blocking=True
    )


async def test_entities_exist_without_installer_access(hass, cloud):
    state = lambda p, n: hass.states.get(eid(p, n)).state
    assert state("switch", "charging") == "off"
    assert state("switch", "pv_surplus_charging") == "off"
    assert state("switch", "dynamic_charging_power") == "off"
    assert state("select", "cable_lock") == "While charging"
    assert state("time", "next_ride_departure") == "10:00:00"
    assert state("number", "next_ride_energy_target") == "40.0"
    assert state("sensor", "charge_status") == "Standby"
    assert state("sensor", "next_ride") == "2027-01-01T09:00:17+00:00"
    assert cloud.writes == []


async def test_pv_surplus_switch_sends_the_recorded_request(hass, cloud):
    entity = eid("switch", "pv_surplus_charging")
    await call(hass, "switch", "turn_on", entity)
    assert hass.states.get(entity).state == "on"
    await call(hass, "switch", "turn_off", entity)
    assert hass.states.get(entity).state == "off"
    assert [w[1] for w in cloud.writes] == [
        {"changeValues": [{"id": 20002, "value": v}], "dnId": CONNECTOR}
        for v in ("1", "0")
    ]


async def test_charging_switch(hass, cloud):
    entity = eid("switch", "charging")
    await call(hass, "switch", "turn_on", entity)
    assert hass.states.get(entity).state == "on"
    assert hass.states.get(entity).attributes["charge_status"] == "Charging starting"
    await call(hass, "switch", "turn_on", entity)  # already on, sends nothing
    await call(hass, "switch", "turn_off", entity)
    assert hass.states.get(entity).state == "off"
    assert [w[0].rsplit("/", 1)[1] for w in cloud.writes] == [
        "start-charge",
        "stop-charge",
    ]
    cloud.status = 0
    await cloud.entry.runtime_data.async_refresh()
    with pytest.raises(ServiceValidationError, match="No vehicle"):
        await call(hass, "switch", "turn_on", entity)
    assert len(cloud.writes) == 2


async def test_next_ride_inputs_are_sent_by_the_button(hass, cloud):
    await call(
        hass, "time", "set_value", eid("time", "next_ride_departure"), time="07:00:00"
    )
    await call(
        hass, "number", "set_value", eid("number", "next_ride_energy_target"), value=40
    )
    assert cloud.writes == []
    # A poll must not overwrite what was typed in.
    await cloud.entry.runtime_data.async_refresh()
    assert hass.states.get(eid("time", "next_ride_departure")).state == "07:00:00"

    await call(hass, "button", "press", eid("button", "set_next_ride"))
    path, json_body, form = cloud.writes[0]
    assert path == "/rest/neteco/web/homemgr/v1/charger/plan/next-trip"
    assert json_body is None
    assert form == {
        "accountId": "someone",
        "chargingEnergy": "40.0",
        "dnId": CHARGER,
        "nextTripTime": str(RIDE),
    }
    assert hass.states.get(eid("switch", "charging")).state == "on"
    assert hass.states.get(eid("sensor", "next_ride")).state.startswith("2027-01-02T06")


async def test_ride_changed_in_the_app_updates_the_inputs(hass, cloud):
    cloud.trip = {"chargingEnergy": 12.0, "nextTripTime": RIDE + 4500}
    await cloud.entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(eid("time", "next_ride_departure")).state == "08:15:00"
    assert hass.states.get(eid("number", "next_ride_energy_target")).state == "12.0"


async def test_next_ride_action(hass, cloud):
    device = dr.async_get(hass).async_get_device({(DOMAIN, "NE=1")})
    data = {"device_id": device.id, "departure": "07:00:00", "energy_kwh": 40}
    await hass.services.async_call(DOMAIN, "set_next_ride", data, blocking=True)
    assert cloud.writes[0][2]["nextTripTime"] == str(RIDE)
    with pytest.raises(ServiceValidationError, match="future"):
        await hass.services.async_call(
            DOMAIN, "set_next_ride", {**data, "date": "2026-12-31"}, blocking=True
        )
    assert len(cloud.writes) == 1


async def test_unconfirmed_write_is_an_error(hass, cloud):
    cloud.ignore_writes = True
    entity = eid("switch", "pv_surplus_charging")
    with pytest.raises(HomeAssistantError, match="not confirmed"):
        await call(hass, "switch", "turn_on", entity)
    assert hass.states.get(entity).state == "off"
    assert len(cloud.writes) == 1


async def test_expired_session_is_retried_once(hass, cloud):
    cloud.auth_errors = 1
    await call(hass, "switch", "turn_on", eid("switch", "pv_surplus_charging"))
    assert len(cloud.writes) == 1
    cloud.auth_errors = 2
    with pytest.raises(HomeAssistantError, match="rejected the session"):
        await call(hass, "switch", "turn_off", eid("switch", "pv_surplus_charging"))


async def test_missing_control_access_keeps_telemetry(hass, cloud):
    cloud.control_down = True
    await cloud.entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(eid("sensor", "output_power")).state == "0.0"
    assert hass.states.get(eid("switch", "charging")).state == "unavailable"
    cloud.entry.runtime_data.auth.login.assert_not_awaited()


def _track_switch(hass):
    states = []

    @callback
    def record(event):
        new = event.data["new_state"]
        states.append((new.state, new.attributes.get("charge_status")))

    async_track_state_change_event(hass, eid("switch", "charging"), record)
    return states


async def test_ride_turns_the_switch_on_before_the_wallbox_reports_it(hass, cloud):
    """The status lags behind: standby, standby, starting, waiting."""
    cloud.ride_statuses = [1, 1, 8, 10]
    seen = _track_switch(hass)
    await call(
        hass, "time", "set_value", eid("time", "next_ride_departure"), time="07:00:00"
    )
    await call(hass, "button", "press", eid("button", "set_next_ride"))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert seen[0] == ("on", "Standby")
    assert seen[-1] == ("on", "Waiting for PV power or plan")
    assert all(state == "on" for state, _ in seen)
    assert cloud.entry.runtime_data.charging_expected == {}


async def test_switch_falls_back_if_a_ride_never_releases_the_wallbox(hass, cloud):
    cloud.ride_statuses = [1] * 50
    await call(
        hass, "time", "set_value", eid("time", "next_ride_departure"), time="07:00:00"
    )
    await call(hass, "button", "press", eid("button", "set_next_ride"))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(eid("switch", "charging")).state == "off"


async def test_ride_without_a_car_does_not_claim_to_charge(hass, cloud):
    cloud.status = 0
    await cloud.entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    cloud.ride_statuses = [0] * 50
    seen = _track_switch(hass)
    await call(hass, "button", "press", eid("button", "set_next_ride"))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "on" not in [state for state, _ in seen]


async def test_failed_command_resets_the_switch(hass, cloud):
    cloud.ignore_writes = True
    seen = _track_switch(hass)
    with pytest.raises(HomeAssistantError, match="not confirmed"):
        await call(hass, "switch", "turn_on", eid("switch", "charging"))
    await hass.async_block_till_done()
    assert [state for state, _ in seen] == ["on", "off"]


async def test_scheduled_mode_sends_the_recorded_requests(hass, cloud, hass_storage):
    entity = eid("switch", "scheduled_charging")
    assert hass.states.get(entity).state == "off"
    windows = hass.states.get(eid("sensor", "charging_windows"))
    assert windows.state == "2"
    assert windows.attributes["windows"] == [
        {
            "mode": "PV surplus",
            "max_kw": 9.0,
            "start": "01:00",
            "end": "05:30",
            "days": "Mon-Fri",
        },
        {
            "mode": "Normal",
            "max_kw": 11.0,
            "start": "2027-01-02T13:00+01:00",
            "end": "2027-01-02T14:15+01:00",
            "days": "Once",
        },
    ]
    await call(hass, "switch", "turn_on", entity)
    assert hass.states.get(entity).state == "on"
    await call(hass, "switch", "turn_off", entity)
    assert hass.states.get(entity).state == "off"
    assert [w[1] for w in cloud.writes] == [
        {
            "switchOn": on,
            "accountId": "someone",
            "plans": [WEEKLY, ONCE],
            "dnId": int(CHARGER),
        }
        for on in ("1", "0")
    ]
    backups = hass_storage["fusionsolarplus_plan_backup"]["data"]["NE=1"]
    assert [b["on"] for b in backups] == [False, True]
    assert len(backups[0]["plans"]) == 2


async def test_each_window_has_a_readable_sensor(hass, cloud):
    state = lambda n: hass.states.get(eid("sensor", f"charging_window_{n}"))
    assert state(1).state == "Mon-Fri 01:00-05:30, PV surplus, 9 kW"
    assert state(1).attributes["start"] == "01:00"
    assert state(2).state == "02.01.2027 13:00-14:15, Normal, 11 kW"
    assert state(3) is None

    overnight = {
        **cloud.plans[0],
        "startTime": "1798927200000",
        "stopTime": "1798948800000",
        "maxChargePower": 7.4,
    }
    cloud.plans = [*cloud.plans, overnight]
    await cloud.entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    # Another one-time window does not renumber the repeating one.
    assert state(1).state == "Mon-Fri 01:00-05:30, PV surplus, 9 kW"
    assert state(3).state == "02.01.2027 23:00-03.01.2027 05:00, Normal, 7.4 kW"

    cloud.plans = cloud.plans[:1]
    await cloud.entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(eid("sensor", "charging_windows")).state == "1"
    assert state(2) is None


@pytest.mark.parametrize(
    "now, raw, ride, expected",
    [
        ("2027-01-01 21:28", "08:00:00", "2027-01-02 08:00", "09:00:00"),
        ("2027-07-01 10:00", "08:00:00", None, "10:00:00"),
        # Summer time starts between now and the ride.
        ("2027-03-27 20:00", "05:00:00", "2027-03-28 05:00", "07:00:00"),
        ("2027-01-01 21:28", "23:30:00", None, "00:30:00"),
        ("2027-01-01 21:28", "-", None, "-"),
        ("2027-01-01 21:28", None, None, None),
    ],
)
async def test_departure_time_is_local(hass, freezer, now, raw, ride, expected):
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to(f"{now}:00+00:00")
    values = {"departure_time": raw}
    if ride:
        values["next_trip_time"] = dt.datetime.fromisoformat(f"{ride}:00+00:00")
    localize_departure(values)
    assert values["departure_time"] == expected


async def test_charged_energy(hass, cloud, freezer):
    state = lambda n: hass.states.get(eid("sensor", n)).state
    assert float(state("energy_charged_today")) == 39.003
    assert float(state("energy_charged_this_month")) == pytest.approx(38.955)
    # The newest real charge, not the ride that was cancelled.
    assert float(state("last_charge_energy")) == 1.42
    assert state("last_charge_mode") == "PV surplus"
    assert state("last_charge_start") == "2027-01-01T11:18:33+00:00"
    assert state("last_charge_end") == "2027-01-01T18:56:09+00:00"

    await cloud.entry.runtime_data.async_refresh()
    assert cloud.history_calls == 1  # cached

    freezer.move_to("2027-01-02 08:00:00+00:00")
    cloud.today = "0.0"
    await cloud.entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert float(state("energy_charged_today")) == 0


async def test_long_history_is_read_completely(hass):
    cloud = Cloud()
    cloud.records = [record(1798761600 + i, 1798761700 + i, 0.5, 0) for i in range(250)]
    client = MagicMock(post=lambda path, **kw: cloud.request("POST", path, **kw))
    now = dt.datetime(2027, 1, 20, tzinfo=dt.UTC)
    rows = await ChargerStatistics._fetch_records(
        client, CHARGER, now, ZoneInfo("Europe/Berlin")
    )
    assert len(rows) == 250
    values = summarize_records(rows, now, ZoneInfo("Europe/Berlin"))
    assert values["charged_this_month"] == 125


NEW = {**ONCE, "startTime": "1798898400", "stopTime": "1798902000"}


async def _window(hass, service, **data):
    device = dr.async_get(hass).async_get_device({(DOMAIN, "NE=1")})
    await hass.services.async_call(
        DOMAIN, service, {"device_id": device.id, **data}, blocking=True
    )
    await hass.async_block_till_done()


async def test_add_and_delete_a_window_like_the_app(hass, cloud):
    """Recorded: a third window, 02.01. 15:00-16:00, added and deleted again."""
    cloud.switch_on = 1
    await _window(
        hass,
        "add_charging_window",
        start="2027-01-02 15:00:00",
        end="2027-01-02 16:00:00",
    )
    assert cloud.writes[0][1] == {
        "switchOn": "1",
        "accountId": "someone",
        "plans": [WEEKLY, ONCE, NEW],
        "dnId": int(CHARGER),
    }
    third = hass.states.get(eid("sensor", "charging_window_3"))
    assert third.state == "02.01.2027 15:00-16:00, Normal, 11 kW"
    await _window(hass, "delete_charging_window", window=3)
    assert cloud.writes[1][1]["plans"] == [WEEKLY, ONCE]
    assert cloud.writes[1][1]["switchOn"] == "1"


async def test_window_numbers_survive_reordering(hass, cloud):
    before = hass.states.get(eid("sensor", "charging_window_1")).state
    cloud.plans.reverse()
    await cloud.entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(eid("sensor", "charging_window_1")).state == before


async def test_replace_one_time_windows_keeps_weekly_ones(hass, cloud):
    await _window(
        hass,
        "add_charging_window",
        start="2027-01-02 15:00:00",
        end="2027-01-02 16:00:00",
        replace_one_time=True,
    )
    assert cloud.writes[0][1]["plans"] == [WEEKLY, NEW]


async def test_repeating_window_is_stored_in_utc(hass, cloud):
    await _window(
        hass,
        "add_charging_window",
        start="2027-01-02 23:30:00",
        end="2027-01-03 05:00:00",
        repeat="daily",
        mode="pv_surplus",
        power_kw=7.4,
    )
    plan = cloud.writes[0][1]["plans"][-1]
    assert (plan["startTime"], plan["stopTime"]) == ("22:30", "04:00")
    assert (plan["repeatPeriod"], plan["chargeMode"]) == (127, 1)
    assert plan["maxChargePower"] == 7.4


@pytest.mark.parametrize(
    "data, message",
    [
        ({"start": "2027-01-01 15:00", "end": "2027-01-01 16:00"}, "future"),
        ({"start": "2027-01-02 15:00", "end": "2027-01-02 15:00"}, "within 24 h"),
        ({"start": "2027-01-02 14:00", "end": "2027-01-02 16:00"}, "overlaps"),
        (
            {
                "start": "2027-01-04 00:30",
                "end": "2027-01-04 04:00",
                "repeat": "workdays",
            },
            "midnight",
        ),
    ],
)
async def test_bad_windows_are_refused(hass, cloud, data, message):
    with pytest.raises(HomeAssistantError, match=message):
        await _window(hass, "add_charging_window", **data)
    assert cloud.writes == []


async def test_windows_stay_untouched_during_a_ride(hass, cloud):
    await call(hass, "button", "press", eid("button", "set_next_ride"))
    await hass.async_block_till_done(wait_background_tasks=True)
    with pytest.raises(ServiceValidationError, match="Turn Charging off"):
        await _window(hass, "delete_charging_window", window=1)
    assert len(cloud.writes) == 1


async def test_deleting_the_last_window_returns_to_laden(hass, cloud):
    cloud.plans, cloud.switch_on = cloud.plans[:1], 1
    await cloud.entry.runtime_data.async_refresh()
    await _window(hass, "delete_charging_window", window=1)
    assert cloud.writes[0][1]["plans"] == []
    assert cloud.writes[0][1]["switchOn"] == "0"
    with pytest.raises(ServiceValidationError, match="no charging window 1"):
        await _window(hass, "delete_charging_window", window=1)


async def test_window_can_be_added_in_the_gui(hass, cloud):
    state = lambda p, n: hass.states.get(eid(p, n)).state
    assert state("time", "new_charging_window_start") == "02:00:00"
    assert state("number", "new_charging_window_power") == "11.0"
    assert state("select", "new_charging_window_repeat") == "Once"
    start, end = (
        eid("time", "new_charging_window_start"),
        eid("time", "new_charging_window_end"),
    )
    await call(hass, "time", "set_value", start, time="23:00:00")
    await call(hass, "time", "set_value", end, time="05:00:00")
    power = eid("number", "new_charging_window_power")
    await call(hass, "number", "set_value", power, value=7.4)
    assert cloud.writes == []

    add = eid("button", "add_charging_window")
    await call(hass, "button", "press", add)
    await hass.async_block_till_done()
    # It is 21:11, so the window starts today and ends tomorrow.
    window = state("sensor", "charging_window_2")
    assert window == "01.01.2027 23:00-02.01.2027 05:00, Normal, 7.4 kW"

    await call(
        hass,
        "select",
        "select_option",
        eid("select", "new_charging_window_repeat"),
        option="Daily",
    )
    await call(
        hass,
        "select",
        "select_option",
        eid("select", "new_charging_window_mode"),
        option="PV surplus",
    )
    await call(hass, "button", "press", add)
    plan = cloud.writes[-1][1]["plans"][-1]
    assert (plan["startTime"], plan["stopTime"]) == ("22:00", "04:00")
    assert (plan["repeatPeriod"], plan["chargeMode"]) == (127, 1)


async def test_window_power_fits_a_single_phase_wallbox(hass, cloud):
    """An SCharger-7KS-S0 is rated for 7.4 kW and starts at 1.4 kW."""
    power = eid("number", "new_charging_window_power")
    assert hass.states.get(power).attributes["min"] == 4.1
    cloud.charger_signals[20001] = {
        "value": "7.4",
        "ranges": [{"maxValue": 7.4, "minValue": 1.4}],
    }
    await cloud.entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    state = hass.states.get(power)
    assert (state.state, state.attributes["min"], state.attributes["max"]) == (
        "7.4",
        1.4,
        7.4,
    )
    window = {"start": "2027-01-02 15:00", "end": "2027-01-02 16:00"}
    with pytest.raises(ServiceValidationError, match="1.4 to 7.4 kW"):
        await _window(hass, "add_charging_window", **window, power_kw=11)
    assert cloud.writes == []
    await _window(hass, "add_charging_window", **window)
    sent = {p["startTime"]: p["maxChargePower"] for p in cloud.writes[0][1]["plans"]}
    assert sent["1798898400"] == 7.4


@pytest.mark.parametrize(
    "values, expected",
    [
        ({}, (4.1, 22.0)),
        ({"rated_power": 22.0, "dynamic_power_limit": 11.0}, (4.1, 11.0)),
        ({"rated_power": 7.4}, (1.4, 7.4)),
        # Rated for 22 kW, but limited to 11 kW (seen on real hardware).
        (
            {"rated_power": 22.0, "ctl_power_limit": 11.0, "ctl_power_min": 4.1},
            (4.1, 11.0),
        ),
        ({"rated_output_power": 7.4, "dynamic_power_limit": 3.7}, (1.4, 3.7)),
        ({"rated_power": "-", "dynamic_power_limit": None}, (4.1, 22.0)),
    ],
)
def test_power_range(values, expected):
    assert power_range(values) == expected


async def test_window_can_be_switched_off_and_on(hass, cloud):
    weekly, once = (
        eid("switch", "charging_window_1_active"),
        eid("switch", "charging_window_2_active"),
    )
    assert hass.states.get(weekly).state == "on"
    assert hass.states.get(weekly).attributes["window"].startswith("Mon-Fri 01:00")
    await call(hass, "switch", "turn_off", weekly)
    await hass.async_block_till_done()
    assert cloud.writes[0][1]["plans"] == [{**WEEKLY, "isValid": False}, ONCE]
    assert hass.states.get(weekly).state == "off"
    assert hass.states.get(once).state == "on"
    sensor = hass.states.get(eid("sensor", "charging_window_1")).state
    assert sensor == "Mon-Fri 01:00-05:30, PV surplus, 9 kW (disabled)"

    # Without any active window, scheduled charging makes no sense.
    scheduled = eid("switch", "scheduled_charging")
    assert hass.states.get(scheduled).state == "off"
    await call(hass, "switch", "turn_off", once)
    await hass.async_block_till_done()
    assert hass.states.get(scheduled).state == "unavailable"

    await call(hass, "switch", "turn_on", weekly)
    await hass.async_block_till_done()
    assert hass.states.get(weekly).state == "on"
    assert hass.states.get(scheduled).state == "off"
    assert len(cloud.plans) == 2


async def test_window_that_is_over_cannot_be_switched_on(hass, cloud):
    cloud.plans = [
        {
            **cloud.plans[0],
            "startTime": "1798700000000",
            "stopTime": "1798701000000",
            "isValid": False,
        }
    ]
    await cloud.entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError, match="already over"):
        await call(hass, "switch", "turn_on", eid("switch", "charging_window_1_active"))
    assert cloud.writes == []


async def test_entities_of_deleted_windows_disappear(hass, cloud):
    registry = er.async_get(hass)
    saved = cloud.plans
    ids = [
        eid("sensor", "charging_window_2"),
        eid("switch", "charging_window_2_active"),
    ]

    async def poll():
        await cloud.entry.runtime_data.async_refresh()
        await hass.async_block_till_done()

    await _window(hass, "delete_charging_window", window=2)
    for entity in ids:
        assert hass.states.get(entity) is None
        assert registry.async_get(entity) is None
    assert hass.states.get(eid("sensor", "charging_window_1")) is not None
    # The fixed sensor has a similar name and must stay.
    assert hass.states.get(eid("sensor", "charging_windows")).state == "1"

    # A new window brings them back.
    cloud.plans = saved
    await poll()
    for entity in ids:
        assert hass.states.get(entity).state != "unavailable"

    # A failed read is no reason to remove anything.
    cloud.control_down = True
    await poll()
    for entity in ids:
        assert hass.states.get(entity).state == "unavailable"
        assert registry.async_get(entity) is not None
    cloud.control_down = False

    # Deleted in the app while Home Assistant was not running.
    await hass.config_entries.async_unload(cloud.entry.entry_id)
    cloud.plans = []
    await hass.config_entries.async_setup(cloud.entry.entry_id)
    await hass.async_block_till_done()
    for entity in ids:
        assert registry.async_get(entity) is None


async def _configure(hass, entry, **changes):
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    defaults = {"installer": False, "entity_mode": "simple"}
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {**defaults, **changes}
    )
    await hass.async_block_till_done()
    return flow


async def test_control_can_be_turned_off_and_on(hass, cloud):
    registry = er.async_get(hass)
    controls = {"switch", "select", "number", "time", "button"}

    def present():
        return {
            reg.entity_id
            for reg in er.async_entries_for_config_entry(registry, cloud.entry.entry_id)
            if reg.domain in controls
        }

    before = present()
    assert len(before) > 20
    flow = await _configure(hass, cloud.entry, wallbox_control=False)
    assert "wallbox_control" in flow["data_schema"].schema
    assert present() == set()
    assert not [s for s in hass.states.async_all() if s.domain in controls]
    # Reading goes on.
    assert hass.states.get(eid("sensor", "charge_status")).state == "Standby"
    assert hass.states.get(eid("sensor", "charging_windows")).state == "2"

    # The actions are locked as well.
    for service, data in (
        ("set_next_ride", {"departure": "07:00:00", "energy_kwh": 40}),
        ("delete_charging_window", {"window": 1}),
        (
            "add_charging_window",
            {"start": "2027-01-02 15:00", "end": "2027-01-02 16:00"},
        ),
    ):
        with pytest.raises(ServiceValidationError, match="turned off"):
            await _window(hass, service, **data)
    assert cloud.writes == []

    await _configure(hass, cloud.entry, wallbox_control=True)
    assert present() == before


async def test_control_is_off_by_default_and_keeps_entity_ids(hass, cloud):
    """An update must not drop entities before the user has decided."""
    registry = er.async_get(hass)
    entity = registry.async_update_entity(
        eid("switch", "charging"), new_entity_id="switch.my_wallbox"
    ).entity_id
    data = {k: v for k, v in cloud.entry.data.items() if k != "wallbox_control"}
    hass.config_entries.async_update_entry(cloud.entry, data=data)
    await hass.config_entries.async_reload(cloud.entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(entity).state == "unavailable"
    await _configure(hass, cloud.entry, wallbox_control=True)
    assert hass.states.get(entity).state == "off"


async def test_sections_on_the_device_page(hass, cloud):
    registry = er.async_get(hass)
    for platform, name, category in (
        ("switch", "charging_window_1_active", "config"),
        ("switch", "charging_window_2_active", "config"),
        ("time", "next_ride_departure", "config"),
        ("number", "next_ride_energy_target", "config"),
        ("button", "set_next_ride", None),
        ("switch", "charging", None),
    ):
        assert registry.async_get(eid(platform, name)).entity_category == category

    # Installations from before the move are updated when they are loaded again.
    entity = eid("time", "next_ride_departure")
    registry.async_update_entity(entity, entity_category=None)
    await hass.config_entries.async_reload(cloud.entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get(entity).entity_category == "config"


async def test_weekdays_in_the_gui(hass, cloud):
    monday, saturday = (
        eid("switch", "new_charging_window_monday"),
        eid("switch", "new_charging_window_saturday"),
    )
    add, repeat = (
        eid("button", "add_charging_window"),
        eid("select", "new_charging_window_repeat"),
    )
    assert hass.states.get(monday).state == "off"
    assert hass.states.get(repeat).state == "Once"
    assert hass.states.get(repeat).attributes["options"] == [
        "Once",
        "Mon-Fri",
        "Sat-Sun",
        "Daily",
        "Selected days",
    ]
    # Chosen by hand, it stays until another entry is chosen.
    await call(hass, "select", "select_option", repeat, option="Selected days")
    assert hass.states.get(repeat).state == "Selected days"
    with pytest.raises(ServiceValidationError, match="at least one"):
        await call(hass, "button", "press", add)
    await call(hass, "switch", "turn_on", monday)
    assert hass.states.get(repeat).state == "Selected days"

    # The shortcuts set the switches, and the switches set the shortcut.
    await call(hass, "select", "select_option", repeat, option="Mon-Fri")
    assert hass.states.get(monday).state == "on"
    assert hass.states.get(saturday).state == "off"
    await call(hass, "switch", "turn_off", monday)
    assert hass.states.get(repeat).state == "Selected days"
    await call(hass, "switch", "turn_on", monday)
    assert hass.states.get(repeat).state == "Mon-Fri"
    await call(hass, "select", "select_option", repeat, option="Sat-Sun")
    assert hass.states.get(monday).state == "off"
    assert hass.states.get(saturday).state == "on"
    assert hass.states.get(eid("switch", "new_charging_window_sunday")).state == "on"
    await call(hass, "select", "select_option", repeat, option="Once")
    assert hass.states.get(saturday).state == "off"

    await call(hass, "switch", "turn_on", monday)
    await call(hass, "switch", "turn_on", saturday)
    await call(hass, "button", "press", add)
    await hass.async_block_till_done()
    plan = cloud.writes[0][1]["plans"][-1]
    assert (plan["repeatPeriod"], plan["isRepeat"]) == (66, True)
    states = [s.state for s in hass.states.async_all("sensor")]
    assert "Mon, Sat 02:00-05:00, Normal, 11 kW" in states


async def test_weekdays_in_the_action(hass, cloud):
    window = {"start": "2027-01-04 02:00", "end": "2027-01-04 04:00"}
    for data, code in (
        ({"repeat": "workdays"}, 62),
        ({"repeat": "weekend"}, 65),
        ({"repeat": "daily"}, 127),
        ({"days": ["sun"]}, 1),
        ({"days": ["mon", "wed"]}, 10),
    ):
        await _window(hass, "add_charging_window", **window, **data)
        await hass.async_block_till_done()
        codes = [p["repeatPeriod"] for p in cloud.writes[-1][1]["plans"]]
        assert code in codes
    states = [s.state for s in hass.states.async_all("sensor")]
    assert "Sat-Sun 02:00-04:00, Normal, 11 kW" in states


async def test_window_can_be_deleted_in_the_gui(hass, cloud):
    select, button = (
        eid("select", "charging_window_to_delete"),
        eid("button", "delete_charging_window"),
    )
    options = hass.states.get(select).attributes["options"]
    assert options == [
        NO_CHOICE,
        "1: Mon-Fri 01:00-05:30, PV surplus, 9 kW",
        "2: 02.01.2027 13:00-14:15, Normal, 11 kW",
    ]
    assert hass.states.get(button).state == "unavailable"
    assert hass.states.get(select).state == NO_CHOICE
    await call(hass, "select", "select_option", select, option=options[1])
    assert hass.states.get(button).state != "unavailable"
    # The blank entry takes the choice back.
    await call(hass, "select", "select_option", select, option=NO_CHOICE)
    assert hass.states.get(button).state == "unavailable"
    await call(hass, "select", "select_option", select, option=options[1])
    await call(hass, "button", "press", button)
    await hass.async_block_till_done()
    assert cloud.writes[0][1]["plans"] == [ONCE]
    assert hass.states.get(select).state == NO_CHOICE
    assert hass.states.get(button).state == "unavailable"


async def test_deleting_every_window_in_the_gui_cleans_up(hass, cloud):
    select, button = (
        eid("select", "charging_window_to_delete"),
        eid("button", "delete_charging_window"),
    )
    assert hass.states.get(select).name.endswith("Charging Window to Delete")
    for _ in range(2):
        option = hass.states.get(select).attributes["options"][1]
        await call(hass, "select", "select_option", select, option=option)
        await call(hass, "button", "press", button)
        await hass.async_block_till_done()
    assert cloud.plans == []
    left = [
        s.entity_id
        for s in hass.states.async_all()
        if "fsp_ne_1_charging_window_" in s.entity_id or s.entity_id in (select, button)
    ]
    assert left == []
    assert hass.states.get(eid("sensor", "charging_windows")).state == "0"
    assert hass.states.get(eid("button", "add_charging_window")) is not None
    assert hass.states.get(eid("switch", "scheduled_charging")).state == "unavailable"

    await call(hass, "button", "press", eid("button", "add_charging_window"))
    await hass.async_block_till_done()
    assert hass.states.get(eid("switch", "charging_window_1_active")).state == "on"
    assert len(hass.states.get(select).attributes["options"]) == 2
    assert hass.states.get(button).state == "unavailable"


async def test_choice_is_dropped_when_the_window_changes(hass, cloud):
    select = eid("select", "charging_window_to_delete")
    option = hass.states.get(select).attributes["options"][1]
    await call(hass, "select", "select_option", select, option=option)
    cloud.plans = cloud.plans[:1]
    await cloud.entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(select).state == NO_CHOICE
    button = hass.states.get(eid("button", "delete_charging_window"))
    assert button.state == "unavailable"


async def test_charging_switch_arms_the_schedule(hass, cloud):
    await call(hass, "switch", "turn_on", eid("switch", "scheduled_charging"))
    await call(hass, "switch", "turn_on", eid("switch", "charging"))
    assert cloud.writes[-1][0].endswith("auth/confirm-auth")
    assert hass.states.get(eid("switch", "charging")).state == "on"


async def test_mode_change_never_cancels_a_ride(hass, cloud):
    await call(hass, "button", "press", eid("button", "set_next_ride"))
    await hass.async_block_till_done(wait_background_tasks=True)
    with pytest.raises(ServiceValidationError, match="Turn Charging off"):
        await call(hass, "switch", "turn_on", eid("switch", "scheduled_charging"))
    assert len(cloud.writes) == 1


async def test_lost_window_is_restored(hass, cloud):
    cloud.lose_plans = 1
    with pytest.raises(HomeAssistantError, match="were restored"):
        await call(hass, "switch", "turn_on", eid("switch", "scheduled_charging"))
    assert cloud.switch_on == 0
    assert len(cloud.plans) == 2
    assert hass.states.get(eid("switch", "scheduled_charging")).state == "off"


async def test_scheduled_mode_needs_a_window(hass, cloud):
    for plans in (
        [],
        [{**ONCE, "startTime": "1798700000000", "stopTime": "1798701000000"}],
    ):
        cloud.plans = plans
        with pytest.raises(HomeAssistantError, match="no upcoming"):
            await call(hass, "switch", "turn_on", eid("switch", "scheduled_charging"))
    assert cloud.writes == []


async def test_scheduled_switch_is_disabled_without_windows(hass, cloud):
    entity = eid("switch", "scheduled_charging")
    saved = cloud.plans
    ended = {**saved[0], "startTime": "1798700000000", "stopTime": "1798701000000"}

    async def state(plans, on=0):
        cloud.plans, cloud.switch_on = plans, on
        await cloud.entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        return hass.states.get(entity).state

    assert await state([]) == "unavailable"
    assert await state([ended]) == "unavailable"
    assert await state(saved) == "off"
    # Still on after its last window has ended: it must be possible to leave.
    assert await state([ended], on=1) == "on"
    await call(hass, "switch", "turn_off", entity)
    assert cloud.switch_on == 0
    assert hass.states.get(entity).state == "unavailable"


async def test_unreadable_window_is_never_sent(hass, cloud):
    del cloud.plans[0]["isValid"]
    with pytest.raises(HomeAssistantError, match="isValid"):
        await call(hass, "switch", "turn_on", eid("switch", "scheduled_charging"))
    assert cloud.writes == []


async def test_account_without_permission(hass, cloud):
    """Seen with a real account: status and settings work, ride and start do not."""
    cloud.no_permission = True
    await cloud.entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(eid("button", "set_next_ride")).state == "unavailable"
    assert hass.states.get(eid("sensor", "charge_status")).state == "Standby"
    with pytest.raises(HomeAssistantError, match="no permission"):
        await call(hass, "switch", "turn_on", eid("switch", "charging"))
    cloud.entry.runtime_data.auth.login.assert_not_awaited()


async def test_http_client_tells_permission_from_session(mock_client):
    for body, error in (
        (b'{"exceptionId":"dphomemgrservice.common.0006"}', PermissionDeniedException),
        (b'{"exceptionId":"other"}', AuthenticationException),
    ):
        reply = MagicMock(status=401, read=AsyncMock(return_value=body))
        mock_client.session.request = AsyncMock(return_value=reply)
        with pytest.raises(error):
            await mock_client.get("/x")


async def test_departure_across_dst(hass, freezer):
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to("2027-03-27 20:00:00+00:00")  # clocks change that night
    trip = next_departure(dt.time(7, 0))
    assert trip.isoformat() == "2027-03-28T07:00:00+02:00"
    freezer.move_to("2027-07-01 04:59:00+00:00")
    assert next_departure(dt.time(7, 0)).isoformat() == "2027-07-01T07:00:00+02:00"
    freezer.move_to("2027-07-01 05:00:00+00:00")
    assert next_departure(dt.time(7, 0)).isoformat() == "2027-07-02T07:00:00+02:00"


@pytest.mark.parametrize(
    "signal, value", [(20001, "6"), (20002, "2"), (20005, "3"), (20006, "1")]
)
async def test_other_signals_cannot_be_written(signal, value):
    client = AsyncMock()
    with pytest.raises(ValueError):
        await api.write_signal(client, CONNECTOR, signal, value)
    client.post.assert_not_awaited()


@pytest.mark.parametrize(
    "body",
    [{"exceptionId": "x"}, {"code": "5"}, {"success": False}, b"<html>login</html>"],
)
async def test_errors_inside_http_200_are_raised(body):
    client = AsyncMock()
    client.post.return_value = body
    with pytest.raises(FusionSolarException):
        await api.start_charge(client, CHARGER)


async def test_power_limit_is_used_in_simple_mode(hass, cloud):
    """Some wallboxes report 22 kW as rated power although they allow 11 kW."""
    values = cloud.entry.runtime_data.data["NE=1"]["values"]
    values["rated_power"] = values["rated_output_power"] = 22.0
    assert "dynamic_power_limit" not in values
    window = {"start": "2027-01-02 15:00", "end": "2027-01-02 16:00"}
    with pytest.raises(ServiceValidationError, match="4.1 to 11 kW"):
        await _window(hass, "add_charging_window", **window, power_kw=22)
    assert cloud.writes == []


async def test_no_window_without_a_known_power_limit(hass, cloud):
    cloud.charger_signals = {}
    await cloud.entry.runtime_data.async_refresh()
    window = {"start": "2027-01-02 15:00", "end": "2027-01-02 16:00"}
    with pytest.raises(ServiceValidationError, match="not known yet"):
        await _window(hass, "add_charging_window", **window, power_kw=11)
    assert cloud.writes == []


async def test_ride_just_set_in_the_app_is_not_cancelled(hass, cloud):
    """The last poll still says Standby, the portal already knows better."""
    cloud.status = 10
    assert hass.states.get(eid("switch", "charging")).state == "off"
    with pytest.raises(ServiceValidationError, match="Turn Charging off"):
        await call(hass, "switch", "turn_on", eid("switch", "scheduled_charging"))
    assert hass.states.get(eid("switch", "scheduled_charging")).state == "off"
    assert hass.states.get(eid("switch", "charging")).state == "on"
    cloud.entry.runtime_data.data["NE=1"]["values"]["ctl_charge_code"] = 1
    with pytest.raises(ServiceValidationError, match="Turn Charging off"):
        await _window(hass, "delete_charging_window", window=1)
    assert cloud.writes == []


@pytest.mark.parametrize("now", ["2027-01-15 12:00:00", "2027-07-15 12:00:00"])
async def test_default_window_works_for_weekdays_all_year(hass, cloud, freezer, now):
    freezer.move_to(now + "+00:00")
    repeat = eid("select", "new_charging_window_repeat")
    await call(hass, "select", "select_option", repeat, option="Mon-Fri")
    await call(hass, "button", "press", eid("button", "add_charging_window"))
    added = cloud.writes[0][1]["plans"][-1]
    assert (added["isRepeat"], added["repeatPeriod"]) == (True, 62)


async def test_reason_for_a_rejected_window_is_shown(hass, cloud):
    cloud.reject = "HTTP error: 500 (Time span of charge plan is conflicted)"
    with pytest.raises(HomeAssistantError, match="charge plan is conflicted"):
        await _window(
            hass,
            "add_charging_window",
            start="2027-01-02 15:00",
            end="2027-01-02 16:00",
        )
