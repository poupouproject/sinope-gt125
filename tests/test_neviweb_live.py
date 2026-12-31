"""Tests of the entities and the schedule that come from Neviweb."""

# ruff: noqa: F401, F811 - the fixtures of test_integration are reused here.

from unittest.mock import patch

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from test_integration import DOMAIN, HALL, OFFICE, _enable, entry, gateway

from custom_components.sinope import neviweb as api
from custom_components.sinope.diagnostics import async_get_config_entry_diagnostics

LED = {"intensity": 50, "red": 0, "green": 100, "blue": 255}


class FakeNeviweb:
    """Neviweb after a login. Its answers follow those of the real web page."""

    def __init__(self):
        """Start with a floor thermostat and a dimmer."""
        self.logins = 0
        self.closed = 0
        self.expired = False
        self.error = None
        self.mode = "home"
        self.written = []
        self.copies = True
        self.unsupported = set()
        self.devices = {
            "101": {
                "rssi": -60,
                "floorTemperature": {"value": 24.5, "error": None},
                "airFloorMode": "airByFloor",
                "floorSetpointMin": 5,
                "floorSetpointMax": 28,
                "floorLimitLow": {"value": None, "status": "off"},
                "floorLimitHigh": {"value": 28, "status": "on"},
                "floorMaxAirTemperature": {"value": None, "status": "off"},
                "floorSensorType": "10k",
                "auxOutputConfig": "off",
            },
            "102": {
                "rssi": -70,
                "awayMode": {"type": "action", "value": {"action": "none"}},
                "wattageOverride": 100,
                "statusLedOn": dict(LED),
                "statusLedOff": {**LED, "intensity": 0},
            },
        }
        self.days = {
            day: [
                {"period": 0, "type": "hour", "time": "6:00", "value": 21},
                {"period": 1, "type": "hour", "time": "22:00", "value": 18.5},
            ]
            for day in api.DAYS
        }

    def check(self):
        """Fail as asked."""
        if self.expired:
            self.expired = False
            raise api.NeviwebSessionExpired("USRSESSEXP")
        if self.error:
            raise self.error

    async def login(self, email, password):
        """Count the sessions."""
        self.logins += 1
        if isinstance(self.error, api.NeviwebAuthError):
            raise self.error

    async def logout(self):
        """Count the ends."""
        self.closed += 1

    async def attributes(self, neviweb_id, *names):
        """Refuse the whole list for one unknown name."""
        self.check()
        if self.unsupported & set(names):
            return {}
        known = self.devices[neviweb_id]
        return {name: known[name] for name in names if name in known}

    async def write(self, neviweb_id, values):
        """Keep the values."""
        self.check()
        self.written.append((neviweb_id, values))
        self.devices[neviweb_id] |= values

    async def energy(self, neviweb_id, period):
        """Return Wh."""
        self.check()
        return 250 if period == "24hours" else 4200

    async def occupancy(self, location_id):
        """Return the mode."""
        self.check()
        assert location_id == "1"
        return self.mode

    async def set_occupancy(self, location_id, mode):
        """Change the mode."""
        self.mode = mode

    async def schedule(self, neviweb_id, day):
        """Return the periods."""
        self.check()
        return [dict(item) for item in self.days[day]]

    async def set_period(self, neviweb_id, day, period, time, value):
        """Change or add a period."""
        self.check()
        self.written.append((day, period, time, value))
        if period is None:
            period = len(self.days[day])
            self.days[day].append({"period": period, "type": "hour"})
        self.days[day][period] |= {"time": time, "value": value}

    async def copy_day(self, neviweb_id, day, targets):
        """Copy the day, unless told otherwise."""
        self.check()
        for target in targets if self.copies else ():
            self.days[target] = [dict(item) for item in self.days[day]]


@pytest.fixture
async def cloud(hass, gateway, entry):
    """Connect the two devices to Neviweb."""
    fake = FakeNeviweb()
    path = "custom_components.sinope.neviweb_coordinator.NeviwebClient"
    with patch(path, return_value=fake):
        entry.runtime_data.importing = True
        for subentry in list(entry.subentries.values()):
            office = subentry.unique_id == OFFICE
            hass.config_entries.async_update_subentry(
                entry,
                subentry,
                data={
                    **subentry.data,
                    "neviweb_id": "101" if office else "102",
                    "neviweb_type": 20 if office else 112,
                },
            )
        hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                "email": "moi@exemple.com",
                "password": "secret",
                "neviweb_location": "1",
            },
        )
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        yield fake


async def call(hass, domain, service, entity_id, **data):
    """Call an action."""
    await hass.services.async_call(
        domain, service, {"entity_id": entity_id, **data}, blocking=True
    )


