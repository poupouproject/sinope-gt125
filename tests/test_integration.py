"""Tests in a real Home Assistant core, against the fake gateway."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
import voluptuous as vol
from fake_gateway import API_KEY, GATEWAY_ID, FakeGateway
from gt125 import Register, protocol
from homeassistant import config_entries
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.sinope.diagnostics import async_get_config_entry_diagnostics

DOMAIN = "sinope"
OFFICE = "2e320100"
HALL = "5a2c0100"
OFFICE_ENTITY = "climate.bureau"


@pytest.fixture(autouse=True)
def _enable(enable_custom_integrations, socket_enabled):
    """Load the integration and allow the local fake gateway."""


@pytest.fixture
async def gateway():
    """Serve one thermostat and one dimmer."""
    async with FakeGateway() as fake:
        for register, value in (
            (Register.ROOM_TEMPERATURE, "3408"),
            (Register.SETPOINT, "d007"),
            (Register.HEAT_LEVEL, "32"),
            (Register.MODE, "03"),
            (Register.AWAY, "00"),
            (Register.TIME, "000000"),
            (Register.SETPOINT_MIN, "f401"),
            (Register.SETPOINT_MAX, "c409"),
            (Register.SETPOINT_AWAY, "dc05"),
            (Register.EARLY_START, "00"),
            (Register.BACKLIGHT_IDLE, "64"),
            (Register.SECOND_DISPLAY, "00"),
            (Register.TEMPERATURE_FORMAT, "00"),
            (Register.TIME_FORMAT, "00"),
            (Register.KEYPAD_LOCK, "00"),
            (Register.CONNECTED_LOAD, "e803"),
        ):
            fake.registers[OFFICE, register.raw] = bytes.fromhex(value)
        fake.registers[HALL, Register.INTENSITY.raw] = b"\x32"
        with (
            patch("custom_components.sinope.config_flow.DEFAULT_PORT", fake.port),
            patch("custom_components.sinope.gt125.client.RETRY_DELAY", 0),
        ):
            yield fake


@pytest.fixture
async def entry(hass, gateway):
    """Set up a gateway with its two devices."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=GATEWAY_ID,
        data={
            "host": "127.0.0.1",
            "port": gateway.port,
            "gateway_id": GATEWAY_ID,
            "api_key": API_KEY,
        },
        subentries_data=[
            {
                "data": {"device_id": device_id, "type": kind},
                "subentry_type": "device",
                "title": name,
                "unique_id": device_id,
            }
            for device_id, kind, name in (
                (OFFICE, "thermostat", "Bureau"),
                (HALL, "dimmer", "Entrée"),
            )
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def finish(hass, manager, result):
    """Let a progress step end and return what comes next."""
    for _ in range(100):
        if result["type"] != "progress":
            return result
        await asyncio.sleep(0.02)
        await hass.async_block_till_done()
        result = await manager.async_configure(result["flow_id"])
    raise AssertionError("still waiting")


async def test_pair_then_add_a_device(hass, gateway):
    """Do everything from the interface, starting with nothing."""
    flows = hass.config_entries.flow
    with patch(
        "custom_components.sinope.config_flow.async_find_gateways",
        return_value=["127.0.0.1"],
    ):
        result = await flows.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    host = next(iter(result["data_schema"].schema))
    assert host.description == {"suggested_value": "127.0.0.1"}

    result = await flows.async_configure(
        result["flow_id"], {"host": "127.0.0.1", "gateway_id": "nope"}
    )
    assert result["errors"] == {"gateway_id": "invalid_gateway_id"}

    result = await flows.async_configure(
        result["flow_id"], {"host": "127.0.0.1", "gateway_id": GATEWAY_ID.upper()}
    )
    assert result["type"] == "progress"
    gateway.web_button = True
    await asyncio.sleep(2.2)  # The key is asked for again every 2 s.
    result = await finish(hass, flows, result)
    assert result["type"] == "create_entry"
    entry = result["result"]
    assert entry.data["api_key"] == API_KEY
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is config_entries.ConfigEntryState.LOADED

    gateway.link_device = OFFICE
    devices = hass.config_entries.subentries
    result = await devices.async_init(
        (entry.entry_id, "device"), context={"source": "user"}
    )
    result = await finish(hass, devices, result)
    assert result["step_id"] == "details"
    assert default_type(result) == "thermostat"
    assert result["description_placeholders"] == {
        "device_id": OFFICE,
        "room_temperature": "21.0 °C",
        "setpoint": "20.0 °C",
    }
    result = await devices.async_configure(
        result["flow_id"], {"name": "Bureau", "type": "thermostat"}
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(OFFICE_ENTITY).attributes["current_temperature"] == 21

    result = await devices.async_init(
        (entry.entry_id, "device"), context={"source": "user"}
    )
    result = await finish(hass, devices, result)
    assert result["reason"] == "already_configured"


def default_type(result):
    """Return the type selected in the form, None if the user must choose."""
    (key,) = (key for key in result["data_schema"].schema if key == "type")
    return None if isinstance(key.default, vol.Undefined) else key.default()


@pytest.mark.parametrize(
    ("registers", "expected"),
    [
        ({Register.ROOM_TEMPERATURE: "fd7f"}, "thermostat"),  # Defective sensor
        ({Register.INTENSITY: "64", Register.POWER: "f401"}, "load_controller"),
        ({Register.INTENSITY: "64"}, None),
        ({}, None),
    ],
)
async def test_type_of_a_new_device(hass, gateway, entry, registers, expected):
    """Select the type only when the device shows it; always keep its ID."""
    new = "aabb0100"
    for register, value in registers.items():
        gateway.registers[new, register.raw] = bytes.fromhex(value)
    gateway.link_device = new
    devices = hass.config_entries.subentries
    result = await devices.async_init(
        (entry.entry_id, "device"), context={"source": "user"}
    )
    result = await finish(hass, devices, result)
    assert result["step_id"] == "details"
    assert default_type(result) == expected
    assert result["description_placeholders"]["device_id"] == new
    assert result["description_placeholders"]["room_temperature"] == "—"
    devices.async_abort(result["flow_id"])


async def test_load_entered_by_the_user(hass, gateway, entry):
    """A real OTH3600-GA-GT answers 65535: use the load of the user."""
    gateway.registers[OFFICE, Register.CONNECTED_LOAD.raw] = b"\xff\xff"
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await poll(hass, entry)
    entities = device_entities(hass, entry, "Bureau")
    assert "connected_load" not in entities
    assert hass.states.get(entities["estimated_power"]).state == "unknown"
    assert hass.states.get(OFFICE_ENTITY).attributes["wattage"] is None

    async def enter(value):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entities["entered_load"], "value": value},
            blocking=True,
        )
        await hass.async_block_till_done(wait_background_tasks=True)

    gateway.requests.clear()
    await enter(600)
    assert hass.states.get(entities["entered_load"]).state == "600.0"
    assert hass.states.get(entities["estimated_power"]).state == "300"
    assert hass.states.get(OFFICE_ENTITY).attributes["wattage"] == 600
    assert protocol.CMD_WRITE not in {command for command, _, _ in gateway.requests}
    await enter(0)
    assert hass.states.get(entities["estimated_power"]).state == "unknown"


