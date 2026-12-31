"""Configuration in the interface: gateway pairing, then devices."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import (
    CONF_API_KEY,
    CONF_HOST,
    CONF_NAME,
    CONF_PORT,
    CONF_TYPE,
    UnitOfTemperature,
)
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import selector
from homeassistant.helpers.translation import async_get_translations

from .const import (
    CONF_DEVICE_ID,
    CONF_GATEWAY_ID,
    CONF_OUTDOOR_ENTITY,
    CONF_RESTORE,
    CONF_SUBENTRIES,
    DEVICE_TYPES,
    DOMAIN,
    SUBENTRY_DEVICE,
    SUBENTRY_NEVIWEB,
    TYPE_LOAD_CONTROLLER,
    TYPE_THERMOSTAT,
)
from .discovery import async_find_gateways
from .gt125 import (
    ConnectionLost,
    FrameError,
    GT125Client,
    GT125Error,
    Register,
    Session,
    TemperatureFault,
    ping,
    request_api_key,
)
from .gt125.protocol import DEFAULT_PORT, normalize_gateway_id
from .neviweb_flow import NeviwebImportFlow
from .registers import SETTING_NAMES, decode

_LOGGER = logging.getLogger(__name__)

BUTTON_TIMEOUT = 60


@dataclass
class DetectedDevice:
    """A device whose buttons were pushed, and what it said of itself."""

    device_id: str
    type: str | None = None
    room_temperature: float | None = None
    setpoint: float | None = None


class SinopeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Pair with a gateway."""

    VERSION = 1

    def __init__(self) -> None:
        """Start with nothing known."""
        self._data: dict[str, Any] = {CONF_PORT: DEFAULT_PORT}
        self._found: str | None = None
        self._scanned = False
        self._pairing: asyncio.Task[str] | None = None
        self._pairing_failed = False

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return the kinds of items that can be added to a gateway."""
        return {
            SUBENTRY_DEVICE: DeviceSubentryFlow,
            SUBENTRY_NEVIWEB: NeviwebImportFlow,
        }

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options of a gateway."""
        return SinopeOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the address, filled in when the gateway is found, and the ID."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            try:
                gateway_id = normalize_gateway_id(user_input[CONF_GATEWAY_ID])
            except FrameError:
                errors[CONF_GATEWAY_ID] = "invalid_gateway_id"
            else:
                await self.async_set_unique_id(gateway_id)
                self._abort_if_unique_id_configured()
                if await ping(host, self._data[CONF_PORT]):
                    self._data |= {CONF_HOST: host, CONF_GATEWAY_ID: gateway_id}
                    return await self.async_step_pair()
                errors[CONF_HOST] = "cannot_connect"
        elif not self._scanned:
            self._scanned = True
            configured = {
                entry.data[CONF_HOST] for entry in self._async_current_entries()
            }
            self._found = next(
                (
                    host
                    for host in await async_find_gateways(self.hass)
                    if host not in configured
                ),
                None,
            )
        if self._pairing_failed:
            # The ID may be wrong: let the user correct it.
            self._pairing_failed = False
            errors["base"] = "pairing_failed"
        suggested = user_input or {CONF_HOST: self._found} | self._data
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_HOST): str,
                        vol.Required(CONF_GATEWAY_ID): str,
                    }
                ),
                suggested,
            ),
            errors=errors,
        )

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Take over a gateway of version 1, whose key is already known.

        The gateway is not contacted: if it is off, the entry tries again later.
        """
        data = dict(import_data)
        subentries = data.pop(CONF_SUBENTRIES)
        await self.async_set_unique_id(data[CONF_GATEWAY_ID])
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title="GT125", data=self._data | data, subentries=subentries
        )

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Wait for the WEB button."""
        if self._pairing is None:
            self._pairing = self.hass.async_create_task(
                request_api_key(
                    self._data[CONF_HOST],
                    self._data[CONF_GATEWAY_ID],
                    self._data[CONF_PORT],
                    BUTTON_TIMEOUT,
                )
            )
        if not self._pairing.done():
            return self.async_show_progress(
                step_id="pair",
                progress_action="pair",
                progress_task=self._pairing,
            )
        try:
            self._data[CONF_API_KEY] = self._pairing.result()
        except GT125Error:
            if self.source == SOURCE_REAUTH:
                return self.async_show_progress_done(next_step_id="pair_failed")
            self._pairing_failed = True
            return self.async_show_progress_done(next_step_id="user")
        finally:
            self._pairing = None
        return self.async_show_progress_done(next_step_id="finish")

    async def async_step_pair_failed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer another try to reconnect; the ID is already known."""
        if user_input is not None:
            return await self.async_step_pair()
        return self.async_show_form(step_id="pair_failed")

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save the gateway."""
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), data=self._data
            )
        return self.async_create_entry(title="GT125", data=self._data)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Pair again when the gateway refuses the key."""
        self._data = dict(entry_data)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Wait until the user is ready to push the button."""
        if user_input is not None:
            return await self.async_step_pair()
        return self.async_show_form(step_id="reauth_confirm")

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            if entry.state is not ConfigEntryState.LOADED:
                found = await ping(host, entry.data[CONF_PORT])
            else:
                # The gateway handles one connection at a time: do not compete
                # with a poll, and do not look for a gateway already in use.
                found = host == entry.data[
                    CONF_HOST
                ] or await entry.runtime_data.client.ping(host)
            if found:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_HOST: host}
                )
            errors[CONF_HOST] = "cannot_connect"
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_HOST): str}), user_input or entry.data
            ),
            errors=errors,
        )


