"""Tests of the import from Neviweb and of the move from its integration.

The answers copy what claudegel/sinope-1 reads. The form of the identifier comes
from the page of a real OTH3600-GA-GT.
"""

# ruff: noqa: F401, F811 - the fixtures of test_integration are reused here.

import re

import pytest
from fake_gateway import GATEWAY_ID
from homeassistant.components.repairs import repairs_flow_manager
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_integration import (
    DOMAIN,
    HALL,
    OFFICE,
    _enable,
    entry,
    finish,
    gateway,
)

from custom_components.sinope.neviweb import NeviwebClient, local_id

API = "https://neviweb.com/api"
PREFIX = GATEWAY_ID[:12].upper()
NEW = "aabb0100"
ACCOUNT = {
    "email": " moi@exemple.com ",
    "password": "secret",
    "stay_connected": False,
}


def identifier(device_id, prefix=PREFIX):
    """Return the identifier that Neviweb shows."""
    return f"{prefix}-0000657B-0-{bytes.fromhex(device_id)[::-1].hex().upper()}"


@pytest.fixture
def neviweb(aioclient_mock):
    """Serve an account with two locations."""
    aioclient_mock.post(
        f"{API}/login", json={"session": "s1", "account": {"id": 7}, "user": {}}
    )
    aioclient_mock.get(f"{API}/logout", json={"success": True})
    aioclient_mock.get(
        f"{API}/locations?account$id=7", json=[{"id": 1, "name": "A"}, {"id": 2}]
    )
    aioclient_mock.get(
        f"{API}/devices?location$id=1",
        json=[
            {"id": 100, "identifier": PREFIX, "name": "GT125"},
            {"id": 101, "identifier": identifier(OFFICE), "name": "Bureau Neviweb"},
            {"id": 103, "identifier": identifier(NEW), "name": "Salle de bain"},
            {"id": 104, "identifier": identifier("01020304"), "name": "Inconnu"},
        ],
    )
    aioclient_mock.get(
        f"{API}/devices?location$id=2",
        json=[{"id": 200, "identifier": identifier(NEW, "001122334455"), "name": "X"}],
    )
    for neviweb_id, code, load in (
        (101, 10, {"value": 1500}),
        (103, 20, {"value": 600}),
        (104, 999, None),
    ):
        url = f"{API}/device/{neviweb_id}/attribute?attributes="
        aioclient_mock.get(url + "signature", json={"signature": {"type": code}})
        aioclient_mock.get(url + "wattage", json={"wattage": load})
    return aioclient_mock


async def start_import(hass, entry):
    """Give the account and wait for the answer."""
    flows = hass.config_entries.subentries
    result = await flows.async_init(
        (entry.entry_id, "neviweb"), context={"source": "user"}
    )
    assert result["step_id"] == "user"
    result = await flows.async_configure(result["flow_id"], ACCOUNT)
    return await finish(hass, flows, result)


async def run_import(hass, entry, chosen=(NEW,)):
    """Import these devices."""
    result = await start_import(hass, entry)
    assert result["step_id"] == "devices"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"devices": list(chosen)}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    return result


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("001EC0123456-0000657B-0-0000C412", "12c40000"),
        ("001EC0123456-0000657B-0-0000D37F", "7fd30000"),
        ("001EC0123457-0000657B-0-0000C412", None),
        ("001EC0123456-0000657B-0-A533", None),
        ("001EC0123456-0000657B-0-0000ZZZZ", None),
        ("500b91400001f750", None),
        (None, None),
    ],
)
def test_local_id(value, expected):
    """Two devices of the gateway, then what must be refused."""
    assert local_id(value, "001ec0123456789a") == expected


async def test_import(hass, gateway, entry, neviweb):
    """Add what is missing, complete what is there, and reload only once."""
    result = await start_import(hass, entry)
    (field,) = result["data_schema"].schema
    assert field.default() == [NEW]
    logins = gateway.logins
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"devices": [NEW]}
    )
    assert result["reason"] == "imported"
    assert result["description_placeholders"] == {
        "added": "1",
        "completed": "1",
        "silent": "",
    }
    await hass.async_block_till_done(wait_background_tasks=True)
    devices = {s.unique_id: s for s in entry.subentries.values()}
    assert set(devices) == {OFFICE, HALL, NEW}
    assert devices[NEW].title == "Salle de bain"
    assert dict(devices[NEW].data) == {
        "device_id": NEW,
        "type": "thermostat",
        "neviweb_id": "103",
        "neviweb_type": 20,
        "wattage": 600,
    }
    assert devices[OFFICE].title == "Bureau"
    assert devices[OFFICE].data["neviweb_id"] == "101"
    assert devices[OFFICE].data["wattage"] == 1500
    assert "neviweb_id" not in devices[HALL].data
    assert hass.states.get("sensor.bureau_estimated_power").state == "750"
    # One session to check the gateway, one for the time, one per device.
    assert gateway.logins - logins == 5
    # The account is nowhere in what is saved.
    assert "secret" not in str(entry.as_dict())
    assert "exemple" not in str(entry.as_dict())


