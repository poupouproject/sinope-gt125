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
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import TYPE_THERMOSTAT
from .coordinator import SinopeConfigEntry
from .entity import SinopeEntity
from .gt125 import Register
from .neviweb_coordinator import ENERGY_DAY, ENERGY_HOUR

PARALLEL_UPDATES = 0

MODE_OFF = 0
MODE_FREEZE_PROTECT = 1
MODE_MANUAL = 2
MODE_AUTO = 3
MODE_AWAY = 5
# Added to the mode when the setpoint is changed until the next period.
BYPASS_FLAG = 0x80
PRESET_BYPASS = "temporary"
BYPASSABLE_MODES = (MODE_FREEZE_PROTECT, MODE_AUTO, MODE_AWAY)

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

    _attr_name = None  # Named after the device
    _attr_translation_key = "thermostat"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 0.5
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT, HVACMode.AUTO]  # noqa: RUF012
    _attr_preset_modes = [PRESET_NONE, PRESET_AWAY, PRESET_BYPASS]  # noqa: RUF012
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_OFF
        | ClimateEntityFeature.TURN_ON
    )

    _mode_before_away: int | None = None

    async def async_added_to_hass(self) -> None:
        """Note the mode, then follow it."""
        await super().async_added_to_hass()
        self._note_mode()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._note_mode()
        super()._handle_coordinator_update()

    def _note_mode(self) -> None:
        if self._mode not in (None, MODE_AWAY):
            self._mode_before_away = self._mode

    @property
    def _mode(self) -> int | None:
        mode = self._value(Register.MODE)
        return None if mode is None else int(mode) & ~BYPASS_FLAG

    @property
    def _bypassed(self) -> bool:
        return bool(int(self._value(Register.MODE) or 0) & BYPASS_FLAG)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the attributes that the templates of version 1 may use."""
        level = self._value(Register.HEAT_LEVEL)
        load = self._load()
        display = self._value(Register.SECOND_DISPLAY)
        backlight = self._value(Register.BACKLIGHT_IDLE)
        return {
            "heat_level": level,
            "pi_heating_demand": level,
            "wattage": load,
            "wattage_override": load,
            "keypad": self._keypad(),
            "display2": None
            if display is None
            else "Outside"
            if display
            else "Setpoint",
            "backlight_idle": None
            if backlight is None
            else "On"
            if backlight
            else "Off",
            "id": self._device_id,
            **self._neviweb_attributes(),
        }

    def _neviweb_attributes(self) -> dict[str, Any]:
        """Return the attributes that the templates for Neviweb may use."""
        neviweb = self.coordinator.neviweb
        known = neviweb.data.get(self._neviweb_id or "", {}) if neviweb else {}
        floor = known.get("floorTemperature")
        eco = known.get("shedStatus")
        attributes = {
            "floor_temperature": floor.get("value")
            if isinstance(floor, dict)
            else None,
            "sensor_mode": known.get("airFloorMode"),
            "eco_status": eco.get("temperature") if isinstance(eco, dict) else None,
            "hourly_kwh": known.get(ENERGY_HOUR),
            "daily_kwh": known.get(ENERGY_DAY),
        }
        return {key: value for key, value in attributes.items() if value is not None}

    @property
    def native_current_temperature(self) -> float | None:
        """Return the room temperature."""
        return self._value(Register.ROOM_TEMPERATURE)

    @property
    def native_target_temperature(self) -> float | None:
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
        """Return whether the away or a temporary setpoint is active."""
        if self._mode is None:
            return None
        if self._bypassed:
            return PRESET_BYPASS
        return PRESET_AWAY if self._mode == MODE_AWAY else PRESET_NONE

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Change the setpoint."""
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self._async_write(Register.SETPOINT, temperature)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Change the mode. The thermostat needs the time to run its schedule."""
        await self.coordinator.async_command(
            self._device_id,
            {Register.MODE: HVAC_TO_MODE[hvac_mode]},
            send_time=hvac_mode == HVACMode.AUTO,
        )

    async def async_turn_on(self) -> None:
        """Return to the schedule."""
        await self.async_set_hvac_mode(HVACMode.AUTO)

    async def async_turn_off(self) -> None:
        """Stop heating."""
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Enter or leave the away mode, or suspend the schedule."""
        away = AWAY_ON if preset_mode == PRESET_AWAY else AWAY_OFF
        writes = {Register.AWAY: away}
        if preset_mode == PRESET_BYPASS:
            if self._mode not in BYPASSABLE_MODES:
                return  # As in version 1: there is no schedule to suspend.
            writes[Register.MODE] = self._mode | BYPASS_FLAG
        elif preset_mode == PRESET_NONE:
            # Version 1 also wrote the mode after AWAY. Unknown if Home Assistant
            # started during the absence: leave the choice to the thermostat.
            if self._mode == MODE_AWAY and self._mode_before_away is not None:
                writes[Register.MODE] = self._mode_before_away
            elif self._bypassed and self._mode is not None:
                writes[Register.MODE] = self._mode
        await self.coordinator.async_command(self._device_id, writes, send_time=True)
