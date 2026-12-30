"""Measurements."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SinopeConfigEntry
from .entity import SinopeRegisterEntity, async_add_when_known
from .gt125 import Register

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SinopeSensorDescription(SensorEntityDescription):
    """A register to show."""

    register: Register


SENSORS = (
    SinopeSensorDescription(
        key="heat_level",
        translation_key="heat_level",
        register=Register.HEAT_LEVEL,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SinopeSensorDescription(
        key="connected_load",
        translation_key="connected_load",
        register=Register.CONNECTED_LOAD,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SinopeSensorDescription(
        key="power",
        register=Register.POWER,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SinopeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the measurements."""
    async_add_when_known(entry, async_add_entities, SENSORS, SinopeSensor)


class SinopeSensor(SinopeRegisterEntity, SensorEntity):
    """A measurement."""

    @property
    def native_value(self) -> float | None:
        """Return the value."""
        return self._value(self._register)