async def test_import_again_keeps_what_the_user_entered(
    hass,
    gateway,
    entry,
    neviweb,
):
    """Nothing to choose the second time, and the entered load stays."""
    await run_import(hass, entry)
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.bureau_connected_load_to_use", "value": 900},
        blocking=True,
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    result = await start_import(hass, entry)
    assert result["reason"] == "imported"
    assert result["description_placeholders"] == {
        "added": "0",
        "completed": "0",
        "silent": "",
    }
    await hass.async_block_till_done(wait_background_tasks=True)
    loads = {s.unique_id: s.data.get("wattage") for s in entry.subentries.values()}
    assert loads == {OFFICE: 900, HALL: None, NEW: 600}


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({"json": {"error": {"code": "USRBADLOGIN"}}}, "invalid_auth"),
        ({"json": {"error": {"code": "ACCSESSEXC"}}}, "too_many_sessions"),
        ({"json": {"error": {"code": "SVCERR"}}}, "neviweb_failed"),
        ({"json": []}, "neviweb_failed"),
        ({"text": "<html>"}, "neviweb_failed"),
        ({"status": 503}, "neviweb_failed"),
        ({"exc": TimeoutError()}, "neviweb_failed"),
    ],
)
async def test_failed_login(
    hass,
    gateway,
    entry,
    aioclient_mock,
    caplog,
    answer,
    error,
):
    """Say why, let the user try again, and never log the password."""
    aioclient_mock.post(f"{API}/login", **answer)
    result = await start_import(hass, entry)
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": error}
    assert "secret" not in caplog.text
    hass.config_entries.subentries.async_abort(result["flow_id"])


async def test_account_of_another_gateway(hass, gateway, entry, aioclient_mock):
    """Do not add what this gateway can't reach."""
    aioclient_mock.post(f"{API}/login", json={"session": "s", "account": {"id": 7}})
    aioclient_mock.get(f"{API}/logout", json={"success": True})
    aioclient_mock.get(f"{API}/locations?account$id=7", json=[{"id": 1}])
    aioclient_mock.get(
        f"{API}/devices?location$id=1",
        json=[{"id": 1, "identifier": identifier(NEW, "001122334455")}],
    )
    result = await start_import(hass, entry)
    assert result["errors"] == {"base": "no_devices"}


def leave_neviweb_entity(hass, unique_id="103"):
    """Leave an entity as the Neviweb integration does."""
    registry = er.async_get(hass)
    item = registry.async_get_or_create(
        "climate",
        "neviweb",
        unique_id,
        suggested_object_id="neviweb_climate_salle_de_bain",
    )
    registry.async_update_entity(item.entity_id, name="Ma salle de bain")
    return item.entity_id


async def restart(hass, entry, config):
    """Restart Home Assistant with this configuration.yaml."""
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.config.components.remove(DOMAIN)
    hass.data.pop("setup", None)
    assert await async_setup_component(hass, DOMAIN, config)
    if entry.state.value == "not_loaded":
        await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def fix(hass, entry):
    """Confirm the repair that takes over the entities."""
    assert await async_setup_component(hass, "repairs", {})
    flows = repairs_flow_manager(hass)
    issue_id = f"neviweb_takeover_{entry.entry_id}"
    result = await flows.async_init(DOMAIN, context={"issue_id": issue_id})
    assert result["step_id"] == "confirm"
    result = await flows.async_configure(result["flow_id"], {})
    await hass.async_block_till_done(wait_background_tasks=True)
    return result


def issues(hass):
    """Return the kinds of issues about Neviweb."""
    return {
        issue.translation_key
        for issue in ir.async_get(hass).issues.values()
        if issue.active and str(issue.translation_key).startswith("neviweb")
    }


