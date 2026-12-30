"""Load controllers."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import TYPE_LOAD_CONTROLLER
from .coordinator import SinopeConfigEntry
from .entity import SinopeEntity
from .gt125 import Register
from .gt125.protocol import encode_uint8

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SinopeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the load controllers."""
    for subentry in entry.runtime_data.devices(TYPE_LOAD_CONTROLLER):
        async_add_entities(
            [SinopeSwitch(entry.runtime_data, subentry)],
            config_subentry_id=subentry.subentry_id,
        )


class SinopeSwitch(SinopeEntity, SwitchEntity):
    """A load controller."""

    @property
    def is_on(self) -> bool | None:
        """Return True if the load is powered."""
        value = self._value(Register.INTENSITY)
        return None if value is None else value > 0

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Power the load."""
        await self._async_set(100)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Cut the load."""
        await self._async_set(0)

    async def _async_set(self, level: int) -> None:
        await self.coordinator.async_command(
            self._device_id, (Register.INTENSITY, encode_uint8(level))
        )
