"""Numeric settings."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
)
from homeassistant.const import EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import SinopeConfigEntry
from .entity import SinopeRegisterEntity, async_add_when_known
from .gt125 import Register

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SinopeNumberDescription(NumberEntityDescription):
    """A numeric register."""

    register: Register


def _setpoint(key: str, register: Register) -> SinopeNumberDescription:
    return SinopeNumberDescription(
        key=key,
        translation_key=key,
        register=register,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=5,
        native_max_value=30,
        native_step=0.5,
        entity_category=EntityCategory.CONFIG,
    )


NUMBERS = (
    _setpoint("setpoint_min", Register.SETPOINT_MIN),
    _setpoint("setpoint_max", Register.SETPOINT_MAX),
    _setpoint("setpoint_away", Register.SETPOINT_AWAY),
    SinopeNumberDescription(
        key="timer",
        translation_key="timer",
        register=Register.TIMER,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        native_min_value=0,
        native_max_value=255,
        native_step=1,
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SinopeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the numeric settings."""
    async_add_when_known(entry, async_add_entities, NUMBERS, SinopeNumber)


class SinopeNumber(SinopeRegisterEntity, NumberEntity):
    """A numeric setting."""

    @property
    def native_value(self) -> float | None:
        """Return the value."""
        return self._value(self._register)

    async def async_set_native_value(self, value: float) -> None:
        """Change the value."""
        low = self._value(Register.SETPOINT_MIN)
        high = self._value(Register.SETPOINT_MAX)
        if (
            self._register == Register.SETPOINT_MIN
            and high is not None
            and value > high
        ) or (
            self._register == Register.SETPOINT_MAX and low is not None and value < low
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="min_above_max"
            )
        await self._async_write(self._register, value)
