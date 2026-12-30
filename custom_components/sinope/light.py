"""Light switches and dimmers."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import ATTR_BRIGHTNESS, ColorMode, LightEntity
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import CONF_TYPE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_WATTAGE, TYPE_DIMMER, TYPE_LIGHT
from .coordinator import SinopeConfigEntry, SinopeCoordinator
from .entity import SinopeEntity
from .gt125 import Register

PARALLEL_UPDATES = 0
LAST_LEVEL = 101


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SinopeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the lights."""
    for subentry in entry.runtime_data.devices(TYPE_LIGHT, TYPE_DIMMER):
        async_add_entities(
            [SinopeLight(entry.runtime_data, subentry)],
            config_subentry_id=subentry.subentry_id,
        )


class SinopeLight(SinopeEntity, LightEntity):
    """A light switch or a dimmer."""

    _attr_name = None  # Named after the device

    def __init__(
        self, coordinator: SinopeCoordinator, subentry: ConfigSubentry
    ) -> None:
        """Choose the color mode from the device type."""
        super().__init__(coordinator, subentry)
        self._wattage: str | None = subentry.data.get(CONF_WATTAGE)
        self._dimmer = subentry.data[CONF_TYPE] == TYPE_DIMMER
        self._attr_color_mode = (
            ColorMode.BRIGHTNESS if self._dimmer else ColorMode.ONOFF
        )
        self._attr_supported_color_modes = {self._attr_color_mode}

    @property
    def is_on(self) -> bool | None:
        """Return True if the light is on."""
        value = self._value(Register.INTENSITY)
        return None if value is None else value > 0

    @property
    def brightness(self) -> int | None:
        """Return the brightness, from 0 to 255."""
        value = self._value(Register.INTENSITY)
        if value is None or not self._dimmer:
            return None
        return min(255, round(value * 255 / 100))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the attributes that the templates of version 1 may use."""
        attributes = {
            "keypad": self._keypad(),
            "event_timer": self._value(Register.TIMER),
            "wattage_override": self._wattage,
            "id": self._device_id,
        }
        if self._dimmer:
            attributes["brightness_pct"] = self._value(Register.INTENSITY)
        return attributes

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on, at the last level unless one is given."""
        level = LAST_LEVEL if self._dimmer else 100
        if ATTR_BRIGHTNESS in kwargs:
            level = max(1, round(kwargs[ATTR_BRIGHTNESS] * 100 / 255))
        await self._async_write(Register.INTENSITY, level)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self._async_write(Register.INTENSITY, 0)
