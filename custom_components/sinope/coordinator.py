"""Polling and commands for one gateway."""

from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import (
    ATTR_TEMPERATURE,
    ATTR_UNIT_OF_MEASUREMENT,
    CONF_TYPE,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    CLOCK_INTERVAL,
    CONF_DEVICE_ID,
    CONF_OUTDOOR_ENTITY,
    DOMAIN,
    MISSING_SETTING_RETRY,
    OUTDOOR_INTERVAL,
    SCAN_INTERVAL,
    SETTINGS_INTERVAL,
    SETTINGS_PER_POLL,
    SILENT_DEVICE_RETRY,
    SUBENTRY_DEVICE,
)
from .gt125 import (
    AuthenticationFailed,
    ConnectionLost,
    DeviceError,
    DeviceNotResponding,
    GatewayBusy,
    GT125Client,
    GT125Error,
    Register,
    Session,
    TemperatureFault,
    UnknownDevice,
)
from .gt125.protocol import BROADCAST, encode_date, encode_temperature, encode_time
from .neviweb_coordinator import NeviwebCoordinator
from .registers import (
    decode,
    encode,
    saved_registers,
    setting_registers,
    state_registers,
)

_LOGGER = logging.getLogger(__name__)

type SinopeConfigEntry = ConfigEntry[SinopeCoordinator]
type DeviceState = dict[Register, float]

# One missed read is common over radio; this many in a row is a failure.
MAX_MISSES = 2
STORE_VERSION = 1
STORE_DELAY = 10


def settings_store(
    hass: HomeAssistant, entry_id: str
) -> Store[dict[str, dict[str, float]]]:
    """Return where the settings of the devices are saved."""
    return Store(hass, STORE_VERSION, f"{DOMAIN}.{entry_id}")


