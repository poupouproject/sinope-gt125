"""GT125 wire format: frames, registers and value encoding.

Pure functions only: no I/O and no Home Assistant import.

Frame layout (offsets in bytes)::

    0-1   55 00            header
    2-3   size             little-endian, counts bytes 4 up to the crc
    4-5   command
    6-..  payload
    last  crc8             polynomial 0x07, over everything before it

Data request payload: sequence (6-9), type (10), reserved (11-16),
device ID (17-20), size (21), register (22-25), then for a write or a
report the value length and the value.

Data answer payload: sequence (6-9), status (10), attempt (11), more (12),
device ID (13-16), size (17), register (18-21), value length (22),
value (23-..).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum, IntEnum

DEFAULT_PORT = 4550
HEADER = b"\x55\x00"
BROADCAST = "ffffffff"
# A larger announced size means we are out of step with the stream.
MAX_PAYLOAD = 512

CMD_PING = bytes.fromhex("1200")
CMD_KEY = bytes.fromhex("0a01")
CMD_LOGIN = bytes.fromhex("1001")
CMD_LOGIN_ANSWER = bytes.fromhex("1101")
CMD_READ = bytes.fromhex("4002")
CMD_REPORT = bytes.fromhex("4202")
CMD_WRITE = bytes.fromhex("4402")

PING_ANSWER = bytes.fromhex("55000200130021")


class Status(IntEnum):
    """Status byte of a data answer."""

    QUEUED = 0x00
    REPORT_OK = 0x01
    ABORTED = 0x02
    ANSWER = 0x0A
    PUSH = 0x0B
    UNKNOWN_DEVICE = 0xFA
    ABORT_FAILED = 0xFB
    NO_ANSWER = 0xFC
    BUFFER_FULL = 0xFE
    FAILED = 0xFF


class Register(Enum):
    """Known device registers."""

    # Thermostats
    ROOM_TEMPERATURE = "03020000"
    OUTDOOR_TEMPERATURE = "04020000"
    SETPOINT = "08020000"
    SETPOINT_MIN = "0a020000"
    SETPOINT_MAX = "0b020000"
    SETPOINT_AWAY = "0c020000"
    MODE = "11020000"
    HEAT_LEVEL = "20020000"
    AWAY = "00070000"
    EARLY_START = "60080000"
    TEMPERATURE_FORMAT = "00090000"
    TIME_FORMAT = "01090000"
    BACKLIGHT_IDLE = "09090000"
    BACKLIGHT = "0b090000"
    SECOND_DISPLAY = "30090000"
    # Every device
    KEYPAD_LOCK = "02090000"
    CONNECTED_LOAD = "000d0000"
    TIME = "00060000"
    DATE = "01060000"
    SUNRISE = "20060000"
    SUNSET = "21060000"
    # Lights, dimmers and load controllers
    INTENSITY = "00100000"
    OUTPUT_MODE = "09100000"
    LED_OFF = "10098000"
    LED_ON = "10098001"
    TIMER = "000f0000"
    EVENT = "010f0000"
    POWER = "020d0000"

    @property
    def raw(self) -> bytes:
        """Return the register as sent on the wire."""
        return bytes.fromhex(self.value)


# 16-bit values that are fault codes, not temperatures.
TEMPERATURE_FAULTS = {
    0x7FF5: "internal error",
    0x7FF6: "defective sensor",
    0x7FF7: "defective sensor",
    0x7FF8: "above the range",
    0x7FF9: "below the range",
    0x7FFA: "invalid value",
    0x7FFB: "overload",
    0x7FFC: "no value",
    0x7FFD: "defective sensor",
    0x7FFE: "defective sensor",
    0x7FFF: "above the range",
    0x8000: "below the range",
    0x8001: "below the range",
}


class FrameError(ValueError):
    """A frame, an ID or a value is malformed."""


class TemperatureFault(ValueError):
    """The device returned a fault code in place of a temperature."""

    def __init__(self, code: int) -> None:
        """Keep the code for the caller."""
        self.code = code
        super().__init__(f"{TEMPERATURE_FAULTS[code]} (0x{code:04x})")


def crc8(data: bytes) -> int:
    """Return the crc8 of data (polynomial 0x07, initial value 0)."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07 if crc & 0x80 else crc << 1) & 0xFF
    return crc


def build_frame(command: bytes, payload: bytes = b"") -> bytes:
    """Return a complete frame."""
    body = command + payload
    frame = HEADER + len(body).to_bytes(2, "little") + body
    return frame + bytes([crc8(frame)])


def split_frame(buffer: bytes) -> tuple[bytes | None, bytes]:
    """Return (frame, rest), with frame None while it is still incomplete.

    Bytes that can't be part of a valid frame are skipped.
    """
    while True:
        start = buffer.find(HEADER)
        if start < 0:
            return None, buffer[-1:] if buffer.endswith(HEADER[:1]) else b""
        buffer = buffer[start:]
        if len(buffer) < 4:
            return None, buffer
        size = int.from_bytes(buffer[2:4], "little")
        if not 2 <= size <= MAX_PAYLOAD:
            buffer = buffer[1:]
            continue
        total = 4 + size + 1
        if len(buffer) < total:
            return None, buffer
        frame = buffer[:total]
        if crc8(frame) != 0:
            buffer = buffer[1:]
            continue
        return frame, buffer[total:]