@pytest.mark.parametrize("disabled", ["neviweb", "ours", "both", None])
@pytest.mark.parametrize("number", [False, True])
async def test_entities_move_from_neviweb(
    hass, gateway, entry, neviweb, disabled, number
):
    """Import, remove the block, restart, confirm: the entity ID and name stay."""
    for (device_id, register), value in list(gateway.registers.items()):
        if device_id == OFFICE:
            gateway.registers[NEW, register] = value
    old = leave_neviweb_entity(hass, 103 if number else "103")
    registry = er.async_get(hass)
    user = er.RegistryEntryDisabler.USER

    await restart(hass, entry, {DOMAIN: None, "neviweb": {"username": "moi"}})
    await run_import(hass, entry)
    assert issues(hass) == {"neviweb_still_configured"}
    (new,) = (s.subentry_id for s in entry.subentries.values() if s.unique_id == NEW)
    ours = registry.async_get_entity_id("climate", DOMAIN, new)
    hidden = er.RegistryEntryHider.USER
    bath = ar.async_get(hass).async_create("Salle de bain").id
    registry.async_update_entity(old, area_id=bath)
    for name, entity_id in (("neviweb", old), ("ours", ours)):
        if disabled in (name, "both"):
            registry.async_update_entity(entity_id, disabled_by=user, hidden_by=hidden)

    await restart(hass, entry, {})
    # Nothing moves until the user agrees.
    assert issues(hass) == {"neviweb_takeover"}
    assert registry.async_get(old).platform == "neviweb"
    assert registry.async_get(ours).platform == DOMAIN

    assert (await fix(hass, entry))["type"] == "create_entry"
    item = registry.async_get(old)
    assert (item.platform, item.unique_id) == (DOMAIN, new)
    assert item.config_entry_id == entry.entry_id
    assert item.config_subentry_id == new
    assert registry.async_get(ours) is None
    assert issues(hass) == set()
    # A duplicate that was disabled must not leave the room without a thermostat.
    assert item.disabled_by == (user if disabled == "both" else None)
    assert item.hidden_by == (hidden if disabled == "both" else None)
    # The entity stands for its device: the area goes there.
    assert item.area_id is None
    assert dr.async_get(hass).async_get(item.device_id).area_id == bath
    if disabled != "both":
        assert hass.states.get(old).name == "Ma salle de bain"
        assert hass.states.get(old).state != "unavailable"


async def test_entity_of_a_config_entry_is_left_alone(hass, gateway, entry, neviweb):
    """A later version of the Neviweb integration may still be using it."""
    other = MockConfigEntry(domain="neviweb")
    other.add_to_hass(hass)
    old = leave_neviweb_entity(hass)
    er.async_get(hass).async_update_entity(old, config_entry_id=other.entry_id)
    await run_import(hass, entry)
    assert issues(hass) == set()


NO_ANSWER = [
    {"json": {"error": {"code": "DVCCOMMTO"}}},
    {"exc": TimeoutError()},
    {"status": 504},
]


def serve_two(neviweb, signature, wattage):
    """Serve the office, then a bathroom with these answers."""
    neviweb.clear_requests()
    neviweb.post(f"{API}/login", json={"session": "s", "account": {"id": 7}})
    neviweb.get(f"{API}/logout", json={"success": True})
    neviweb.get(f"{API}/locations?account$id=7", json=[{"id": 1}])
    neviweb.get(
        f"{API}/devices?location$id=1",
        json=[
            {"id": 103, "identifier": identifier(NEW), "name": "Salle de bain"},
            {"id": 101, "identifier": identifier(OFFICE), "name": "Bureau"},
        ],
    )
    url = f"{API}/device/101/attribute?attributes="
    neviweb.get(url + "signature", json={"signature": {"type": 10}})
    neviweb.get(url + "wattage", json={"wattage": {"value": 1500}})
    url = f"{API}/device/103/attribute?attributes="
    neviweb.get(url + "signature", **signature)
    neviweb.get(url + "wattage", **wattage)


@pytest.mark.parametrize("answer", NO_ANSWER)
async def test_silent_device_is_named(hass, gateway, entry, neviweb, answer):
    """One silent device stops nothing, but the user is told."""
    serve_two(neviweb, answer, answer)
    result = await start_import(hass, entry)
    assert result["reason"] == "imported_partly"
    assert result["description_placeholders"] == {
        "added": "0",
        "completed": "1",
        "silent": "Salle de bain",
    }
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize("answer", NO_ANSWER)
async def test_missing_load_is_reported(hass, gateway, entry, neviweb, answer):
    """The device is added without its load, and the user is told."""
    serve_two(neviweb, {"json": {"signature": {"type": 20}}}, answer)
    result = await run_import(hass, entry)
    assert result["reason"] == "imported_partly"
    assert result["description_placeholders"]["silent"] == "Salle de bain"
    (new,) = (s for s in entry.subentries.values() if s.unique_id == NEW)
    assert "wattage" not in new.data