async def refresh(hass, entry):
    """Read Neviweb again."""
    await entry.runtime_data.neviweb.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_what_is_shown(hass, cloud, entry):
    """Every attribute has its entity on the page of its device."""
    states = {
        "sensor.bureau_floor_temperature": "24.5",
        "sensor.bureau_energy_today": "4.2",
        "sensor.bureau_energy_of_the_hour": "0.25",
        "sensor.bureau_floor_sensor_type": "10k",
        "select.bureau_controlled_by": "room",
        "select.bureau_auxiliary_heat": "off",
        "number.bureau_minimum_floor_setpoint": "5.0",
        "number.bureau_minimum_floor_temperature_0_none": "0.0",
        "number.bureau_maximum_floor_temperature_0_none": "28.0",
        "select.entree_in_away_mode": "none",
        "number.entree_connected_load": "100.0",
        "light.entree_indicator_light_on": "on",
        "light.entree_indicator_light_off": "off",
        "select.gt125_occupancy": "home",
    }
    assert {name: hass.states.get(name).state for name in states} == states
    climate = hass.states.get("climate.bureau").attributes
    assert (climate["floor_temperature"], climate["daily_kwh"]) == (24.5, 4.2)
    assert hass.states.get("select.bureau_auxiliary_heat").attributes["options"] == [
        "off",
        "expansion",
    ]
    assert cloud.logins == 1


async def test_changing_settings(hass, cloud, entry):
    """Send what the web page of Neviweb sends."""
    high = "number.bureau_maximum_floor_temperature_0_none"
    await call(hass, "number", "set_value", high, value=30)
    assert cloud.written.pop() == (
        "101",
        {"floorLimitHigh": {"value": 30, "status": "on"}},
    )
    await call(hass, "number", "set_value", high, value=0)
    assert cloud.written.pop() == (
        "101",
        {"floorLimitHigh": {"value": None, "status": "off"}},
    )
    assert hass.states.get(high).state == "0.0"
    for entity_id, value in (
        (high, 3),
        ("number.bureau_minimum_floor_setpoint", 30),
    ):
        with pytest.raises(ServiceValidationError):
            await call(hass, "number", "set_value", entity_id, value=value)
    assert not cloud.written

    mode = "select.bureau_controlled_by"
    await call(hass, "select", "select_option", mode, option="floor")
    assert cloud.written.pop() == ("101", {"airFloorMode": "floor"})
    away = "select.entree_in_away_mode"
    await call(hass, "select", "select_option", away, option="off")
    assert cloud.written.pop() == (
        "102",
        {"awayMode": {"type": "action", "value": {"action": "manualOff"}}},
    )
    assert hass.states.get(away).state == "off"
    led = "light.entree_indicator_light_on"
    await call(hass, "light", "turn_on", led, rgb_color=[255, 0, 0], brightness=255)
    assert cloud.written.pop() == (
        "102",
        {"statusLedOn": {"intensity": 100, "red": 255, "green": 0, "blue": 0}},
    )
    await call(hass, "light", "turn_off", led)
    assert cloud.written.pop()[1]["statusLedOn"]["red"] == 255
    house = "select.gt125_occupancy"
    await call(hass, "select", "select_option", house, option="away")
    assert (cloud.mode, hass.states.get(house).state) == ("away", "away")