def normalize_gateway_id(value: str) -> str:
    """Return a gateway ID as 16 lowercase hex digits."""
    return _normalize_hex(value, 8, "gateway ID")


def normalize_api_key(value: str) -> str:
    """Return an API key as 16 lowercase hex digits."""
    return _normalize_hex(value, 8, "API key")


def normalize_device_id(value: str) -> str:
    """Return a device ID as 8 lowercase hex digits."""
    return _normalize_hex(value, 4, "device ID")


def _normalize_hex(value: str, size: int, label: str) -> str:
    # The value itself stays out of the message: it can be a secret.
    cleaned = "".join(char for char in value if char not in " -:\t\r\n").lower()
    if len(cleaned) != size * 2 or any(c not in "0123456789abcdef" for c in cleaned):
        raise FrameError(f"The {label} must be {size * 2} hexadecimal digits")
    return cleaned


def ping_request() -> bytes:
    """Return the ping frame; it needs no login."""
    return build_frame(CMD_PING)


def key_request(gateway_id: str) -> bytes:
    """Return the API key request, valid while the WEB button is active."""
    return build_frame(CMD_KEY, bytes.fromhex(normalize_gateway_id(gateway_id))[::-1])


def parse_key_answer(frame: bytes) -> str | None:
    """Return the API key, or None if the gateway refused to give it."""
    key = frame[9:17]
    if len(frame) < 18 or not any(key):
        return None
    return key.hex()


def login_request(gateway_id: str, api_key: str) -> bytes:
    """Return the login frame."""
    return build_frame(
        CMD_LOGIN,
        bytes.fromhex(normalize_gateway_id(gateway_id))[::-1]
        + bytes.fromhex(normalize_api_key(api_key)),
    )


def data_request(
    command: bytes,
    sequence: bytes,
    device_id: str,
    register: Register,
    value: bytes | None = None,
) -> bytes:
    """Return a read, write or report frame."""
    data = register.raw
    if value is not None:
        data += bytes([len(value)]) + value
    return build_frame(
        command,
        sequence
        + bytes(7)
        + bytes.fromhex(normalize_device_id(device_id))
        + bytes([len(data)])
        + data,
    )


@dataclass(frozen=True)
class DataAnswer:
    """A decoded data answer or push notification."""

    sequence: bytes
    status: int
    more: bool
    device_id: str
    register: bytes
    value: bytes


def parse_data_answer(frame: bytes) -> DataAnswer | None:
    """Decode a data frame; return None if it is another kind of frame."""
    # Data commands all end with 02; others (login, device link) do not.
    if len(frame) < 19 or frame[5] != 0x02:
        return None
    register = value = b""
    if len(frame) >= 23:
        register = frame[18:22]
    if len(frame) >= 24:
        length = frame[22]
        value = frame[23 : 23 + length]
        if len(value) != length or 23 + length > len(frame) - 1:
            value = b""
    return DataAnswer(
        sequence=frame[6:10],
        status=frame[10],
        more=frame[12] == 1,
        device_id=frame[13:17].hex(),
        register=register,
        value=value,
    )


def parse_device_link(frame: bytes) -> str | None:
    """Return the device ID announced when its two buttons are pushed."""
    if len(frame) < 12 or frame[5] == 0x02 or frame[4:6] == CMD_LOGIN_ANSWER:
        return None
    device_id = frame[7:11].hex()
    return None if device_id in ("00000000", BROADCAST) else device_id


def decode_temperature(value: bytes) -> float:
    """Return degrees Celsius; raise TemperatureFault on a fault code."""
    if len(value) != 2:
        raise FrameError("A temperature must be 2 bytes")
    code = int.from_bytes(value, "little")
    if code in TEMPERATURE_FAULTS:
        raise TemperatureFault(code)
    return int.from_bytes(value, "little", signed=True) / 100


def encode_temperature(celsius: float) -> bytes:
    """Encode degrees Celsius."""
    # round(), not int(): int(19.9 * 100) is 1989.
    return round(celsius * 100).to_bytes(2, "little", signed=True)


def decode_uint(value: bytes) -> int:
    """Decode an unsigned little-endian integer."""
    if not value:
        raise FrameError("The value is empty")
    return int.from_bytes(value, "little")


def encode_uint8(value: int) -> bytes:
    """Encode one byte."""
    if not 0 <= value <= 255:
        raise FrameError("The value must be between 0 and 255")
    return bytes([value])


def encode_time(moment: datetime) -> bytes:
    """Encode a local, timezone-aware time (bit 7 of the hour is DST)."""
    dst = 128 if moment.dst() else 0
    return bytes([moment.second, moment.minute, moment.hour + dst])


def encode_date(moment: datetime) -> bytes:
    """Encode a local date: weekday (Monday is 0), day, month, year."""
    return bytes([moment.weekday(), moment.day, moment.month, moment.year % 100])