async def test_unsupported_load_is_not_an_absence(hass, gateway, entry, neviweb):
    """Importing again would not help."""
    error = {"json": {"error": {"code": "DVCATTRNSPTD"}}}
    serve_two(neviweb, {"json": {"signature": {"type": 20}}}, error)
    assert (await run_import(hass, entry))["reason"] == "imported"


@pytest.mark.parametrize(
    ("before", "after"), [("0", 1500), ("60 W", 1500), ("", 1500), ("900", "900")]
)
async def test_load_of_version_1(hass, gateway, entry, neviweb, before, after):
    """Keep the load of version 1 only if it can be used."""
    (office,) = (s for s in entry.subentries.values() if s.unique_id == OFFICE)
    hass.config_entries.async_update_subentry(
        entry, office, data={**office.data, "wattage": before}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await run_import(hass, entry)
    assert entry.subentries[office.subentry_id].data["wattage"] == after


async def test_staying_connected(hass, gateway, entry, neviweb):
    """Keep the account and use it, then forget it if the user says so."""
    neviweb.get(f"{API}/location/1/notifications", json={"occupancyMode": "home"})
    # Everything else that is read every five minutes.
    neviweb.get(re.compile(rf"{API}/device/\d+/attribute.*rssi.*"), json={"rssi": -60})
    neviweb.get(re.compile(rf"{API}/device/\d+/statistics/.*"), json={"values": [5]})
    flows = hass.config_entries.subentries
    for stay in (True, False):
        result = await flows.async_init(
            (entry.entry_id, "neviweb"), context={"source": "user"}
        )
        result = await flows.async_configure(
            result["flow_id"], {**ACCOUNT, "stay_connected": stay}
        )
        result = await finish(hass, flows, result)
        if result["type"] == "form":
            await flows.async_configure(result["flow_id"], {"devices": [NEW]})
        await hass.async_block_till_done(wait_background_tasks=True)
        assert ("password" in entry.data) is stay
        assert (entry.data.get("neviweb_location") == "1") is stay
        assert (entry.runtime_data.neviweb is not None) is stay
        if stay:
            assert hass.states.get("select.gt125_occupancy").state == "home"


async def test_requests(hass, aioclient_mock):
    """Send the same requests as the web page of Neviweb."""
    device = f"{API}/device/5"
    aioclient_mock.post(f"{API}/login", json={"session": "s1", "account": {"id": 7}})
    aioclient_mock.get(f"{device}/statistics/24hours", json={"values": [250, 100]})
    aioclient_mock.get(f"{device}/statistics/30days", json={"values": []})
    aioclient_mock.get(
        f"{device}/schedule/monday",
        json=[{"period": 0, "type": "hour", "time": "6:00", "value": 21}, {"x": 1}],
    )
    for path in ("attribute", "schedule/monday/0", "schedule/monday/"):
        aioclient_mock.put(f"{device}/{path}", json={})
    aioclient_mock.put(f"{device}/schedule/monday/copy", json={})
    aioclient_mock.post(f"{API}/location/1/mode", json={})
    aioclient_mock.get(f"{API}/logout", json={})
    client = NeviwebClient(async_get_clientsession(hass))
    await client.login("a", "b")
    assert await client.energy("5", "24hours") == 250
    assert await client.energy("5", "30days") is None
    assert [item["period"] for item in await client.schedule("5", "monday")] == [0]
    aioclient_mock.mock_calls.clear()
    await client.write("5", {"airFloorMode": "floor"})
    await client.set_period("5", "monday", 0, "06:30", 20)
    await client.set_period("5", "monday", None, "12:00", 18)
    await client.copy_day("5", "monday", ["tuesday", "sunday"])
    await client.set_occupancy("1", "away")
    await client.logout()
    await client.logout()  # Nothing left to end.
    sent = [
        (method, str(url).removeprefix(API), data)
        for method, url, data, _ in aioclient_mock.mock_calls
    ]
    assert sent == [
        ("PUT", "/device/5/attribute", {"airFloorMode": "floor"}),
        (
            "PUT",
            "/device/5/schedule/monday/0",
            {"type": "hour", "value": 20, "time": "06:30"},
        ),
        (
            "PUT",
            "/device/5/schedule/monday/",
            {"type": "hour", "value": 18, "time": "12:00"},
        ),
        ("PUT", "/device/5/schedule/monday/copy", {"toDays": [1, 6]}),
        ("POST", "/location/1/mode", {"mode": "away"}),
        ("GET", "/logout", None),
    ]
    assert all(call[3] == {"Session-Id": "s1"} for call in aioclient_mock.mock_calls)