@contextmanager
def _command_errors() -> Iterator[None]:
    """Show the errors of a command to the user."""
    try:
        yield
    except (GT125Error, ValueError) as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="command_failed",
            translation_placeholders={"error": str(err)},
        ) from err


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
        self.neviweb: NeviwebCoordinator | None = None
        self.importing = False  # Several devices are being added at once.
        self.read_times: deque[float] = deque(maxlen=200)
        self._silent_since: dict[str, float] = {}
        # Polls missed in a row, by a device and by one of its state registers.
        self._missed_polls: dict[str, int] = {}
        self._missed_reads: dict[tuple[str, Register], int] = {}
        self._faults: set[tuple[str, Register]] = set()
        self._settings_read: dict[str, float] = {}
        self._pending: dict[str, list[Register]] = {}
        # Settings that a device does not answer, often because its model lacks
        # them: failures in a row, and when the last one happened.
        self._failures: dict[tuple[str, Register], int] = {}
        self._failed_at: dict[tuple[str, Register], float] = {}
        self._store = settings_store(hass, entry.entry_id)
        self._saved: dict[str, dict[str, float]] = {}
        self._outdoor_sent: float | None = None
        self._clock_sent: float | None = None
        self._clock_offset: timedelta | None = None

    async def async_load_settings(self) -> None:
        """Load the saved settings and drop those of removed devices."""
        saved = await self._store.async_load() or {}
        self._saved = {
            subentry_id: settings
            for subentry_id, settings in saved.items()
            if subentry_id in self.config_entry.subentries
        }

    async def async_save_now(self) -> None:
        """Write the settings before the integration stops."""
        await self._store.async_save(self._saved)

    def saved_settings(self, subentry_id: str) -> dict[Register, float]:
        """Return the settings to write in a replacement device."""
        saved = self._saved.get(subentry_id, {})
        device_type = self.config_entry.subentries[subentry_id].data[CONF_TYPE]
        return {
            register: saved[register.name]
            for register in saved_registers(device_type)
            if register.name in saved
        }

    def _save_settings(self, subentry_id: str, state: Mapping[Register, float]) -> None:
        if not (subentry := self.config_entry.subentries.get(subentry_id)):
            return  # Removed while it was being read.
        device_type = subentry.data[CONF_TYPE]
        settings = {
            register.name: state[register]
            for register in saved_registers(device_type)
            if register in state
        }
        merged = self._saved.get(subentry_id, {}) | settings
        if settings and merged != self._saved.get(subentry_id):
            self._saved[subentry_id] = merged
            self._store.async_delay_save(lambda: self._saved, STORE_DELAY)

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
            if (
                _due(self._clock_sent, CLOCK_INTERVAL)
                # Daylight saving time has just started or ended.
                or dt_util.now().utcoffset() != self._clock_offset
            ):
                await self._async_send_clock()
            if _due(self._outdoor_sent, OUTDOOR_INTERVAL):
                await self._async_send_outdoor_temperature()
            for subentry in self.devices():
                device_id = subentry.data[CONF_DEVICE_ID]
                if not _due(self._silent_since.get(device_id), SILENT_DEVICE_RETRY):
                    continue
                # One session per device, so that commands can slip in between.
                async with self.client.session() as session:
                    try:
                        await self._async_read_device(session, subentry)
                    except ConnectionLost as err:
                        # The next device gets a new connection.
                        _LOGGER.debug("Reading %s: %s", device_id, err)
                        self._missed_poll(device_id)
                self.async_update_listeners()
        except AuthenticationFailed as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except GT125Error as err:
            raise UpdateFailed(str(err)) from err
        return self.data

    async def _async_read_device(
        self, session: Session, subentry: ConfigSubentry
    ) -> None:
        device_id = subentry.data[CONF_DEVICE_ID]
        device_type = subentry.data[CONF_TYPE]
        try:
            state = await self._async_read(
                session, device_id, state_registers(device_type)
            )
        except GatewayBusy:
            state = {}
        if not state:
            self._missed_poll(device_id)
            return
        self._missed_polls.pop(device_id, None)
        if self._silent_since.pop(device_id, None):
            _LOGGER.info("Device %s answers again", device_id)
        self._merge_state(device_id, state, state_registers(device_type))
        await self._async_read_settings(session, subentry)

    def _missed_poll(self, device_id: str) -> None:
        """Keep the last state for a while, then give up on the device."""
        missed = self._missed_polls.get(device_id, 0) + 1
        self._missed_polls[device_id] = missed
        if missed < MAX_MISSES:
            return
        if device_id not in self._silent_since:
            _LOGGER.warning("Device %s does not answer", device_id)
        self._silent_since[device_id] = time.monotonic()
        self.data.pop(device_id, None)
        # Its settings are gone too: read them as soon as it is back.
        self._settings_read.pop(device_id, None)

    def _merge_state(
        self,
        device_id: str,
        state: Mapping[Register, float | None],
        registers: tuple[Register, ...],
    ) -> None:
        """Store what was read, and forget the values that are out of date."""
        known = self.data.setdefault(device_id, {})
        for register in registers:
            key = device_id, register
            if register not in state:
                self._missed_reads[key] = self._missed_reads.get(key, 0) + 1
                if self._missed_reads[key] >= MAX_MISSES:
                    known.pop(register, None)
                continue
            self._missed_reads.pop(key, None)
            if (value := state[register]) is None:
                known.pop(register, None)
            else:
                known[register] = value

    async def _async_read_settings(
        self, session: Session, subentry: ConfigSubentry
    ) -> None:
        """Read the next few settings that are due."""
        device_id = subentry.data[CONF_DEVICE_ID]
        if _due(self._settings_read.get(device_id), SETTINGS_INTERVAL):
            self._settings_read[device_id] = time.monotonic()
            self._pending[device_id] = [
                register
                for register in setting_registers(subentry.data[CONF_TYPE])
                if self._failures.get((device_id, register), 0) < MAX_MISSES
                or _due(
                    self._failed_at.get((device_id, register)), MISSING_SETTING_RETRY
                )
            ]
        pending = self._pending[device_id]
        for register in pending[:SETTINGS_PER_POLL]:
            key = device_id, register
            try:
                state = await self._async_read(session, device_id, (register,))
            except GatewayBusy:
                break  # It says nothing about the setting: try at the next poll.
            except ConnectionLost as err:
                _LOGGER.debug("Reading %s of %s: %s", register.name, device_id, err)
                state = {}
            pending.remove(register)
            if (value := state.get(register)) is not None:
                self.data[device_id][register] = value
                self._save_settings(subentry.subentry_id, {register: value})
                self._failures.pop(key, None)
                continue
            self._failures[key] = self._failures.get(key, 0) + 1
            self._failed_at[key] = time.monotonic()
            if self._failures[key] < MAX_MISSES:
                pending.append(register)
            break  # It may have cost 11 s: leave the rest for the next poll.

    def _read_soon(self, device_id: str, registers: set[Register]) -> None:
        """Read settings at the next poll, which always reads the state."""
        for subentry in self.devices():
            if subentry.data[CONF_DEVICE_ID] != device_id:
                continue
            pending = self._pending.setdefault(device_id, [])
            for register in setting_registers(subentry.data[CONF_TYPE]):
                if register in registers:
                    if register in pending:
                        pending.remove(register)
                    pending.insert(0, register)
                    # The device has just accepted it, so it does exist.
                    self._failures.pop((device_id, register), None)

    async def _async_read(
        self, session: Session, device_id: str, registers: tuple[Register, ...]
    ) -> dict[Register, float | None]:
        """Return the registers that answered, with None for a fault code.

        GatewayBusy is raised only if nothing was read.
        """
        state: dict[Register, float | None] = {}
        misses = 0
        for register in registers:
            start = time.monotonic()
            try:
                raw = await session.read(device_id, register)
                self.read_times.append(time.monotonic() - start)
                state[register] = self._decode(device_id, register, raw)
            except UnknownDevice:
                break
            except GatewayBusy:
                if not state:
                    raise
                break
            except DeviceNotResponding:
                misses += 1
                if misses >= MAX_MISSES:
                    break
            except (DeviceError, ValueError) as err:
                _LOGGER.debug("%s of %s: %s", register.name, device_id, err)
        return state

    def _decode(self, device_id: str, register: Register, raw: bytes) -> float | None:
        """Return the value, or None and one warning for a fault code."""
        key = device_id, register
        try:
            value = decode(register, raw)
        except TemperatureFault as err:
            if key not in self._faults:
                self._faults.add(key)
                _LOGGER.warning("%s of device %s: %s", register.name, device_id, err)
            return None
        self._faults.discard(key)
        return value

    def _outdoor_temperature(self) -> float | None:
        """Return the temperature of the chosen entity, in Celsius."""
        entity_id = self.config_entry.options.get(CONF_OUTDOOR_ENTITY)
        if not entity_id or not (state := self.hass.states.get(entity_id)):
            return None
        if state.domain == "weather":
            value = state.attributes.get(ATTR_TEMPERATURE)
            unit = state.attributes.get("temperature_unit")
        else:
            value = state.state
            unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        try:
            celsius = TemperatureConverter.convert(
                float(value), unit, UnitOfTemperature.CELSIUS
            )
        except (HomeAssistantError, TypeError, ValueError):
            return None
        return celsius if -60 <= celsius <= 60 else None

    async def _async_send_outdoor_temperature(self) -> None:
        if (temperature := self._outdoor_temperature()) is None:
            return
        try:
            await self._async_report_outdoor(temperature)
        except (DeviceError, ConnectionLost) as err:
            _LOGGER.warning("The outdoor temperature could not be sent: %s", err)
        else:
            self._outdoor_sent = time.monotonic()

    async def _async_report_outdoor(
        self, temperature: float, device_id: str = BROADCAST
    ) -> None:
        async with self.client.session() as session:
            await session.report(
                Register.OUTDOOR_TEMPERATURE,
                encode_temperature(temperature),
                device_id,
            )

    async def async_send_outdoor_now(
        self, temperature: float, device_id: str = BROADCAST
    ) -> None:
        """Send a temperature chosen by the user, in Celsius."""
        with _command_errors():
            await self._async_report_outdoor(temperature, device_id)

    async def _async_send_clock(self) -> None:
        try:
            await self._async_report_clock()
        except (DeviceError, ConnectionLost) as err:
            _LOGGER.warning("The time could not be sent to the devices: %s", err)

    async def async_send_clock_now(self) -> None:
        """Send the time, the date and the sun times at the user's request."""
        with _command_errors():
            await self._async_report_clock()

    async def _async_report_clock(self) -> None:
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
        async with self.client.session() as session:
            for register, value in values:
                await session.report(register, value)
        self._clock_sent = time.monotonic()
        self._clock_offset = now.utcoffset()

    async def async_write_only(
        self, device_id: str, register: Register, value: bytes
    ) -> None:
        """Write a register that is never read."""
        with _command_errors():
            async with self.client.session() as session:
                await session.write(device_id, register, value)

    async def async_command(
        self,
        device_id: str,
        writes: Mapping[Register, float],
        *,
        send_time: bool = False,
    ) -> None:
        """Write registers, then read them back to show the real state."""
        with _command_errors():
            async with self.client.session() as session:
                if send_time:
                    await session.write(
                        device_id, Register.TIME, encode_time(dt_util.now())
                    )
                for register, value in writes.items():
                    await session.write(device_id, register, encode(register, value))
                await self._async_read_back(session, device_id, set(writes))
        self.async_update_listeners()

    async def async_copy_settings(
        self, device_id: str, settings: Mapping[Register, float]
    ) -> list[Register]:
        """Write settings in a new device; return those it did not accept."""
        failed = []
        with _command_errors():
            async with self.client.session() as session:
                for register, value in settings.items():
                    try:
                        await session.write(
                            device_id, register, encode(register, value)
                        )
                    except DeviceError as err:
                        # Its model may lack this one: go on with the others.
                        _LOGGER.warning("%s was not copied: %s", register.name, err)
                        failed.append(register)
        return failed

    async def _async_read_back(
        self,
        session: Session,
        device_id: str,
        registers: set[Register],
    ) -> None:
        if registers & {Register.MODE, Register.AWAY}:
            # The mode decides which setpoint is active.
            registers = {Register.MODE, Register.SETPOINT}
        try:
            state = await self._async_read(session, device_id, tuple(registers))
        except (ConnectionLost, GatewayBusy):
            state = {}  # The write itself went through.
        self._read_soon(device_id, registers - set(state))
        if not state:
            return
        self._merge_state(device_id, state, tuple(state))
        for subentry in self.devices():
            if subentry.data[CONF_DEVICE_ID] == device_id:
                self._save_settings(subentry.subentry_id, self.data[device_id])
