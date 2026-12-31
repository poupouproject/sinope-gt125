"""Import the devices of a gateway from Neviweb."""

from __future__ import annotations

import asyncio
import logging
from types import MappingProxyType
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntryState,
    ConfigSubentry,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, CONF_TYPE
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .const import (
    CONF_DEVICE_ID,
    CONF_DEVICES,
    CONF_GATEWAY_ID,
    CONF_NEVIWEB_ID,
    CONF_NEVIWEB_LOCATION,
    CONF_NEVIWEB_TYPE,
    CONF_STAY_CONNECTED,
    CONF_WATTAGE,
    SUBENTRY_DEVICE,
)
from .entity import usable_load
from .neviweb import (
    NeviwebAuthError,
    NeviwebClient,
    NeviwebDevice,
    NeviwebError,
    NeviwebTooManySessions,
)

_LOGGER = logging.getLogger(__name__)

# What to forget to disconnect from Neviweb.
ACCOUNT_KEYS = (CONF_EMAIL, CONF_PASSWORD, CONF_NEVIWEB_LOCATION)


class NeviwebImportFlow(ConfigSubentryFlow):
    """Add every device at once, without pushing their buttons.

    The account is saved only if the user wants to stay connected.
    """

    def __init__(self) -> None:
        """Start with no device."""
        self._email = ""
        self._password = ""
        self._stay_connected = True
        self._reading: asyncio.Task[list[NeviwebDevice]] | None = None
        self._devices: dict[str, NeviwebDevice] = {}
        self._silent: list[str] = []
        self._error: str | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Ask for the account."""
        if self._get_entry().state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")
        if user_input is not None:
            self._email = user_input[CONF_EMAIL].strip()
            self._password = user_input[CONF_PASSWORD]
            self._stay_connected = user_input[CONF_STAY_CONNECTED]
            self._reading = self.hass.async_create_task(
                self._async_read(self._email, self._password)
            )
            # Always wait first, even for an immediate answer: Home Assistant would
            # give this same input to the step that follows.
            return self._show_reading(self._reading)
        errors = {"base": self._error} if self._error else {}
        self._error = None
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_EMAIL): selector.TextSelector(
                            selector.TextSelectorConfig(
                                type=selector.TextSelectorType.EMAIL,
                                autocomplete="username",
                            )
                        ),
                        vol.Required(CONF_PASSWORD): selector.TextSelector(
                            selector.TextSelectorConfig(
                                type=selector.TextSelectorType.PASSWORD,
                                autocomplete="current-password",
                            )
                        ),
                        vol.Required(CONF_STAY_CONNECTED, default=True): bool,
                    }
                ),
                {
                    CONF_EMAIL: self._email,
                    CONF_STAY_CONNECTED: self._stay_connected,
                },
            ),
            errors=errors,
        )

    async def _async_read(self, email: str, password: str) -> list[NeviwebDevice]:
        # A session of its own: its cookies must not mix with others.
        session = async_create_clientsession(self.hass, auto_cleanup=False)
        client = NeviwebClient(session)
        try:
            await client.login(email, password)
            devices = await client.devices(self._get_entry().data[CONF_GATEWAY_ID])
        finally:
            await client.logout()
            session.detach()
        self._silent = client.silent
        return devices

    @callback
    def _show_reading(self, task: asyncio.Task[Any]) -> SubentryFlowResult:
        return self.async_show_progress(
            step_id="read", progress_action="read", progress_task=task
        )

    async def async_step_read(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Wait for Neviweb: it asks each device in turn."""
        assert self._reading
        if not self._reading.done():
            return self._show_reading(self._reading)
        try:
            devices = self._reading.result()
        except NeviwebAuthError:
            self._error = "invalid_auth"
        except NeviwebTooManySessions:
            self._error = "too_many_sessions"
        except NeviwebError as err:
            _LOGGER.warning("The import from Neviweb failed: %s", err)
            self._error = "neviweb_failed"
        else:
            self._devices = {device.device_id: device for device in devices}
            if not self._devices:
                self._error = "neviweb_failed" if self._silent else "no_devices"
        return self.async_show_progress_done(
            next_step_id="user" if self._error else "devices"
        )

    @callback
    def async_remove(self) -> None:
        """Stop reading when the dialog is closed."""
        if self._reading:
            self._reading.cancel()

    async def async_step_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Choose the devices to add, and complete those already there."""
        entry = self._get_entry()
        if entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")
        known = {subentry.unique_id: subentry for subentry in entry.subentries.values()}
        new = [device for key, device in self._devices.items() if key not in known]
        if new and user_input is None:
            return self.async_show_form(
                step_id="devices",
                data_schema=vol.Schema(
                    {
                        vol.Optional(
                            CONF_DEVICES, default=[device.device_id for device in new]
                        ): selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=[
                                    selector.SelectOptionDict(
                                        value=device.device_id,
                                        label=f"{device.name} ({device.device_id})",
                                    )
                                    for device in new
                                ],
                                multiple=True,
                                mode=selector.SelectSelectorMode.LIST,
                            )
                        )
                    }
                ),
            )
        chosen = (user_input or {}).get(CONF_DEVICES, [])
        # Every change below would reload the entry: do it once, at the end.
        entry.runtime_data.importing = True
        completed = 0
        for device_id, device in self._devices.items():
            identity = {
                CONF_NEVIWEB_ID: device.neviweb_id,
                CONF_NEVIWEB_TYPE: device.code,
            }
            data: dict[str, Any] = dict(identity)
            if device.load:
                data[CONF_WATTAGE] = device.load
            if subentry := known.get(device_id):
                # What the user has already entered wins, if it is usable.
                kept = dict(subentry.data)
                if usable_load(kept.get(CONF_WATTAGE)) is None and device.load:
                    kept.pop(CONF_WATTAGE, None)
                completed += self.hass.config_entries.async_update_subentry(
                    entry,
                    subentry,
                    data={
                        **data,
                        **kept,
                        **identity,
                    },
                )
            elif device_id in chosen:
                self.hass.config_entries.async_add_subentry(
                    entry,
                    ConfigSubentry(
                        data=MappingProxyType(
                            {CONF_DEVICE_ID: device_id, CONF_TYPE: device.type, **data}
                        ),
                        subentry_type=SUBENTRY_DEVICE,
                        title=device.name,
                        unique_id=device_id,
                    ),
                )
        account = {
            key: value for key, value in entry.data.items() if key not in ACCOUNT_KEYS
        }
        if self._stay_connected:
            account[CONF_EMAIL] = self._email
            account[CONF_PASSWORD] = self._password
            account[CONF_NEVIWEB_LOCATION] = next(
                device.location_id for device in self._devices.values()
            )
        self.hass.config_entries.async_update_entry(entry, data=account)
        self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_abort(
            reason="imported_partly" if self._silent else "imported",
            description_placeholders={
                "added": str(len(chosen)),
                "completed": str(completed),
                "silent": ", ".join(self._silent),
            },
        )