async def test_buttons_are_asked_for_only_when_listening(hass, gateway, entry):
    """A push made during a poll would be missed."""
    devices = hass.config_entries.subentries
    client = entry.runtime_data.client
    async with client.session():
        result = await devices.async_init(
            (entry.entry_id, "device"), context={"source": "user"}
        )
        assert result["progress_action"] == "connect"
        await asyncio.sleep(0.05)
        (flow,) = devices.async_progress()
        assert devices.async_get(flow["flow_id"])["step_id"] == "wait"
        assert client._lock.locked()
    await asyncio.sleep(0.1)
    result = await devices.async_configure(result["flow_id"])
    assert result["progress_action"] == "wait"
    devices.async_abort(result["flow_id"])

    # Closing the dialog while it is still connecting also gives up its turn.
    async with client.session():
        result = await devices.async_init(
            (entry.entry_id, "device"), context={"source": "user"}
        )
        devices.async_abort(result["flow_id"])
    async with asyncio.timeout(3):
        async with client.session():
            pass


async def test_closing_the_dialog_frees_the_gateway(hass, gateway, entry):
    """A cancelled detection must not block the gateway."""
    devices = hass.config_entries.subentries
    result = await devices.async_init(
        (entry.entry_id, "device"), context={"source": "user"}
    )
    await asyncio.sleep(0.05)
    devices.async_abort(result["flow_id"])
    async with asyncio.timeout(3):
        async with entry.runtime_data.client.session():
            pass