class SinopeOptionsFlow(OptionsFlow):
    """Choose the outdoor temperature shown by the thermostats."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose an entity, or none."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Optional(CONF_OUTDOOR_ENTITY): selector.EntitySelector(
                            selector.EntitySelectorConfig(
                                filter=[
                                    {"domain": "weather"},
                                    {
                                        "domain": "sensor",
                                        "device_class": "temperature",
                                    },
                                ]
                            )
                        )
                    }
                ),
                self.config_entry.options,
            ),
        )


class DeviceSubentryFlow(ConfigSubentryFlow):
    """Add or replace a device by pushing its buttons."""

    def __init__(self) -> None:
        """Start with no device."""
        self._waiting: asyncio.Task[DetectedDevice] | None = None
        self._opening: asyncio.Task[bool] | None = None
        self._device_id: str | None = None
        self._detected: DetectedDevice | None = None
        self._not_copied: list[Register] = []

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Check that the gateway is available, then listen."""
        if self._get_entry().state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")
        return await self.async_step_wait()

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Replace a device by another one of the same type."""
        if self._get_entry().state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")
        if user_input is not None:
            return await self.async_step_wait()
        return self.async_show_form(
            step_id="reconfigure",
            description_placeholders={"name": self._get_reconfigure_subentry().title},
        )

    async def async_step_wait(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Wait for a device to announce itself."""
        if self._waiting is None or self._opening is None:
            opened = asyncio.Event()
            self._waiting = self.hass.async_create_task(
                _wait_for_device(self._get_entry().runtime_data.client, opened)
            )
            self._opening = self.hass.async_create_task(opened.wait())
        if not self._opening.done():
            # A push is missed until the session is open: do not ask for it yet.
            return self.async_show_progress(
                step_id="wait",
                progress_action="connect",
                progress_task=self._opening,
            )
        if not self._waiting.done():
            return self.async_show_progress(
                step_id="wait",
                progress_action="wait",
                progress_task=self._waiting,
            )
        try:
            self._detected = self._waiting.result()
            self._device_id = self._detected.device_id
        except (GT125Error, TimeoutError):
            return self.async_show_progress_done(next_step_id="wait_failed")
        finally:
            self._waiting = None
        return self.async_show_progress_done(next_step_id="details")

    @callback
    def async_remove(self) -> None:
        """Free the gateway when the dialog is closed."""
        for task in (self._waiting, self._opening):
            if task:
                task.cancel()

    async def async_step_wait_failed(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Offer another try."""
        if user_input is not None:
            return await self.async_step_wait()
        return self.async_show_form(step_id="wait_failed")

    async def async_step_details(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Name the device."""
        assert self._device_id and self._detected
        if any(
            subentry.unique_id == self._device_id
            for subentry in self._get_entry().subentries.values()
        ):
            return self.async_abort(reason="already_configured")
        if self.source == SOURCE_RECONFIGURE:
            return await self.async_step_replace()
        if user_input is not None:
            return self.async_create_entry(
                title=user_input[CONF_NAME],
                data={
                    CONF_DEVICE_ID: self._device_id,
                    CONF_TYPE: user_input[CONF_TYPE],
                },
                unique_id=self._device_id,
            )
        detected = self._detected
        return self.async_show_form(
            step_id="details",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_NAME): str,
                    vol.Required(
                        CONF_TYPE, default=detected.type or vol.UNDEFINED
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=DEVICE_TYPES, translation_key="device_type"
                        )
                    ),
                }
            ),
            description_placeholders={
                "device_id": self._device_id,
                "room_temperature": self._temperature(detected.room_temperature),
                "setpoint": self._temperature(detected.setpoint),
            },
        )

    def _temperature(self, celsius: float | None) -> str:
        """Return a temperature in the unit of the user."""
        if celsius is None:
            return "—"
        units = self.hass.config.units
        value = units.temperature(celsius, UnitOfTemperature.CELSIUS)
        return f"{value:.1f} {units.temperature_unit}"

    async def async_step_replace(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Copy the saved settings, then switch to the new device."""
        assert self._device_id
        entry = self._get_entry()
        subentry = self._get_reconfigure_subentry()
        if entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")
        settings = entry.runtime_data.saved_settings(subentry.subentry_id)
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                if settings and user_input[CONF_RESTORE]:
                    # On another try, only what is still missing is written.
                    self._not_copied = await entry.runtime_data.async_copy_settings(
                        self._device_id,
                        {
                            register: value
                            for register, value in settings.items()
                            if not self._not_copied or register in self._not_copied
                        },
                    )
                    if self._not_copied:
                        errors["base"] = "restore_incomplete"
            except HomeAssistantError:
                errors["base"] = "restore_failed"
            if not errors:
                return self.async_update_and_abort(
                    entry,
                    subentry,
                    unique_id=self._device_id,
                    data_updates={CONF_DEVICE_ID: self._device_id},
                    reason="replaced",
                )
        return self.async_show_form(
            step_id="replace",
            data_schema=vol.Schema(
                {vol.Required(CONF_RESTORE, default=True): bool} if settings else {}
            ),
            errors=errors,
            description_placeholders={
                "device_id": self._device_id,
                "name": subentry.title,
                "count": str(len(settings)),
                "not_copied": await self._async_names(self._not_copied),
            },
        )

    async def _async_names(self, registers: list[Register]) -> str:
        """Return the names of these settings as shown in the interface."""
        names = await async_get_translations(
            self.hass, self.hass.config.language, "entity", {DOMAIN}
        )
        return ", ".join(
            names.get(
                f"component.{DOMAIN}.entity.{SETTING_NAMES[register]}.name",
                register.name,
            )
            for register in registers
        )


async def _wait_for_device(
    client: GT125Client, opened: asyncio.Event
) -> DetectedDevice:
    """Return the next device; tell when a push will be heard."""
    try:
        async with client.session() as session:
            opened.set()
            device_id = await session.wait_for_device(BUTTON_TIMEOUT)
            return await _identify(session, device_id)
    finally:
        opened.set()  # Also after an error, so that the dialog goes on.


async def _identify(session: Session, device_id: str) -> DetectedDevice:
    """Guess the type from what the device answers.

    Its ID is enough to add it: an error here only leaves the type to the user.
    """
    detected = DetectedDevice(device_id)
    try:
        detected.room_temperature = await _read(
            session, device_id, Register.ROOM_TEMPERATURE
        )
        detected.type = TYPE_THERMOSTAT
        detected.setpoint = await _read(session, device_id, Register.SETPOINT)
    except ConnectionLost:
        return detected
    except (GT125Error, ValueError) as err:
        _LOGGER.debug("Identifying %s: %s", device_id, err)
    if detected.type is None:
        try:
            # Lights have no such measurement. Nothing tells them from dimmers.
            await _read(session, device_id, Register.POWER)
            detected.type = TYPE_LOAD_CONTROLLER
        except (GT125Error, ValueError) as err:
            _LOGGER.debug("Identifying %s: %s", device_id, err)
    return detected


async def _read(session: Session, device_id: str, register: Register) -> float | None:
    """Return a value, or None for a fault code: the device has the register."""
    raw = await session.read(device_id, register)
    try:
        return decode(register, raw)
    except TemperatureFault:
        return None
