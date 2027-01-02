"""Wallbox control, run through Home Assistant against a simulated portal.

Request and reply shapes follow recordings of the FusionSolar app. IDs are made up.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.fusionsolarplus.api.fusionsolar_web.endpoints import (
    charger_control as api,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.exceptions import (
    AuthenticationException,
    FusionSolarException,
    PermissionDeniedException,
)
from custom_components.fusionsolarplus.const import DOMAIN

CHARGER, CONNECTOR = "1001", "2002"
PKG = "custom_components.fusionsolarplus"


class Cloud:
    """The part of the portal the wallbox uses."""

    def __init__(self):
        self.signals = {20002: "0", 20005: "1", 538976529: "0"}
        self.status = 1
        self.writes = []
        self.ignore_writes = False
        self.auth_errors = 0
        self.control_down = False
        self.no_permission = False

    async def request(self, method, path, **kw):
        body = kw.get("json") or {}
        if path.endswith("organization/v1/tree"):
            return {"childList": [{"elementId": CONNECTOR, "elementDn": "NE=2"}]}
        if path.endswith("mo-details"):
            return {"data": {"mo": {"dnId": int(CHARGER)}}}
        if path.endswith("get-realtime-info"):
            return {CONNECTOR: [{"id": 10013, "value": "0"}]}
        if self.control_down:
            raise AuthenticationException("HTTP error 401")
        if path.endswith("get-config-info"):
            return {
                str(c["dnId"]): [
                    {"id": s, "value": self.signals[s]}
                    for s in c["signals"]
                    if str(c["dnId"]) == CONNECTOR and s in self.signals
                ]
                for c in body["conditions"]
            }
        if path.endswith("charge-status"):
            assert str(body["dnId"]) == CHARGER
            return {"chargeStatus": self.status}
        if self.no_permission and "start-charge" in path:
            raise PermissionDeniedException("no permission")
        if self.auth_errors:
            self.auth_errors -= 1
            raise AuthenticationException("HTTP error 401")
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
        if path.endswith("stop-charge"):
            self.status = 1
            return b""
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
    assert state("sensor", "charge_status") == "Standby"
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


async def test_failed_command_resets_the_switch(hass, cloud):
    cloud.ignore_writes = True
    seen = _track_switch(hass)
    with pytest.raises(HomeAssistantError, match="not confirmed"):
        await call(hass, "switch", "turn_on", eid("switch", "charging"))
    await hass.async_block_till_done()
    assert [state for state, _ in seen] == ["on", "off"]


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
    assert len(before) == 4
    flow = await _configure(hass, cloud.entry, wallbox_control=False)
    assert "wallbox_control" in flow["data_schema"].schema
    assert present() == set()
    assert not [s for s in hass.states.async_all() if s.domain in controls]
    # Reading goes on.
    assert hass.states.get(eid("sensor", "charge_status")).state == "Standby"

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


async def test_account_without_permission(hass, cloud):
    """Seen with a real account: status and settings work, start does not."""
    cloud.no_permission = True
    await cloud.entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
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
