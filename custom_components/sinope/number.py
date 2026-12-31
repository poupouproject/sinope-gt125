"""Numeric settings."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import (
    EntityCategory,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_WATTAGE, DOMAIN, TYPE_THERMOSTAT
from .coordinator import SinopeConfigEntry, SinopeCoordinator
from .entity import SinopeEntity, SinopeRegisterEntity, async_add_when_known
from .gt125 import Register
from .neviweb_entity import NeviwebEntity, async_add_neviweb
from .registers import MAX_LOAD

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class NeviwebNumberDescription(NumberEntityDescription):
    """An attribute of Neviweb. A limit can be off, which is shown as 0."""

    limit: bool = False


def _floor(key: str, name: str, *, limit: bool) -> NeviwebNumberDescription:
    return NeviwebNumberDescription(
        key=key,
        translation_key=name,
        limit=limit,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=0 if limit else 5,
        native_max_value=36,
        native_step=0.5,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
    )


NEVIWEB_NUMBERS = (
    _floor("floorSetpointMin", "floor_setpoint_min", limit=False),
    _floor("floorSetpointMax", "floor_setpoint_max", limit=False),
    _floor("floorLimitLow", "floor_limit_low", limit=True),
    _floor("floorLimitHigh", "floor_limit_high", limit=True),
    _floor("floorMaxAirTemperature", "floor_max_air", limit=True),
    NeviwebNumberDescription(
        key="wattageOverride",
        translation_key="light_load",
        device_class=NumberDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        native_min_value=0,
        native_max_value=1800,
        native_step=1,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
    ),
)
# Each minimum with its maximum.
_PAIRS = (("floorSetpointMin", "floorSetpointMax"), ("floorLimitLow", "floorLimitHigh"))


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
    async_add_neviweb(entry, async_add_entities, NEVIWEB_NUMBERS, NeviwebNumber)
    for subentry in entry.runtime_data.devices(TYPE_THERMOSTAT):
        async_add_entities(
            [SinopeEnteredLoad(entry.runtime_data, subentry)],
            config_subentry_id=subentry.subentry_id,
        )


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


class SinopeEnteredLoad(SinopeEntity, NumberEntity):
    """The load entered by the user. It is never written in the thermostat."""

    _attr_translation_key = "entered_load"
    _attr_device_class = NumberDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_native_min_value = 0
    _attr_native_max_value = MAX_LOAD
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, coordinator: SinopeCoordinator, subentry: ConfigSubentry
    ) -> None:
        """Set its own identity."""
        super().__init__(coordinator, subentry)
        self._subentry_id = subentry.subentry_id
        self._attr_unique_id = f"{subentry.subentry_id}_entered_load"

    @property
    def available(self) -> bool:
        """Return True: it does not depend on the device."""
        return True

    @property
    def native_value(self) -> float:
        """Return the load, 0 if none was entered."""
        return self._entered_load or 0

    async def async_set_native_value(self, value: float) -> None:
        """Keep the load; the entry then reloads with it."""
        entry = self.coordinator.config_entry
        subentry = entry.subentries[self._subentry_id]
        self.hass.config_entries.async_update_subentry(
            entry, subentry, data={**subentry.data, CONF_WATTAGE: int(value)}
        )


class NeviwebNumber(NeviwebEntity, NumberEntity):
    """A numeric setting of Neviweb."""

    entity_description: NeviwebNumberDescription

    def _number(self, key: str) -> float | None:
        """Return a value, 0 for a limit that is off."""
        raw = self.coordinator.data.get(self._neviweb_id, {}).get(key)
        if isinstance(raw, dict):
            raw = 0 if raw.get("status") == "off" else raw.get("value")
        try:
            return None if raw is None else float(raw)
        except (TypeError, ValueError):
            return None

    @property
    def native_value(self) -> float | None:
        """Return the value."""
        return self._number(self.entity_description.key)

    async def async_set_native_value(self, value: float) -> None:
        """Change the value."""
        key = self.entity_description.key
        if self.entity_description.limit and 0 < value < 5:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="limit_too_low"
            )
        for low, high in _PAIRS:
            if key not in (low, high):
                continue
            new = {low: self._number(low), high: self._number(high), key: value}
            if new[low] and new[high] and new[low] > new[high]:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="min_above_max"
                )
        if not self.entity_description.limit:
            await self._async_write(value)
        elif value:
            await self._async_write({"value": value, "status": "on"})
        else:
            await self._async_write({"value": None, "status": "off"})
