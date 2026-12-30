"""Client library for the Sinopé GT125 gateway.

It has no dependency on Home Assistant, so it can move to its own package.
"""

from .client import (
    AuthenticationFailed,
    ConnectionLost,
    DeviceError,
    DeviceNotResponding,
    GatewayBusy,
    GatewayUnreachable,
    GT125Client,
    GT125Error,
    PairingRefused,
    Session,
    UnknownDevice,
    ping,
    request_api_key,
)
from .protocol import DataAnswer, FrameError, Register, TemperatureFault

__all__ = [
    "AuthenticationFailed",
    "ConnectionLost",
    "DataAnswer",
    "DeviceError",
    "DeviceNotResponding",
    "FrameError",
    "GT125Client",
    "GT125Error",
    "GatewayBusy",
    "GatewayUnreachable",
    "PairingRefused",
    "Register",
    "Session",
    "TemperatureFault",
    "UnknownDevice",
    "ping",
    "request_api_key",
]
