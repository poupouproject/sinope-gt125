"""How each register is read, written and saved."""

from __future__ import annotations

from .const import TYPE_LOAD_CONTROLLER, TYPE_THERMOSTAT
from .gt125 import Register
from .gt125.protocol import (
    decode_temperature,
    decode_uint,
    encode_temperature,
    encode_uint8,
)

TEMPERATURES = {
    Register.ROOM_TEMPERATURE,
    Register.SETPOINT,
    Register.SETPOINT_MIN,
    Register.SETPOINT_MAX,
    Register.SETPOINT_AWAY,
}

LOADS = {Register.CONNECTED_LOAD, Register.POWER}
# Loads go up to 65519 W. A real OTH3600-GA-GT answers 65535 when it has none.
MAX_LOAD = 65519

# Settings saved for the replacement of a device, in the order they are
# written. Only registers that a published driver both reads and writes.
_THERMOSTAT_SETTINGS = (
    Register.SETPOINT_MIN,
    Register.SETPOINT_MAX,
    Register.SETPOINT_AWAY,
    Register.EARLY_START,
    Register.BACKLIGHT_IDLE,
    Register.SECOND_DISPLAY,
    Register.TEMPERATURE_FORMAT,
    Register.TIME_FORMAT,
    Register.KEYPAD_LOCK,
)
_OTHER_SETTINGS = (Register.KEYPAD_LOCK, Register.TIMER)

# Where the name of each saved setting is in the translations.
SETTING_NAMES = {
    Register.SETPOINT_MIN: "number.setpoint_min",
    Register.SETPOINT_MAX: "number.setpoint_max",
    Register.SETPOINT_AWAY: "number.setpoint_away",
    Register.EARLY_START: "switch.early_start",
    Register.BACKLIGHT_IDLE: "select.backlight",
    Register.SECOND_DISPLAY: "select.second_display",
    Register.TEMPERATURE_FORMAT: "select.temperature_format",
    Register.TIME_FORMAT: "select.time_format",
    Register.KEYPAD_LOCK: "switch.keypad_lock",
    Register.TIMER: "number.timer",
}


def decode(register: Register, raw: bytes) -> float | None:
    """Decode the value of a register, None if the device does not know it."""
    if register in TEMPERATURES:
        return decode_temperature(raw)
    value = decode_uint(raw)
    return None if register in LOADS and value > MAX_LOAD else value


def encode(register: Register, value: float) -> bytes:
    """Encode a value to write in a register."""
    if register in TEMPERATURES:
        return encode_temperature(value)
    return encode_uint8(int(value))


def state_registers(device_type: str) -> tuple[Register, ...]:
    """Return what is read at every poll."""
    if device_type == TYPE_THERMOSTAT:
        return (
            Register.ROOM_TEMPERATURE,
            Register.SETPOINT,
            Register.HEAT_LEVEL,
            Register.MODE,
        )
    if device_type == TYPE_LOAD_CONTROLLER:
        return (Register.INTENSITY, Register.POWER)
    return (Register.INTENSITY,)


def saved_registers(device_type: str) -> tuple[Register, ...]:
    """Return the settings to copy to a replacement device."""
    if device_type == TYPE_THERMOSTAT:
        return _THERMOSTAT_SETTINGS
    return _OTHER_SETTINGS


def setting_registers(device_type: str) -> tuple[Register, ...]:
    """Return what rarely changes and is read once in a while."""
    settings = saved_registers(device_type)
    if device_type in (TYPE_THERMOSTAT, TYPE_LOAD_CONTROLLER):
        return (*settings, Register.CONNECTED_LOAD)
    return settings
