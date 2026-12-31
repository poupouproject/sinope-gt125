"""Measurements."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import TYPE_THERMOSTAT
from .coordinator import SinopeConfigEntry, SinopeCoordinator
from .entity import SinopeEntity, SinopeRegisterEntity, async_add_when_known
from .gt125 import Register
from .neviweb_coordinator import ENERGY_DAY, ENERGY_HOUR
from .neviweb_entity import NeviwebEntity, async_add_neviweb

PARALLEL_UPDATES = 0

NEVIWEB_SENSORS = (
    SensorEntityDescription(
        key="floorTemperature",
        translation_key="floor_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key=ENERGY_DAY,
        translation_key="energy_day",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    SensorEntityDescription(
        key=ENERGY_HOUR,
        translation_key="energy_hour",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SensorEntityDescription(
        key="floorSensorType",
        translation_key="floor_sensor_type",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="pumpProtection",
        translation_key="pump_protection",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="rssi",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
)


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
    async_add_neviweb(entry, async_add_entities, NEVIWEB_SENSORS, NeviwebSensor)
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


class NeviwebSensor(NeviwebEntity, SensorEntity):
    """A measurement of Neviweb."""

    @property
    def native_value(self) -> Any:
        """Return the value, None for a faulty probe."""
        raw = self._raw
        if not isinstance(raw, dict):
            return raw
        if self.entity_description.key == "pumpProtection":
            return raw.get("duration")
        return None if raw.get("error") else raw.get("value")

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return how often the pump runs."""
        if self.entity_description.key == "pumpProtection" and isinstance(
            self._raw, dict
        ):
            return {"frequency": self._raw.get("frequency")}
        return None
