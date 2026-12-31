"""Moving from version 1 must not break what the user built."""

import json
from unittest.mock import patch

import pytest
from fake_gateway import API_KEY, GATEWAY_ID, FakeGateway
from gt125 import Register, protocol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

DOMAIN = "sinope"
OFFICE, HALL, PUMP = "2e320100", "5a2c0100", "6a560100"
YAML = {
    "server": "127.0.0.1",
    "id": GATEWAY_ID.upper(),
    "api_key": API_KEY,
    "my_city": "Montreal",
    "scan_interval": 120,
}
DEVICES = [
    ["127.0.0.1", API_KEY, GATEWAY_ID, 4550],
    ["id", "name", "type", "watt"],
    [OFFICE, "Bureau", "10", " "],
    [HALL, "Entrée", "112", "110"],
    [PUMP, " ", "120", " "],
]
# Version 1 entity IDs, with their unique IDs.
OLD = {
    "climate.sinope_bureau": OFFICE,
    "light.mon_entree": HALL,
    "switch.sinope": PUMP,
}


@pytest.fixture(autouse=True)
def _enable(enable_custom_integrations, socket_enabled):
    """Load the integration and allow the local fake gateway."""


@pytest.fixture
async def gateway():
    """Serve the three devices."""
    async with FakeGateway() as fake:
        for device, register, value in (
            (OFFICE, Register.ROOM_TEMPERATURE, "3408"),
            (OFFICE, Register.SETPOINT, "d007"),
            (OFFICE, Register.HEAT_LEVEL, "32"),
            (OFFICE, Register.MODE, "03"),
            (OFFICE, Register.AWAY, "00"),
            (OFFICE, Register.TIME, "000000"),
            (OFFICE, Register.SETPOINT_MIN, "f401"),
            (OFFICE, Register.SETPOINT_MAX, "c409"),
            (OFFICE, Register.SETPOINT_AWAY, "dc05"),
            (OFFICE, Register.EARLY_START, "00"),
            (OFFICE, Register.BACKLIGHT_IDLE, "64"),
            (OFFICE, Register.BACKLIGHT, "00"),
            (OFFICE, Register.SECOND_DISPLAY, "00"),
            (OFFICE, Register.TEMPERATURE_FORMAT, "00"),
            (OFFICE, Register.TIME_FORMAT, "00"),
            (OFFICE, Register.KEYPAD_LOCK, "00"),
            (OFFICE, Register.CONNECTED_LOAD, "e803"),
            (HALL, Register.INTENSITY, "32"),
            (HALL, Register.KEYPAD_LOCK, "00"),
            (HALL, Register.TIMER, "00"),
            (HALL, Register.LED_ON, "00000000"),
            (HALL, Register.LED_OFF, "00000000"),
            (PUMP, Register.INTENSITY, "64"),
            (PUMP, Register.POWER, "f401"),
            (PUMP, Register.KEYPAD_LOCK, "00"),
            (PUMP, Register.TIMER, "00"),
            (PUMP, Register.CONNECTED_LOAD, "b80b"),
        ):
            fake.registers[device, register.raw] = bytes.fromhex(value)
        with (
            patch("custom_components.sinope.config_flow.DEFAULT_PORT", fake.port),
            patch("custom_components.sinope.gt125.client.RETRY_DELAY", 0),
        ):
            yield fake


@pytest.fixture
def storage(hass, tmp_path):
    """Use an empty configuration folder."""
    hass.config.config_dir = str(tmp_path)
    folder = tmp_path / ".storage"
    folder.mkdir()
    return folder


@pytest.fixture
def version_1(hass, storage):
    """Leave what version 1 leaves behind."""
    write_devices(storage / "sinope_devices.json", DEVICES)
    registry = er.async_get(hass)
    for entity_id, unique_id in OLD.items():
        domain, object_id = entity_id.split(".")
        registry.async_get_or_create(
            domain, DOMAIN, unique_id, suggested_object_id=object_id
        )
    area = ar.async_get(hass).async_create("Bureau").id
    registry.async_update_entity(
        "climate.sinope_bureau", name="Mon bureau", area_id=area
    )


def write_devices(path, rows):
    """Write a device file as device.py does."""
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows))


async def start(hass, config=YAML):
    """Start the integration with a YAML block."""
    assert await async_setup_component(hass, DOMAIN, {DOMAIN: config})
    await hass.async_block_till_done(wait_background_tasks=True)
    return hass.config_entries.async_entries(DOMAIN)


@pytest.fixture
async def entry(hass, gateway, version_1):
    """Upgrade, then read every setting."""
    (entry,) = await start(hass)
    for _ in range(4):
        await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    return entry


def issues(hass):
    """Return the IDs of our repair issues."""
    return {key[1] for key in ir.async_get(hass).issues if key[0] == DOMAIN}


