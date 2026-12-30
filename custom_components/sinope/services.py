"""The services of version 1, kept so that its automations still work."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_DEVICE_ID,
    DOMAIN,
    TYPE_DIMMER,
    TYPE_LIGHT,
    TYPE_LOAD_CONTROLLER,
    TYPE_THERMOSTAT,
)
from .coordinator import SinopeCoordinator
from .gt125 import Register

THERMOSTATS = (TYPE_THERMOSTAT,)
LIGHTS = (TYPE_LIGHT, TYPE_DIMMER)
SWITCHES = (TYPE_LOAD_CONTROLLER,)
ALL = "all"


def _integer(low: int, high: int) -> vol.All:
    return vol.All(vol.Coerce(int), vol.Range(min=low, max=high))


def _number(low: float, high: float) -> vol.All:
    return vol.All(vol.Coerce(float), vol.Range(min=low, max=high))


LOCK = ("lock", {"lock": 1, "unlock": 0})
TIMER = ("time", _integer(0, 255))

# Service: device types, register, field and its values. A dict gives the
# value to write for each choice; otherwise the validated value is written.
SETTINGS: dict[str, tuple[tuple[str, ...], Register, tuple[str, Any]]] = {
    "set_min_setpoint": (
        THERMOSTATS,
        Register.SETPOINT_MIN,
        ("tempMin", _number(5, 24)),
    ),
    "set_max_setpoint": (
        THERMOSTATS,
        Register.SETPOINT_MAX,
        ("tempMax", _number(10, 30)),
    ),
    "set_second_display": (
        THERMOSTATS,
        Register.SECOND_DISPLAY,
        ("display", {"out": 1, "set": 0}),
    ),
    "set_backlight_idle": (
        THERMOSTATS,
        Register.BACKLIGHT_IDLE,
        ("level", _integer(0, 100)),
    ),
    "set_climate_keypad_lock": (THERMOSTATS, Register.KEYPAD_LOCK, LOCK),
    "set_light_keypad_lock": (LIGHTS, Register.KEYPAD_LOCK, LOCK),
    "set_switch_keypad_lock": (SWITCHES, Register.KEYPAD_LOCK, LOCK),
    "set_light_event_timer": (LIGHTS, Register.TIMER, TIMER),
    "set_switch_event_timer": (SWITCHES, Register.TIMER, TIMER),
}
CLOCK_SERVICES = {
    "set_climate_basic_data": THERMOSTATS,
    "set_light_basic_data": LIGHTS,
    "set_switch_basic_data": SWITCHES,
}


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the services."""

    def register(
        name: str,
        handler: Callable[[ServiceCall], Awaitable[None]],
        fields: dict[str, Any],
        entity_ids: Any = cv.entity_ids,
    ) -> None:
        schema = {vol.Required(ATTR_ENTITY_ID): entity_ids}
        schema |= {vol.Required(field): check for field, check in fields.items()}
        hass.services.async_register(DOMAIN, name, handler, vol.Schema(schema))

    def add_setting(
        name: str, types: tuple[str, ...], target: Register, field: str, values: Any
    ) -> None:
        choices = values if isinstance(values, dict) else None

        async def handle(call: ServiceCall) -> None:
            value = call.data[field]
            if choices:
                value = choices[value]
            for coordinator, subentry in _targets(call, types):
                await coordinator.async_command(
                    subentry.data[CONF_DEVICE_ID], {target: value}
                )

        register(name, handle, {field: vol.In(choices) if choices else values})

    for name, (types, target, (field, values)) in SETTINGS.items():
        add_setting(name, types, target, field, values)

    def add_clock(name: str, types: tuple[str, ...]) -> None:
        async def handle(call: ServiceCall) -> None:
            # It goes to every device of the gateway.
            for coordinator in {found for found, _ in _targets(call, types)}:
                await coordinator.async_send_clock_now()

        register(name, handle, {})

    for name, types in CLOCK_SERVICES.items():
        add_clock(name, types)

    async def set_backlight_state(call: ServiceCall) -> None:
        for coordinator, subentry in _targets(call, THERMOSTATS):
            await coordinator.async_write_only(
                subentry.data[CONF_DEVICE_ID],
                Register.BACKLIGHT,
                bytes([call.data["state"]]),
            )

    register("set_backlight_state", set_backlight_state, {"state": _integer(0, 3)})

    async def set_led_indicator(call: ServiceCall) -> None:
        color = [call.data[key] for key in ("intensity", "red", "green", "blue")]
        for coordinator, subentry in _targets(call, LIGHTS):
            await coordinator.async_write_only(
                subentry.data[CONF_DEVICE_ID],
                Register.LED_ON if call.data["state"] else Register.LED_OFF,
                bytes(color),
            )

    register(
        "set_led_indicator",
        set_led_indicator,
        {
            "state": _integer(0, 1),
            "intensity": _integer(0, 100),
            "red": _integer(0, 255),
            "green": _integer(0, 255),
            "blue": _integer(0, 255),
        },
    )

    async def set_outside_temperature(call: ServiceCall) -> None:
        temperature = call.data["temperature"]
        if ALL in call.data[ATTR_ENTITY_ID]:
            for coordinator in _coordinators(hass):
                await coordinator.async_send_outdoor_now(temperature)
            return
        for coordinator, subentry in _targets(call, THERMOSTATS):
            await coordinator.async_send_outdoor_now(
                temperature, subentry.data[CONF_DEVICE_ID]
            )

    register(
        "set_outside_temperature",
        set_outside_temperature,
        {"temperature": _number(-40, 40)},
        vol.All(cv.ensure_list_csv, [cv.string]),
    )


def _coordinators(hass: HomeAssistant) -> list[SinopeCoordinator]:
    return [
        entry.runtime_data
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]


def _targets(
    call: ServiceCall, types: tuple[str, ...]
) -> list[tuple[SinopeCoordinator, ConfigSubentry]]:
    """Return the devices of the entities, or of the Sinopé IDs, of a call."""
    registry = er.async_get(call.hass)
    devices = [
        (coordinator, subentry)
        for coordinator in _coordinators(call.hass)
        for subentry in coordinator.devices(*types)
    ]
    targets = []
    for entity_id in call.data[ATTR_ENTITY_ID]:
        item = registry.async_get(entity_id)
        subentry_id = item.config_subentry_id if item else None
        found = [
            device
            for device in devices
            if device[1].subentry_id == subentry_id
            or device[1].data[CONF_DEVICE_ID] == entity_id.lower()
        ]
        if not found:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_entity",
                translation_placeholders={"entity_id": entity_id},
            )
        targets += found
    return targets