async def test_failed_pairing_can_be_retried(hass, gateway):
    """Let the user correct the ID after a failed pairing."""
    flows = hass.config_entries.flow
    with (
        patch(
            "custom_components.sinope.config_flow.async_find_gateways", return_value=[]
        ),
        patch("custom_components.sinope.config_flow.BUTTON_TIMEOUT", 0.1),
    ):
        result = await flows.async_init(DOMAIN, context={"source": "user"})
        result = await flows.async_configure(
            result["flow_id"], {"host": "127.0.0.1", "gateway_id": "ff" * 8}
        )
        result = await finish(hass, flows, result)
        assert result["step_id"] == "user"
        assert result["errors"] == {"base": "pairing_failed"}
        assert [
            field.description["suggested_value"]
            for field in result["data_schema"].schema
        ] == ["127.0.0.1", "ff" * 8]
    gateway.web_button = True
    result = await flows.async_configure(
        result["flow_id"], {"host": "127.0.0.1", "gateway_id": GATEWAY_ID}
    )
    result = await finish(hass, flows, result)
    assert result["type"] == "create_entry"
    assert result["result"].unique_id == GATEWAY_ID


async def test_changing_the_address_waits_its_turn(hass, gateway, entry, monkeypatch):
    """The gateway handles one connection at a time."""
    flows = hass.config_entries.flow
    connect = asyncio.open_connection

    def connect_ipv4(host, port, **kwargs):
        # localhost can be ::1, which the test plugin blocks.
        return connect("127.0.0.1", port, **kwargs)

    monkeypatch.setattr(asyncio, "open_connection", connect_ipv4)

    async def submit(host):
        result = await flows.async_init(
            DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
        )
        return await flows.async_configure(result["flow_id"], {"host": host})

    async with entry.runtime_data.client.session():
        changing = hass.async_create_task(submit("localhost"))
        await asyncio.sleep(0.1)
        assert not changing.done()
    assert (await changing)["reason"] == "reconfigure_successful"
    assert entry.data["host"] == "localhost"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert gateway.max_connected == 1

    # Nothing to look for at the address already in use.
    with patch("custom_components.sinope.gt125.client.ping", return_value=False):
        assert (await submit("localhost"))["reason"] == "reconfigure_successful"
        await hass.async_block_till_done(wait_background_tasks=True)


async def test_thermostat(hass, gateway, entry):
    """Read and command a thermostat."""
    state = hass.states.get(OFFICE_ENTITY)
    assert state.state == "auto"
    assert state.attributes["temperature"] == 20
    assert state.attributes["hvac_action"] == "heating"
    assert (state.attributes["min_temp"], state.attributes["max_temp"]) == (5, 25)

    async def call(service, **data):
        await hass.services.async_call(
            "climate", service, {"entity_id": OFFICE_ENTITY, **data}, blocking=True
        )
        return hass.states.get(OFFICE_ENTITY)

    assert (await call("set_temperature", temperature=19.5)).attributes[
        "temperature"
    ] == 19.5
    assert gateway.registers[OFFICE, Register.SETPOINT.raw] == b"\x9e\x07"
    assert (await call("set_hvac_mode", hvac_mode="heat")).state == "heat"
    assert (await call("set_hvac_mode", hvac_mode="off")).state == "off"
    gateway.registers[OFFICE, Register.TIME.raw] = b""
    assert (await call("turn_on")).state == "auto"
    assert len(gateway.registers[OFFICE, Register.TIME.raw]) == 3
    await call("set_preset_mode", preset_mode="away")
    assert gateway.registers[OFFICE, Register.AWAY.raw] == b"\x02"


