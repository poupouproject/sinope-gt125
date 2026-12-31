"""What only Neviweb knows: floor, eco, energy, auxiliary heat and schedule.

It is optional and separate from the gateway: when Neviweb is down, the local
control goes on.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, CONF_TYPE
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_NEVIWEB_ID,
    CONF_NEVIWEB_LOCATION,
    CONF_NEVIWEB_TYPE,
    DOMAIN,
    TYPE_LOAD_CONTROLLER,
    TYPE_THERMOSTAT,
)
from .neviweb import (
    FLOOR_THERMOSTAT,
    LOW_VOLTAGE_THERMOSTAT,
    NeviwebAuthError,
    NeviwebClient,
    NeviwebError,
    NeviwebSessionExpired,
    NeviwebTooManySessions,
)

_LOGGER = logging.getLogger(__name__)

# A session ends after 10 minutes without a request.
INTERVAL = timedelta(minutes=5)
LIMITED_INTERVAL = timedelta(minutes=30)
ENERGY_INTERVAL = 1800
MAX_MISSES = 3

# Added to the attributes of Neviweb.
ENERGY_HOUR = "energyHour"
ENERGY_DAY = "energyDay"

_FLOOR = (
    "floorTemperature",
    "airFloorMode",
    "floorSetpointMin",
    "floorSetpointMax",
    "floorLimitLow",
    "floorLimitHigh",
    "floorMaxAirTemperature",
    "floorSensorType",
    "auxOutputConfig",
)
_LOW_VOLTAGE = ("cycleLength", "auxOutputCycleLength", "pumpProtection")


def attribute_names(subentry: ConfigSubentry) -> tuple[str, ...]:
    """Return what to ask: only what the gateway does not give locally."""
    if subentry.data[CONF_TYPE] == TYPE_THERMOSTAT:
        code = subentry.data.get(CONF_NEVIWEB_TYPE)
        if code == FLOOR_THERMOSTAT:
            return ("rssi", *_FLOOR)
        if code == LOW_VOLTAGE_THERMOSTAT:
            return ("rssi", *_FLOOR, *_LOW_VOLTAGE)
        return ("rssi", "shedStatus")
    if subentry.data[CONF_TYPE] == TYPE_LOAD_CONTROLLER:
        return ("rssi", "awayMode", "shedDayPlanningStatus")
    return ("rssi", "awayMode", "wattageOverride", "statusLedOn", "statusLedOff")


class NeviwebCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Read the imported devices in Neviweb, by their Neviweb ID."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Prepare a session; nothing is sent yet."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} neviweb",
            update_interval=INTERVAL,
        )
        self.data = {}
        self.occupancy: str | None = None
        self.location_id: str | None = entry.data.get(CONF_NEVIWEB_LOCATION)
        self._session = async_create_clientsession(hass, auto_cleanup=False)
        self._client = NeviwebClient(self._session)
        self._logged_in = False
        self._login_lock = asyncio.Lock()
        self._logins = 0
        self._misses: dict[str, int] = {}
        # The attributes that a model has, when it refused the whole list.
        self._supported: dict[str, tuple[str, ...]] = {}
        self._energy_read: dict[str, float] = {}

    def devices(self) -> list[ConfigSubentry]:
        """Return the devices known in Neviweb."""
        return [
            subentry
            for subentry in self.config_entry.subentries.values()
            if CONF_NEVIWEB_ID in subentry.data
        ]

    async def async_close(self) -> None:
        """Free the session."""
        await self._client.logout()
        self._session.detach()

    async def _call[T](self, request: Callable[[], Awaitable[T]]) -> T:
        """Send a request, after a login if there is no session."""
        await self._async_login(self._logins if not self._logged_in else None)
        logins = self._logins
        try:
            return await request()
        except NeviwebSessionExpired:
            await self._async_login(logins)
            return await request()

    async def _async_login(self, seen: int | None) -> None:
        """Log in, unless another request has just done it."""
        if seen is None:
            return
        async with self._login_lock:
            if self._logins != seen:
                return
            self._logged_in = False
            data = self.config_entry.data
            try:
                await self._client.login(data[CONF_EMAIL], data[CONF_PASSWORD])
            except NeviwebAuthError:
                # Trying again would only lock the account.
                self.update_interval = None
                ir.async_create_issue(
                    self.hass,
                    DOMAIN,
                    _issue_id(self.config_entry),
                    is_fixable=False,
                    severity=ir.IssueSeverity.ERROR,
                    translation_key="neviweb_refused",
                )
                raise
            async_forget_neviweb_issue(self.hass, self.config_entry)
            self._logged_in = True
            self._logins += 1

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        try:
            if self.location_id:
                location_id = self.location_id
                self.occupancy = await self._call(
                    lambda: self._client.occupancy(location_id)
                )
            for subentry in self.devices():
                await self._async_read_device(subentry)
                self.async_update_listeners()
        except NeviwebTooManySessions as err:
            self.update_interval = LIMITED_INTERVAL
            raise UpdateFailed(f"Neviweb limits the requests: {err}") from err
        except NeviwebError as err:
            raise UpdateFailed(f"Neviweb: {err}") from err
        self.update_interval = INTERVAL
        return self.data

    async def _async_read_device(self, subentry: ConfigSubentry) -> None:
        neviweb_id = subentry.data[CONF_NEVIWEB_ID]
        names = self._supported.get(neviweb_id, attribute_names(subentry))
        values = await self._call(lambda: self._client.attributes(neviweb_id, *names))
        if values == {} and neviweb_id not in self._supported:
            # One of them does not exist on this model: find which, only once.
            values = {}
            for name in names:
                one = await self._call(
                    lambda name=name: self._client.attributes(neviweb_id, name)
                )
                if one is None:
                    values = None
                    break
                values |= one
            if values is not None:
                self._supported[neviweb_id] = tuple(values)
        if values is None:
            self._misses[neviweb_id] = self._misses.get(neviweb_id, 0) + 1
            if self._misses[neviweb_id] >= MAX_MISSES:
                self.data.pop(neviweb_id, None)
            return
        self._misses.pop(neviweb_id, None)
        self.data.setdefault(neviweb_id, {}).update(values)
        await self._async_read_energy(neviweb_id)

    async def _async_read_energy(self, neviweb_id: str) -> None:
        read = self._energy_read.get(neviweb_id)
        if read is not None and time.monotonic() - read < ENERGY_INTERVAL:
            return
        self._energy_read[neviweb_id] = time.monotonic()
        for key, period in ((ENERGY_HOUR, "24hours"), (ENERGY_DAY, "30days")):
            try:
                value = await self._call(
                    lambda period=period: self._client.energy(neviweb_id, period)
                )
            except (NeviwebAuthError, NeviwebTooManySessions):
                raise
            except NeviwebError as err:
                _LOGGER.debug("Energy of %s: %s", neviweb_id, err)
                continue
            if value is not None:
                self.data[neviweb_id][key] = value / 1000

    async def async_command[T](self, request: Callable[[], Awaitable[T]]) -> T:
        """Do what the user asks, with an error that they can read."""
        try:
            return await self._call(request)
        except NeviwebError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="neviweb_failed",
                translation_placeholders={"error": str(err)},
            ) from err

    async def async_write(self, neviweb_id: str, values: dict[str, Any]) -> None:
        """Change attributes, and show them without waiting for the next reading."""
        await self.async_command(lambda: self._client.write(neviweb_id, values))
        self.data.setdefault(neviweb_id, {}).update(values)
        self.async_update_listeners()

    async def async_set_occupancy(self, mode: str) -> None:
        """Change the mode of the whole location."""
        if location_id := self.location_id:
            await self.async_command(
                lambda: self._client.set_occupancy(location_id, mode)
            )
            self.occupancy = mode
            self.async_update_listeners()

    async def async_schedule(self, neviweb_id: str, day: str) -> list[dict[str, Any]]:
        """Return the periods of a day."""
        return await self.async_command(lambda: self._client.schedule(neviweb_id, day))

    async def async_set_period(
        self, neviweb_id: str, day: str, period: int | None, time: str, value: float
    ) -> None:
        """Change or add a period."""
        await self.async_command(
            lambda: self._client.set_period(neviweb_id, day, period, time, value)
        )

    async def async_copy_day(
        self, neviweb_id: str, day: str, targets: list[str]
    ) -> list[str]:
        """Copy a day to others; return those that are not the same afterwards."""
        await self.async_command(
            lambda: self._client.copy_day(neviweb_id, day, targets)
        )
        source = periods_key(await self.async_schedule(neviweb_id, day))
        return [
            target
            for target in targets
            if periods_key(await self.async_schedule(neviweb_id, target)) != source
        ]


def normal_time(value: str) -> str:
    """Return HH:MM: Neviweb leaves out the first zero, a selector adds seconds."""
    hours, minutes = value.split(":")[:2]
    return f"{int(hours):02}:{int(minutes):02}"


def periods_key(periods: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    """Return what makes two days the same."""
    return sorted(
        (str(item.get("type")), normal_time(item["time"]), float(item["value"]))
        for item in periods
    )


def _issue_id(entry: ConfigEntry) -> str:
    return f"neviweb_refused_{entry.entry_id}"


@callback
def async_forget_neviweb_issue(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove the notice about the account."""
    ir.async_delete_issue(hass, DOMAIN, _issue_id(entry))
