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

# Settings saved for the replacement of a thermostat, in the order they are
# written. Only registers that a published driver both reads and writes.
SAVED_SETTINGS = (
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


def decode(register: Register, raw: bytes) -> float:
    """Decode the value of a register."""
    if register in TEMPERATURES:
        return decode_temperature(raw)
    return decode_uint(raw)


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


def setting_registers(device_type: str) -> tuple[Register, ...]:
    """Return what rarely changes and is read once in a while."""
    if device_type == TYPE_THERMOSTAT:
        return (*SAVED_SETTINGS, Register.CONNECTED_LOAD)
    if device_type == TYPE_LOAD_CONTROLLER:
        return (Register.KEYPAD_LOCK, Register.TIMER, Register.CONNECTED_LOAD)
    return (Register.KEYPAD_LOCK, Register.TIMER)