async def test_everything_is_taken_over(hass, entry, storage):
    """Keep the entity IDs and names chosen by the user, without duplicates."""
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data["api_key"] == API_KEY
    assert entry.unique_id == GATEWAY_ID
    assert [s.title for s in entry.subentries.values()] == ["Bureau", "Entrée", PUMP]
    registry = er.async_get(hass)
    for entity_id, device_id in OLD.items():
        item = registry.async_get(entity_id)
        assert item.config_entry_id == entry.entry_id
        assert item.device_id
        subentry = entry.subentries[item.config_subentry_id]
        assert subentry.unique_id == device_id
        assert item.unique_id == subentry.subentry_id
    for domain, entity_id in (
        ("climate", "climate.sinope_bureau"),
        ("light", "light.mon_entree"),
    ):
        assert hass.states.async_entity_ids(domain) == [entity_id]
    state = hass.states.get("climate.sinope_bureau")
    assert state.state == "auto"
    assert state.name == "Mon bureau"
    item = registry.async_get("climate.sinope_bureau")
    device = dr.async_get(hass).async_get(item.device_id)
    assert (device.name, device.name_by_user) == ("Bureau", "Mon bureau")
    assert ar.async_get(hass).async_get_area(device.area_id).name == "Bureau"
    assert registry.async_get("climate.sinope_bureau").area_id is None
    assert device.manufacturer == "Sinopé"
    # The name survives a reload, and the other entities follow it.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("climate.sinope_bureau").name == "Mon bureau"
    names = [state.name for state in hass.states.async_all("number")]
    assert "Mon bureau Maximum setpoint" in names
    assert hass.states.get("light.mon_entree").state == "on"
    assert hass.states.get("switch.sinope").state == "on"
    assert issues(hass) == {"yaml_imported"}
    assert (storage / "sinope_devices.json").exists()


async def test_attributes_used_by_templates(hass, entry):
    """Keep the attributes shown in the README of version 1."""
    thermostat = hass.states.get("climate.sinope_bureau").attributes
    assert thermostat["heat_level"] == thermostat["pi_heating_demand"] == 50
    assert thermostat["wattage"] == 1000
    assert thermostat["keypad"] == "Unlocked"
    assert thermostat["display2"] == "Setpoint"
    assert thermostat["backlight_idle"] == "On"
    light = hass.states.get("light.mon_entree").attributes
    assert light["brightness_pct"] == 50
    assert light["wattage_override"] == "110"
    assert light["event_timer"] == 0
    switch = hass.states.get("switch.sinope").attributes
    assert switch["current_power_w"] == 500
    assert switch["wattage"] == 3000


async def test_restart_with_the_yaml_still_there(hass, gateway, version_1):
    """Do not import twice, nor overwrite what changed since."""
    changed = MockConfigEntry(
        domain=DOMAIN,
        unique_id=GATEWAY_ID,
        data={
            "host": "localhost",
            "port": gateway.port,
            "gateway_id": GATEWAY_ID,
            "api_key": API_KEY,
        },
    )
    changed.add_to_hass(hass)
    assert await start(hass) == [changed]
    assert changed.data["host"] == "localhost"
    assert not changed.subentries


async def test_device_added_by_hand(hass, gateway, version_1):
    """Without the YAML block, a device added again finds its old entity."""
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
                "data": {"device_id": OFFICE, "type": "thermostat"},
                "subentry_type": "device",
                "title": "Bureau",
                "unique_id": OFFICE,
            }
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.async_entity_ids("climate") == ["climate.sinope_bureau"]
    assert er.async_get(hass).async_get("light.mon_entree").config_entry_id is None


async def test_gateway_off_during_the_upgrade(hass, gateway, version_1):
    """Import anyway; the connection is tried again later."""
    await gateway.__aexit__()
    (entry,) = await start(hass)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert len(entry.subentries) == 3


async def test_two_gateways(hass, gateway, version_1, storage):
    """Each gateway gets its own entry and devices."""
    write_devices(
        storage / "sinope_devices_2.json", [*DEVICES[:2], ["AABB0100", "Garage", 10]]
    )
    second = {"server_2": "127.0.0.1", "id_2": "22" * 8, "api_key_2": "33" * 8}
    entries = await start(hass, YAML | second)
    assert {
        entry.unique_id: [s.unique_id for s in entry.subentries.values()]
        for entry in entries
    } == {GATEWAY_ID: [OFFICE, HALL, PUMP], "22" * 8: ["aabb0100"]}


async def test_bad_lines_do_not_stop_the_import(hass, gateway, storage):
    """Leave out what version 1 could not use either."""
    path = storage / "sinope_devices.json"
    write_devices(path, [*DEVICES[:3], ["00470100", " ", " ", " "], ["x"], DEVICES[2]])
    with path.open("a") as file:
        file.write("\nnot json\n\n")
    (entry,) = await start(hass)
    assert [s.unique_id for s in entry.subentries.values()] == [OFFICE]