@pytest.mark.parametrize("mode", [b"\x03", b"\x02", b"\x00"])
async def test_leaving_the_away_preset(hass, gateway, entry, mode):
    """Go back to the mode before the absence."""
    register = OFFICE, Register.MODE.raw
    gateway.registers[register] = mode
    await poll(hass, entry, 1)
    gateway.registers[register] = b"\x05"
    await poll(hass, entry, 1)
    assert hass.states.get(OFFICE_ENTITY).attributes["preset_mode"] == "away"
    gateway.requests.clear()
    await hass.services.async_call(
        "climate",
        "set_preset_mode",
        {"entity_id": OFFICE_ENTITY, "preset_mode": "none"},
        blocking=True,
    )
    assert gateway.registers[register] == mode
    written = [r[2] for r in gateway.requests if r[0] == protocol.CMD_WRITE]
    assert written == [Register.TIME.raw, Register.AWAY.raw, Register.MODE.raw]
    assert hass.states.get(OFFICE_ENTITY).attributes["preset_mode"] == "none"


async def test_climate_uses_the_current_api(hass, gateway, entry, caplog):
    """Home Assistant logs a warning for each name that will be removed."""
    assert hass.states.get(OFFICE_ENTITY).attributes["current_temperature"] == 21
    messages = [r.getMessage() for r in caplog.get_records("setup") + caplog.records]
    assert messages
    assert not [message for message in messages if "2027.11" in message]


async def test_bypassed_schedule_is_still_auto(hass, gateway, entry):
    """Mode 131 is the automatic mode with a temporary setpoint."""
    gateway.registers[OFFICE, Register.MODE.raw] = b"\x83"
    await entry.runtime_data.async_refresh()
    assert hass.states.get(OFFICE_ENTITY).state == "auto"


async def test_dimmer(hass, gateway, entry):
    """Command a dimmer."""
    entity_id = "light.entree"
    assert hass.states.get(entity_id).attributes["brightness"] == 128
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": entity_id, "brightness": 255}, blocking=True
    )
    assert gateway.registers[HALL, Register.INTENSITY.raw] == b"\x64"
    await hass.services.async_call(
        "light", "turn_off", {"entity_id": entity_id}, blocking=True
    )
    assert hass.states.get(entity_id).state == "off"


async def test_clock_is_sent(hass, gateway, entry):
    """The devices get the time, the date and the sun times at startup."""
    sent = [r[2] for r in gateway.requests if r[0] == protocol.CMD_REPORT]
    assert sent == [
        register.raw
        for register in (
            Register.TIME,
            Register.DATE,
            Register.SUNRISE,
            Register.SUNSET,
        )
    ]


async def test_clock_is_sent_again_when_the_offset_changes(hass, gateway, entry):
    """Thermostats run their schedule on local time."""
    zone = ZoneInfo("America/Montreal")
    # Daylight saving time ends on November 1, 2026 at 06:00 UTC.
    before = datetime(2026, 11, 1, 5, 59, tzinfo=UTC).astimezone(zone)
    after = datetime(2026, 11, 1, 6, 1, tzinfo=UTC).astimezone(zone)
    sent = []
    for now in (before, before, after, after):
        gateway.requests.clear()
        with patch(
            "custom_components.sinope.coordinator.dt_util.now", lambda now=now: now
        ):
            await entry.runtime_data.async_refresh()
        sent.append([r[2] for r in gateway.requests].count(Register.TIME.raw))
    assert sent[1:] == [0, 1, 0]


async def test_dead_device_does_not_affect_the_others(hass, gateway, entry):
    """A dead thermostat goes unavailable and is not read at every poll."""
    gateway.silent.add(OFFICE)
    coordinator = entry.runtime_data
    await coordinator.async_refresh()
    assert hass.states.get(OFFICE_ENTITY).state == "auto"
    await coordinator.async_refresh()
    assert hass.states.get(OFFICE_ENTITY).state == "unavailable"
    assert hass.states.get("light.entree").state == "on"

    gateway.requests.clear()
    await coordinator.async_refresh()
    assert {device for _, device, _ in gateway.requests} == {HALL}

    with pytest.raises(HomeAssistantError):
        await coordinator.async_command(OFFICE, {Register.SETPOINT: 18})