@pytest.mark.parametrize(
    ("kind", "code", "attribute", "raw", "on"),
    [
        ("thermostat", 10, "shedStatus", {"temperature": 0}, {"temperature": 1}),
        ("load_controller", 120, "shedDayPlanningStatus", "none", "planned"),
    ],
)
async def test_eco(hass, cloud, entry, kind, code, attribute, raw, on):
    """The eco mode of a wall thermostat and of a load controller."""
    subentry = next(iter(entry.subentries.values()))
    cloud.devices["101"] = {attribute: raw}
    hass.config_entries.async_update_subentry(
        entry, subentry, data={**subentry.data, "type": kind, "neviweb_type": code}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    eco = "switch.bureau_eco_sinope"
    assert hass.states.get(eco).state == "off"
    await call(hass, "switch", "turn_on", eco)
    sent = cloud.written.pop()[1][attribute]
    assert sent == on or sent["temperature"] == on["temperature"]
    assert hass.states.get(eco).state == "on"


async def test_low_voltage_cycles(hass, cloud, entry):
    """The output and its cycle agree, and nothing is turned on by accident."""
    subentry = next(iter(entry.subentries.values()))
    cloud.devices["101"] |= {"cycleLength": "short", "auxOutputCycleLength": "short"}
    hass.config_entries.async_update_subentry(
        entry, subentry, data={**subentry.data, "neviweb_type": 21}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    cycle = "select.bureau_auxiliary_cycle_length"
    await call(hass, "select", "select_option", cycle, option="min10")
    assert cloud.written.pop()[1] == {"auxOutputCycleLength": "long10min"}
    aux = "select.bureau_auxiliary_heat"
    await call(hass, "select", "select_option", aux, option="long_cycle")
    await call(hass, "select", "select_option", cycle, option="s15")
    assert cloud.written.pop()[1] == {
        "auxOutputCycleLength": "short",
        "auxOutputConfig": "shortCycle",
    }


async def test_neviweb_down(hass, cloud, entry):
    """The local control goes on, and everything comes back."""
    floor = "sensor.bureau_floor_temperature"
    cloud.error = api.NeviwebNoAnswer("TimeoutError")
    await refresh(hass, entry)
    assert hass.states.get(floor).state == "unavailable"
    assert hass.states.get("climate.bureau").state == "auto"
    await call(hass, "climate", "set_temperature", "climate.bureau", temperature=19)
    with pytest.raises(HomeAssistantError):
        await entry.runtime_data.neviweb.async_write("101", {"rssi": 1})
    cloud.error = None
    cloud.expired = True
    await refresh(hass, entry)
    assert hass.states.get(floor).state == "24.5"
    assert cloud.logins == 2


async def test_limits_and_refused_account(hass, cloud, entry):
    """Slow down, or stop and tell the user, rather than insist."""
    neviweb = entry.runtime_data.neviweb
    normal = neviweb.update_interval
    cloud.error = api.NeviwebTooManySessions("ACCDAYREQMAX")
    await refresh(hass, entry)
    assert neviweb.update_interval > normal
    cloud.error = None
    await refresh(hass, entry)
    assert neviweb.update_interval == normal

    cloud.error = api.NeviwebAuthError("USRBADLOGIN")
    cloud.expired = True
    await refresh(hass, entry)
    assert neviweb.update_interval is None
    assert (DOMAIN, f"neviweb_refused_{entry.entry_id}") in ir.async_get(hass).issues
    assert hass.states.get("climate.bureau").state == "auto"


async def test_model_without_an_attribute(hass, cloud, entry):
    """Find the attributes one by one, then ask only for those."""
    cloud.unsupported = {"floorMaxAirTemperature"}
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("sensor.bureau_floor_temperature").state == "24.5"
    supported = entry.runtime_data.neviweb._supported["101"]
    assert "floorMaxAirTemperature" not in supported
    assert "floorLimitHigh" in supported


async def test_the_account_stays_private(hass, cloud, entry):
    """Diagnostics are shared in public."""
    shared = str(await async_get_config_entry_diagnostics(hass, entry))
    assert "secret" not in shared
    assert "exemple" not in shared
    assert "floorTemperature" in shared


async def open_day(hass, entry, day="monday"):
    """Open a day of the office in the options."""
    flows = hass.config_entries.options
    result = await flows.async_init(entry.entry_id)
    assert result["type"] == "menu"
    result = await flows.async_configure(
        result["flow_id"], {"next_step_id": "schedule"}
    )
    result = await flows.async_configure(
        result["flow_id"], {"thermostat": "101", "day": day}
    )
    assert result["step_id"] == "periods"
    shown = {
        str(key): (key.description or {}).get("suggested_value")
        for key in result["data_schema"].schema
    }
    return result["flow_id"], {k: v for k, v in shown.items() if v is not None}


async def test_schedule(hass, cloud, entry):
    """Change a period, add one, copy the day: send only what changed."""
    flows = hass.config_entries.options
    flow_id, shown = await open_day(hass, entry)
    assert shown == {
        "time_1": "06:00:00",
        "temperature_1": 21,
        "time_2": "22:00:00",
        "temperature_2": 18.5,
    }
    result = await flows.async_configure(
        flow_id,
        {
            **shown,
            "temperature_2": 19,
            "time_3": "12:30:00",
            "temperature_3": 18,
            "copy_to": ["tuesday"],
        },
    )
    assert result["type"] == "create_entry"
    assert cloud.written == [
        ("monday", 1, "22:00", 19),
        ("monday", None, "12:30", 18),
    ]
    assert cloud.days["tuesday"] == cloud.days["monday"]
    assert len(cloud.days["wednesday"]) == 2


async def test_schedule_mistakes(hass, cloud, entry):
    """Refuse what makes no sense, and tell when a copy did not work."""
    flows = hass.config_entries.options
    flow_id, shown = await open_day(hass, entry)
    for wrong, error in (
        ({"time_3": "12:00:00"}, "incomplete_period"),
        ({"time_2": "06:00:00"}, "same_time"),
    ):
        result = await flows.async_configure(flow_id, {**shown, **wrong})
        assert result["errors"] == {"base": error}
    assert not cloud.written
    cloud.copies = False
    cloud.days["tuesday"] = []
    new = {"time_3": "05:00:00", "temperature_3": 20, "copy_to": ["tuesday"]}
    result = await flows.async_configure(flow_id, {**shown, **new})
    assert result["errors"] == {"base": "not_copied"}
    assert result["description_placeholders"]["not_copied"] == "Tuesday"
    # The added period is now a known one: another try does not add it again.
    first = next(iter(result["data_schema"].schema))
    assert first.description["suggested_value"] == "05:00:00"
    assert len(cloud.days["monday"]) == 3


async def test_disconnect(hass, cloud, entry):
    """Forget the account and keep the local control."""
    flows = hass.config_entries.options
    result = await flows.async_init(entry.entry_id)
    result = await flows.async_configure(
        result["flow_id"], {"next_step_id": "disconnect"}
    )
    result = await flows.async_configure(result["flow_id"], {})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not {"email", "password", "neviweb_location"} & set(entry.data)
    assert entry.runtime_data.neviweb is None
    assert cloud.closed == 1
    assert hass.states.get("climate.bureau").state == "auto"