@pytest.mark.parametrize(
    "config", [None, {"server": "127.0.0.1"}, YAML | {"id": "short"}]
)
async def test_invalid_yaml_is_reported(hass, gateway, version_1, config):
    """Change nothing, and say so."""
    assert await start(hass, config) == []
    assert issues(hass) == {"yaml_import_failed"}
    assert er.async_get(hass).async_get("climate.sinope_bureau").unique_id == OFFICE


@pytest.mark.parametrize(
    ("service", "data", "device", "register", "expected"),
    [
        ("set_min_setpoint", {"tempMin": 7}, OFFICE, Register.SETPOINT_MIN, "bc02"),
        ("set_max_setpoint", {"tempMax": 23}, OFFICE, Register.SETPOINT_MAX, "fc08"),
        (
            "set_climate_keypad_lock",
            {"lock": "lock"},
            OFFICE,
            Register.KEYPAD_LOCK,
            "01",
        ),
        ("set_light_keypad_lock", {"lock": "lock"}, HALL, Register.KEYPAD_LOCK, "01"),
        ("set_switch_keypad_lock", {"lock": "lock"}, PUMP, Register.KEYPAD_LOCK, "01"),
        ("set_light_event_timer", {"time": 30}, HALL, Register.TIMER, "1e"),
        ("set_switch_event_timer", {"time": 255}, PUMP, Register.TIMER, "ff"),
        (
            "set_second_display",
            {"display": "out"},
            OFFICE,
            Register.SECOND_DISPLAY,
            "01",
        ),
        ("set_backlight_idle", {"level": 50}, OFFICE, Register.BACKLIGHT_IDLE, "32"),
        ("set_backlight_state", {"state": 3}, OFFICE, Register.BACKLIGHT, "03"),
        (
            "set_led_indicator",
            {"state": 1, "intensity": 50, "red": 1, "green": 2, "blue": 255},
            HALL,
            Register.LED_ON,
            "320102ff",
        ),
        (
            "set_led_indicator",
            {"state": 0, "intensity": 0, "red": 9, "green": 8, "blue": 7},
            HALL,
            Register.LED_OFF,
            "00090807",
        ),
    ],
)
async def test_setting_services(
    hass, gateway, entry, service, data, device, register, expected
):
    """The services of version 1 write the same values."""
    entity_id = next(key for key, value in OLD.items() if value == device)
    await hass.services.async_call(
        DOMAIN, service, {"entity_id": entity_id, **data}, blocking=True
    )
    assert gateway.registers[device, register.raw].hex() == expected


async def test_broadcast_services(hass, gateway, entry):
    """Send the time and the outdoor temperature on demand."""

    async def reports(service, entity_id, **data):
        gateway.requests.clear()
        await hass.services.async_call(
            DOMAIN, service, {"entity_id": entity_id, **data}, blocking=True
        )
        return [
            (device, register)
            for command, device, register in gateway.requests
            if command == protocol.CMD_REPORT
        ]

    for service, entity_id in (
        ("set_climate_basic_data", "climate.sinope_bureau"),
        ("set_light_basic_data", "light.mon_entree"),
        ("set_switch_basic_data", "switch.sinope"),
    ):
        assert len(await reports(service, entity_id)) == 4
    outdoor = Register.OUTDOOR_TEMPERATURE.raw
    for entity_id, device in (
        ("all", protocol.BROADCAST),
        ("climate.sinope_bureau", OFFICE),
        (OFFICE, OFFICE),
    ):
        assert await reports(
            "set_outside_temperature", entity_id, temperature=-12.5
        ) == [(device, outdoor)]


async def test_service_errors(hass, gateway, entry):
    """Refuse the wrong device; report a command that failed."""

    async def lock(entity_id):
        await hass.services.async_call(
            DOMAIN,
            "set_climate_keypad_lock",
            {"entity_id": entity_id, "lock": "lock"},
            blocking=True,
        )

    for entity_id in ("light.mon_entree", "climate.other"):
        with pytest.raises(ServiceValidationError):
            await lock(entity_id)
    gateway.silent.add(OFFICE)
    with pytest.raises(HomeAssistantError):
        await lock("climate.sinope_bureau")


async def test_temporary_preset(hass, gateway, entry):
    """Suspend the schedule and return to it."""

    async def preset(name):
        await hass.services.async_call(
            "climate",
            "set_preset_mode",
            {"entity_id": "climate.sinope_bureau", "preset_mode": name},
            blocking=True,
        )
        state = hass.states.get("climate.sinope_bureau")
        return state.state, state.attributes["preset_mode"]

    mode = OFFICE, Register.MODE.raw
    assert await preset("temporary") == ("auto", "temporary")
    assert gateway.registers[mode] == b"\x83"
    assert await preset("none") == ("auto", "none")
    assert gateway.registers[mode] == b"\x03"