async def test_one_missed_read_changes_nothing(hass, gateway, entry):
    """A light has a single register: it must not go away at the first miss."""
    coordinator = entry.runtime_data
    for _ in range(2):  # The count starts over after an answer.
        gateway.silent.add(HALL)
        await coordinator.async_refresh()
        assert hass.states.get("light.entree").state == "on"
        gateway.silent.clear()
        await coordinator.async_refresh()
        assert hass.states.get("light.entree").state == "on"


async def test_defective_sensor(hass, gateway, entry, caplog):
    """Do not show the last good temperature as if it were current."""
    room = OFFICE, Register.ROOM_TEMPERATURE.raw
    gateway.registers[room] = b"\xf6\x7f"
    await poll(hass, entry, 2)
    state = hass.states.get(OFFICE_ENTITY)
    assert state.state == "auto"
    assert state.attributes["current_temperature"] is None
    assert caplog.text.count("defective sensor") == 1
    gateway.registers[room] = b"\x34\x08"
    await poll(hass, entry, 1)
    state = hass.states.get(OFFICE_ENTITY)
    assert state.attributes["current_temperature"] == 21


async def test_register_that_stops_answering(hass, gateway, entry):
    """Forget a value that can't be read any more."""
    gateway.no_answer.add((OFFICE, Register.HEAT_LEVEL.raw))
    await poll(hass, entry, 1)
    assert hass.states.get(OFFICE_ENTITY).attributes["heat_level"] == 50
    await poll(hass, entry, 1)
    assert hass.states.get(OFFICE_ENTITY).attributes["heat_level"] is None
    assert hass.states.get(OFFICE_ENTITY).attributes["temperature"] == 20


async def test_gateway_down_then_back(hass, gateway, entry):
    """Everything is unavailable while the gateway is off."""
    port = gateway.port
    await gateway.__aexit__()
    await entry.runtime_data.async_refresh()
    assert hass.states.get(OFFICE_ENTITY).state == "unavailable"
    gateway._server = await asyncio.start_server(gateway._serve, "127.0.0.1", port)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=90))
    await asyncio.sleep(0.2)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(OFFICE_ENTITY).state == "auto"


async def test_dropped_connection_does_not_affect_the_others(hass, gateway, entry):
    """One failed connection is not a gateway that is off."""
    gateway.registers[HALL, Register.INTENSITY.raw] = b"\x00"
    gateway.refuse = 2
    gateway.drop.add((OFFICE, Register.ROOM_TEMPERATURE.raw))
    await entry.runtime_data.async_refresh()
    assert entry.runtime_data.last_update_success
    assert hass.states.get(OFFICE_ENTITY).state == "auto"
    assert hass.states.get("light.entree").state == "off"


