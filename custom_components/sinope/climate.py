"""Thermostats."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    PRESET_AWAY,
    PRESET_NONE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import TYPE_THERMOSTAT
from .coordinator import SinopeConfigEntry
from .entity import SinopeEntity
from .gt125 import Register
from .gt125.protocol import encode_temperature, encode_uint8

PARALLEL_UPDATES = 0

MODE_OFF = 0
MODE_MANUAL = 2
MODE_AUTO = 3
MODE_AWAY = 5
# Added to the mode when the setpoint is changed until the next period.
BYPASS_FLAG = 0x80

AWAY_OFF = 0
AWAY_ON = 2

HVAC_TO_MODE = {
    HVACMode.OFF: MODE_OFF,
    HVACMode.HEAT: MODE_MANUAL,
    HVACMode.AUTO: MODE_AUTO,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SinopeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the thermostats."""
    for subentry in entry.runtime_data.devices(TYPE_THERMOSTAT):
        async_add_entities(
            [SinopeThermostat(entry.runtime_data, subentry)],
            config_subentry_id=subentry.subentry_id,
        )


class SinopeThermostat(SinopeEntity, ClimateEntity):
    """A thermostat."""

    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 0.5
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT, HVACMode.AUTO]
    _attr_preset_modes = [PRESET_NONE, PRESET_AWAY]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_OFF
        | ClimateEntityFeature.TURN_ON
    )

    @property
    def _mode(self) -> int | None:
        mode = self._value(Register.MODE)
        return None if mode is None else int(mode) & ~BYPASS_FLAG

    @property
    def current_temperature(self) -> float | None:
        """Return the room temperature."""
        return self._value(Register.ROOM_TEMPERATURE)

    @property
    def target_temperature(self) -> float | None:
        """Return the setpoint."""
        return self._value(Register.SETPOINT)

    @property
    def min_temp(self) -> float:
        """Return the lowest setpoint allowed by the thermostat."""
        value = self._value(Register.SETPOINT_MIN)
        return 5.0 if value is None else value

    @property
    def max_temp(self) -> float:
        """Return the highest setpoint allowed by the thermostat."""
        value = self._value(Register.SETPOINT_MAX)
        return 30.0 if value is None else value

    @property
    def hvac_mode(self) -> HVACMode | None:
        """Return the mode."""
        if self._mode is None:
            return None
        if self._mode == MODE_OFF:
            return HVACMode.OFF
        return HVACMode.AUTO if self._mode == MODE_AUTO else HVACMode.HEAT

    @property
    def hvac_action(self) -> HVACAction | None:
        """Return what the thermostat is doing."""
        if self._mode == MODE_OFF:
            return HVACAction.OFF
        if (level := self._value(Register.HEAT_LEVEL)) is None:
            return None
        return HVACAction.HEATING if level else HVACAction.IDLE

    @property
    def preset_mode(self) -> str | None:
        """Return whether the away setpoint is active."""
        if self._mode is None:
            return None
        return PRESET_AWAY if self._mode == MODE_AWAY else PRESET_NONE

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Change the setpoint."""
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self.coordinator.async_command(
                self._device_id, (Register.SETPOINT, encode_temperature(temperature))
            )

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Change the mode. The thermostat needs the time to run its schedule."""
        await self.coordinator.async_command(
            self._device_id,
            (Register.MODE, encode_uint8(HVAC_TO_MODE[hvac_mode])),
            send_time=hvac_mode == HVACMode.AUTO,
        )

    async def async_turn_on(self) -> None:
        """Return to the schedule."""
        await self.async_set_hvac_mode(HVACMode.AUTO)

    async def async_turn_off(self) -> None:
        """Stop heating."""
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Enter or leave the away mode."""
        await self.coordinator.async_command(
            self._device_id,
            (
                Register.AWAY,
                encode_uint8(AWAY_ON if preset_mode == PRESET_AWAY else AWAY_OFF),
            ),
            send_time=True,
        )
