"""Measurements."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import TYPE_THERMOSTAT
from .coordinator import SinopeConfigEntry, SinopeCoordinator
from .entity import SinopeEntity, SinopeRegisterEntity, async_add_when_known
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
    for subentry in entry.runtime_data.devices(TYPE_THERMOSTAT):
        async_add_entities(
            [SinopeEstimatedPower(entry.runtime_data, subentry)],
            config_subentry_id=subentry.subentry_id,
        )


class SinopeSensor(SinopeRegisterEntity, SensorEntity):
    """A measurement."""

    @property
    def native_value(self) -> float | None:
        """Return the value."""
        return self._value(self._register)


class SinopeEstimatedPower(SinopeEntity, SensorEntity):
    """The power of a thermostat, which it does not measure."""

    _attr_translation_key = "estimated_power"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, coordinator: SinopeCoordinator, subentry: ConfigSubentry
    ) -> None:
        """Set its own identity."""
        super().__init__(coordinator, subentry)
        self._attr_unique_id = f"{subentry.subentry_id}_estimated_power"

    @property
    def native_value(self) -> float | None:
        """Return the share of the connected load that is heating."""
        load = self._load()
        level = self._value(Register.HEAT_LEVEL)
        return None if load is None or level is None else round(load * level / 100)