async def test_refused_key_starts_reauth(hass, gateway, entry):
    """Ask to push the button again."""
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "api_key": "00" * 8}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["step_id"] == "reauth_confirm"
    flows = hass.config_entries.flow
    with patch("custom_components.sinope.config_flow.BUTTON_TIMEOUT", 0.1):
        result = await flows.async_configure(flow["flow_id"], {})
        result = await finish(hass, flows, result)
    assert result["step_id"] == "pair_failed"
    gateway.web_button = True
    result = await flows.async_configure(flow["flow_id"], {})
    result = await finish(hass, flows, result)
    assert result["reason"] == "reauth_successful"
    assert entry.data["api_key"] == API_KEY
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_removing_a_device(hass, gateway, entry):
    """Its entity and device go away."""
    subentry_id = next(iter(entry.subentries))
    hass.config_entries.async_remove_subentry(entry, subentry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert er.async_get(hass).async_get(OFFICE_ENTITY) is None
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert sorted(device.name for device in devices) == ["Entrée", "GT125"]


async def test_diagnostics_hide_the_credentials(hass, gateway, entry):
    """The file can be shared."""
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["read_ms"]["count"] > 0
    assert result["devices"][0]["state"]["setpoint"] == 20
    assert API_KEY not in str(result)
    assert GATEWAY_ID not in str(result)


async def test_scan_finds_only_a_gateway(hass, gateway):
    """Scan a network made of the local host."""
    from custom_components.sinope import discovery

    adapter = {
        "enabled": True,
        "ipv4": [{"address": "127.0.0.2", "network_prefix": 30}],
    }
    real_ping = discovery.ping
    with (
        patch.object(discovery.network, "async_get_adapters", return_value=[adapter]),
        patch.object(discovery, "ping", lambda host: real_ping(host, gateway.port)),
    ):
        assert await discovery.async_find_gateways(hass) == ["127.0.0.1"]


async def poll(hass, entry, times=4):
    """Poll until every setting has been read."""
    for _ in range(times):
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()


def device_entities(hass, entry, name):
    """Return {unique ID suffix: entity ID} for a device."""
    registry = er.async_get(hass)
    (subentry_id,) = (
        s.subentry_id for s in entry.subentries.values() if s.title == name
    )
    return {
        item.unique_id.removeprefix(subentry_id).removeprefix("_"): item.entity_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if item.config_subentry_id == subentry_id
    }


async def test_settings_on_the_thermostat_page(hass, gateway, entry):
    """Every confirmed setting is shown on the device and can be changed."""
    await poll(hass, entry)
    entities = device_entities(hass, entry, "Bureau")
    assert set(entities) == {
        "",
        "setpoint_min",
        "setpoint_max",
        "setpoint_away",
        "backlight",
        "second_display",
        "temperature_format",
        "time_format",
        "heat_level",
        "connected_load",
        "entered_load",
        "estimated_power",
        "keypad_lock",
        "early_start",
    }
    registry = er.async_get(hass)
    assert len({registry.async_get(e).device_id for e in entities.values()}) == 1
    states = {key: hass.states.get(e).state for key, e in entities.items()}
    assert states["setpoint_away"] == "15.0"
    assert states["backlight"] == "always_on"
    assert states["connected_load"] == "1000"
    assert states["keypad_lock"] == "off"

    async def call(domain, service, key, **data):
        await hass.services.async_call(
            domain, service, {"entity_id": entities[key], **data}, blocking=True
        )

    await call("switch", "turn_on", "keypad_lock")
    await call("switch", "turn_on", "early_start")
    await call("select", "select_option", "backlight", option="on_demand")
    await call("select", "select_option", "second_display", option="outdoor")
    await call("select", "select_option", "time_format", option="h12")
    await call("number", "set_value", "setpoint_away", value=12.5)
    await call("number", "set_value", "setpoint_max", value=23)
    for register, value in (
        (Register.KEYPAD_LOCK, "01"),
        (Register.EARLY_START, "01"),
        (Register.BACKLIGHT_IDLE, "00"),
        (Register.SECOND_DISPLAY, "01"),
        (Register.TIME_FORMAT, "01"),
        (Register.SETPOINT_AWAY, "e204"),
        (Register.SETPOINT_MAX, "fc08"),
    ):
        assert gateway.registers[OFFICE, register.raw].hex() == value, register
    assert hass.states.get(OFFICE_ENTITY).attributes["max_temp"] == 23
    with pytest.raises(HomeAssistantError):
        await call("number", "set_value", "setpoint_min", value=24)


async def test_names_are_translated(hass, gateway, entry):
    """The page shows readable names."""
    await poll(hass, entry)
    entities = device_entities(hass, entry, "Bureau")
    name = hass.states.get(entities["keypad_lock"]).attributes["friendly_name"]
    assert name == "Bureau Keypad lock"


async def test_missing_setting_is_not_shown(hass, gateway, entry):
    """A model without a setting gets no entity, and is not asked forever."""
    entities = device_entities(hass, entry, "Entrée")
    assert set(entities) == {""}
    await poll(hass, entry)
    gateway.requests.clear()
    await poll(hass, entry, 1)
    asked = {register for _, device, register in gateway.requests if device == HALL}
    assert asked == {Register.INTENSITY.raw}


async def test_missing_setting_is_tried_again_later(hass, gateway, entry):
    """Two misses may come from the radio: do not give up for good."""
    key = HALL, Register.KEYPAD_LOCK.raw
    await poll(hass, entry)
    gateway.registers[key] = b"\x01"
    coordinator = entry.runtime_data
    coordinator._settings_read.clear()
    await poll(hass, entry, 1)
    assert "keypad_lock" not in device_entities(hass, entry, "Entrée")
    coordinator._settings_read.clear()
    with patch(
        "custom_components.sinope.coordinator.MISSING_SETTING_RETRY", timedelta(0)
    ):
        await poll(hass, entry, 1)
    assert "keypad_lock" in device_entities(hass, entry, "Entrée")


async def test_busy_gateway_drops_no_setting(hass, gateway, entry):
    """A full queue says nothing about the setting."""
    gateway.registers[HALL, Register.KEYPAD_LOCK.raw] = b"\x01"
    coordinator = entry.runtime_data
    coordinator._settings_read.clear()
    coordinator._failures.clear()
    gateway.busy = True
    await poll(hass, entry, 3)
    assert not [key for key in coordinator._failures if key[0] == HALL]
    gateway.busy = False
    await poll(hass, entry, 1)
    assert "keypad_lock" in device_entities(hass, entry, "Entrée")


async def test_dropped_connection_while_reading_settings(hass, gateway, entry):
    """Keep what was read before, and read the rest at the next poll."""

    def limits():
        attributes = hass.states.get(OFFICE_ENTITY).attributes
        return attributes["min_temp"], attributes["max_temp"]

    coordinator = entry.runtime_data
    coordinator._settings_read.clear()
    gateway.registers[OFFICE, Register.SETPOINT_MIN.raw] = b"\xbc\x02"
    gateway.drop.add((OFFICE, Register.SETPOINT_MAX.raw))
    await poll(hass, entry, 1)
    assert limits() == (7, 25)
    gateway.drop.clear()
    gateway.registers[OFFICE, Register.SETPOINT_MAX.raw] = b"\xfc\x08"
    await poll(hass, entry, 3)
    assert limits() == (7, 23)


@pytest.mark.parametrize("failure", ["no_answer", "drop"])
async def test_failed_read_back(hass, gateway, entry, failure):
    """Show the new value at the next poll, not an hour later."""
    await poll(hass, entry)
    lock = device_entities(hass, entry, "Bureau")["keypad_lock"]
    assert hass.states.get(lock).state == "off"
    key = OFFICE, Register.KEYPAD_LOCK.raw
    gateway.drop_except = protocol.CMD_WRITE
    getattr(gateway, failure).add(key)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": lock}, blocking=True
    )
    assert gateway.registers[key] == b"\x01"
    getattr(gateway, failure).clear()
    await poll(hass, entry, 1)
    assert hass.states.get(lock).state == "on"


