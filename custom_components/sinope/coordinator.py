"""Polling and commands for one gateway."""

from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Callable
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import CONF_TYPE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CLOCK_INTERVAL,
    CONF_DEVICE_ID,
    DOMAIN,
    LIMITS_INTERVAL,
    SCAN_INTERVAL,
    SILENT_DEVICE_RETRY,
    SUBENTRY_DEVICE,
    TYPE_THERMOSTAT,
)
from .gt125 import (
    AuthenticationFailed,
    DeviceError,
    DeviceNotResponding,
    GatewayUnreachable,
    GT125Client,
    GT125Error,
    Register,
    Session,
    UnknownDevice,
)
from .gt125.protocol import (
    decode_temperature,
    decode_uint,
    encode_date,
    encode_time,
)

_LOGGER = logging.getLogger(__name__)

type SinopeConfigEntry = ConfigEntry[SinopeCoordinator]
type DeviceState = dict[Register, float]

DECODERS: dict[Register, Callable[[bytes], float]] = {
    Register.ROOM_TEMPERATURE: decode_temperature,
    Register.SETPOINT: decode_temperature,
    Register.SETPOINT_MIN: decode_temperature,
    Register.SETPOINT_MAX: decode_temperature,
}
THERMOSTAT_REGISTERS = (
    Register.ROOM_TEMPERATURE,
    Register.SETPOINT,
    Register.HEAT_LEVEL,
    Register.MODE,
)
LIMIT_REGISTERS = (Register.SETPOINT_MIN, Register.SETPOINT_MAX)
# Some devices never answer one particular read but answer the others.
MAX_MISSES = 2


def _due(last: float | None, interval: timedelta) -> bool:
    return last is None or time.monotonic() - last >= interval.total_seconds()


class SinopeCoordinator(DataUpdateCoordinator[dict[str, DeviceState]]):
    """Read every device of a gateway, one after the other."""

    config_entry: SinopeConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SinopeConfigEntry,
        client: GT125Client,
        gateway_device_id: str,
    ) -> None:
        """Prepare the polling; nothing is read yet."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self.client = client
        self.gateway_device_id = gateway_device_id
        self.data = {}
        self.read_times: deque[float] = deque(maxlen=200)
        self._silent_since: dict[str, float] = {}
        self._limits_read: dict[str, float] = {}
        self._clock_sent: float | None = None

    def devices(self, *types: str) -> list[ConfigSubentry]:
        """Return the configured devices of these types."""
        return [
            subentry
            for subentry in self.config_entry.subentries.values()
            if subentry.subentry_type == SUBENTRY_DEVICE
            and (not types or subentry.data[CONF_TYPE] in types)
        ]

    async def _async_update_data(self) -> dict[str, DeviceState]:
        try:
            if _due(self._clock_sent, CLOCK_INTERVAL):
                await self._async_send_clock()
            for subentry in self.devices():
                device_id = subentry.data[CONF_DEVICE_ID]
                if not _due(self._silent_since.get(device_id), SILENT_DEVICE_RETRY):
                    continue
                # One session per device, so that commands can slip in between.
                async with self.client.session() as session:
                    await self._async_read_device(
                        session, device_id, subentry.data[CONF_TYPE]
                    )
                self.async_update_listeners()
        except AuthenticationFailed as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except GT125Error as err:
            raise UpdateFailed(str(err)) from err
        return self.data

    async def _async_read_device(
        self, session: Session, device_id: str, device_type: str
    ) -> None:
        registers: tuple[Register, ...] = (Register.INTENSITY,)
        read_limits = False
        if device_type == TYPE_THERMOSTAT:
            registers = THERMOSTAT_REGISTERS
            if read_limits := _due(self._limits_read.get(device_id), LIMITS_INTERVAL):
                registers += LIMIT_REGISTERS
        state = await self._async_read(session, device_id, registers)
        if not state:
            if device_id not in self._silent_since:
                _LOGGER.warning("Device %s does not answer", device_id)
            self._silent_since[device_id] = time.monotonic()
            self.data.pop(device_id, None)
            return
        if self._silent_since.pop(device_id, None):
            _LOGGER.info("Device %s answers again", device_id)
        if read_limits:
            self._limits_read[device_id] = time.monotonic()
        self.data[device_id] = self.data.get(device_id, {}) | state

    async def _async_read(
        self, session: Session, device_id: str, registers: tuple[Register, ...]
    ) -> DeviceState:
        """Return the registers that could be read."""
        state: DeviceState = {}
        misses = 0
        for register in registers:
            start = time.monotonic()
            try:
                raw = await session.read(device_id, register)
                self.read_times.append(time.monotonic() - start)
                state[register] = DECODERS.get(register, decode_uint)(raw)
            except UnknownDevice:
                break
            except DeviceNotResponding:
                misses += 1
                if misses >= MAX_MISSES:
                    break
            except (DeviceError, ValueError) as err:
                _LOGGER.debug("%s of %s: %s", register.name, device_id, err)
        return state

    async def _async_send_clock(self) -> None:
        now = dt_util.now()
        values = [
            (Register.TIME, encode_time(now)),
            (Register.DATE, encode_date(now)),
        ]
        for register, event in (
            (Register.SUNRISE, "sunrise"),
            (Register.SUNSET, "sunset"),
        ):
            if moment := get_astral_event_date(self.hass, event, now.date()):
                values.append((register, encode_time(dt_util.as_local(moment))))
        try:
            async with self.client.session() as session:
                for register, value in values:
                    await session.report(register, value)
        except DeviceError as err:
            _LOGGER.warning("The time could not be sent to the devices: %s", err)
        else:
            self._clock_sent = time.monotonic()

    async def async_command(
        self,
        device_id: str,
        *writes: tuple[Register, bytes],
        send_time: bool = False,
    ) -> None:
        """Write registers, then read them back to show the real state."""
        try:
            async with self.client.session() as session:
                if send_time:
                    await session.write(
                        device_id, Register.TIME, encode_time(dt_util.now())
                    )
                for register, value in writes:
                    await session.write(device_id, register, value)
                await self._async_read_back(session, device_id, writes)
        except (GT125Error, ValueError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        self.async_update_listeners()

    async def _async_read_back(
        self,
        session: Session,
        device_id: str,
        writes: tuple[tuple[Register, bytes], ...],
    ) -> None:
        registers = {register for register, _ in writes}
        if registers & {Register.MODE, Register.AWAY}:
            # The mode decides which setpoint is active.
            registers = {Register.MODE, Register.SETPOINT}
        try:
            state = await self._async_read(session, device_id, tuple(registers))
        except GatewayUnreachable:
            return  # The write itself went through; the next poll catches up.
        if state:
            self.data[device_id] = self.data.get(device_id, {}) | state