async def test_outdoor_temperature(hass, gateway, entry):
    """Send the temperature of the chosen entity, in Celsius."""
    hass.states.async_set("sensor.dehors", "14", {"unit_of_measurement": "°F"})
    flows = hass.config_entries.options
    result = await flows.async_init(entry.entry_id)
    gateway.requests.clear()
    result = await flows.async_configure(
        result["flow_id"], {"outdoor_entity": "sensor.dehors"}
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.runtime_data._outdoor_temperature() == -10
    sent = [register for _, _, register in gateway.requests]
    assert sent.count(Register.OUTDOOR_TEMPERATURE.raw) == 1
    hass.states.async_set("sensor.dehors", "unavailable")
    assert entry.runtime_data._outdoor_temperature() is None


@pytest.mark.parametrize("restore", [True, False])
async def test_replacing_a_dead_thermostat(hass, gateway, entry, restore):
    """Keep the entities and give the settings to the new thermostat."""
    new = "aabb0100"
    await poll(hass, entry)
    before = device_entities(hass, entry, "Bureau")
    assert len(before) == 14
    for (device, register), value in list(gateway.registers.items()):
        if device == OFFICE:
            gateway.registers[new, register] = value
    gateway.registers[new, Register.SETPOINT_MAX.raw] = b"\xb8\x0b"
    gateway.registers[new, Register.KEYPAD_LOCK.raw] = b"\x01"
    gateway.silent.add(OFFICE)
    await poll(hass, entry, 2)
    assert hass.states.get(OFFICE_ENTITY).state == "unavailable"

    gateway.link_device = new
    subentry_id = next(iter(entry.subentries))
    flows = hass.config_entries.subentries
    result = await flows.async_init(
        (entry.entry_id, "device"),
        context={"source": "reconfigure", "subentry_id": subentry_id},
    )
    result = await flows.async_configure(result["flow_id"], {})
    result = await finish(hass, flows, result)
    assert result["step_id"] == "replace"
    assert result["description_placeholders"]["count"] == "9"
    result = await flows.async_configure(result["flow_id"], {"restore": restore})
    assert result["reason"] == "replaced"
    await hass.async_block_till_done(wait_background_tasks=True)
    await poll(hass, entry)
    assert device_entities(hass, entry, "Bureau") == before
    assert hass.states.get(OFFICE_ENTITY).state == "auto"
    limit = gateway.registers[new, Register.SETPOINT_MAX.raw]
    lock = gateway.registers[new, Register.KEYPAD_LOCK.raw]
    assert (limit, lock) == (
        (b"\xc4\x09", b"\x00") if restore else (b"\xb8\x0b", b"\x01")
    )


async def start_replacement(hass, gateway, entry, name, new):
    """Push the buttons of the new device and return the last step."""
    gateway.link_device = new
    (subentry_id,) = (
        s.subentry_id for s in entry.subentries.values() if s.title == name
    )
    flows = hass.config_entries.subentries
    result = await flows.async_init(
        (entry.entry_id, "device"),
        context={"source": "reconfigure", "subentry_id": subentry_id},
    )
    result = await flows.async_configure(result["flow_id"], {})
    result = await finish(hass, flows, result)
    assert result["step_id"] == "replace"
    return result


async def test_replacing_a_dimmer_keeps_its_timer(hass, gateway, entry):
    """The timer is a setting too."""
    new = "aabb0100"
    entry.runtime_data._settings_read.clear()
    entry.runtime_data._failures.clear()
    for register, old, factory in (
        (Register.INTENSITY, b"\x32", b"\x00"),
        (Register.KEYPAD_LOCK, b"\x01", b"\x00"),
        (Register.TIMER, b"\x1e", b"\x00"),
    ):
        gateway.registers[HALL, register.raw] = old
        gateway.registers[new, register.raw] = factory
    await poll(hass, entry)
    result = await start_replacement(hass, gateway, entry, "Entrée", new)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"restore": True}
    )
    assert result["reason"] == "replaced"
    assert gateway.registers[new, Register.TIMER.raw] == b"\x1e"
    assert gateway.registers[new, Register.KEYPAD_LOCK.raw] == b"\x01"
    assert gateway.registers[new, Register.INTENSITY.raw] == b"\x00"
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_replacement_that_lacks_a_setting(hass, gateway, entry):
    """Copy the other settings and name the one that is missing."""
    new = "aabb0100"
    await poll(hass, entry)
    for (device, register), value in list(gateway.registers.items()):
        if device == OFFICE and register != Register.EARLY_START.raw:
            gateway.registers[new, register] = value
    gateway.registers[new, Register.KEYPAD_LOCK.raw] = b"\x01"
    result = await start_replacement(hass, gateway, entry, "Bureau", new)
    flows = hass.config_entries.subentries
    result = await flows.async_configure(result["flow_id"], {"restore": True})
    assert result["errors"] == {"base": "restore_incomplete"}
    assert result["description_placeholders"]["not_copied"] == "Early start"
    # The last setting comes after the one that failed.
    assert gateway.registers[new, Register.KEYPAD_LOCK.raw] == b"\x00"

    gateway.requests.clear()
    result = await flows.async_configure(result["flow_id"], {"restore": True})
    assert result["errors"] == {"base": "restore_incomplete"}
    written = [r[2] for r in gateway.requests if r[0] == protocol.CMD_WRITE]
    assert written == [Register.EARLY_START.raw]

    result = await flows.async_configure(result["flow_id"], {"restore": False})
    assert result["reason"] == "replaced"
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_settings_survive_a_restart(hass_storage, hass, gateway, entry):
    """A thermostat that dies while Home Assistant is off can be replaced."""
    await poll(hass, entry)
    gateway.silent.add(OFFICE)
    await hass.config_entries.async_reload(entry.entry_id)
    assert hass_storage[f"sinope.{entry.entry_id}"]
    await hass.async_block_till_done(wait_background_tasks=True)
    saved = entry.runtime_data.saved_settings(next(iter(entry.subentries)))
    assert len(saved) == 9
