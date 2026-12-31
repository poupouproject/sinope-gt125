"""Load controllers and on/off settings."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import TYPE_LOAD_CONTROLLER
from .coordinator import SinopeConfigEntry
from .entity import SinopeEntity, SinopeRegisterEntity, async_add_when_known
from .gt125 import Register
from .neviweb_entity import NeviwebEntity, async_add_neviweb

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class NeviwebSwitchDescription(SwitchEntityDescription):
    """An on/off attribute of Neviweb, with what to write."""

    on: Any
    off: Any


NEVIWEB_SWITCHES = (
    NeviwebSwitchDescription(
        key="shedStatus",
        translation_key="eco",
        on={"temperature": 1, "power": 0, "optOut": 0},
        off={"temperature": 0, "power": 0, "optOut": 0},
        entity_category=EntityCategory.CONFIG,
    ),
    NeviwebSwitchDescription(
        key="shedDayPlanningStatus",
        translation_key="eco",
        on="planned",
        off="none",
        entity_category=EntityCategory.CONFIG,
    ),
)


@dataclass(frozen=True, kw_only=True)
class SinopeSwitchDescription(SwitchEntityDescription):
    """An on/off register."""

    register: Register


SETTINGS = (
    SinopeSwitchDescription(
        key="keypad_lock",
        translation_key="keypad_lock",
        register=Register.KEYPAD_LOCK,
        entity_category=EntityCategory.CONFIG,
    ),
    SinopeSwitchDescription(
        key="early_start",
        translation_key="early_start",
        register=Register.EARLY_START,
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SinopeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the load controllers and the on/off settings."""
    async_add_when_known(entry, async_add_entities, SETTINGS, SinopeSettingSwitch)
    async_add_neviweb(entry, async_add_entities, NEVIWEB_SWITCHES, NeviwebSwitch)
    for subentry in entry.runtime_data.devices(TYPE_LOAD_CONTROLLER):
        async_add_entities(
            [SinopeSwitch(entry.runtime_data, subentry)],
            config_subentry_id=subentry.subentry_id,
        )


class SinopeSwitch(SinopeEntity, SwitchEntity):
    """A load controller."""

    _attr_name = None  # Named after the device

    @property
    def is_on(self) -> bool | None:
        """Return True if the load is powered."""
        value = self._value(Register.INTENSITY)
        return None if value is None else value > 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the attributes that the templates of version 1 may use."""
        return {
            "current_power_w": self._value(Register.POWER),
            "wattage": self._value(Register.CONNECTED_LOAD),
            "event timer": self._value(Register.TIMER),
            "keypad": self._keypad(),
            "id": self._device_id,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Power the load."""
        await self._async_write(Register.INTENSITY, 100)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Cut the load."""
        await self._async_write(Register.INTENSITY, 0)


class SinopeSettingSwitch(SinopeRegisterEntity, SwitchEntity):
    """An on/off setting."""

    @property
    def is_on(self) -> bool | None:
        """Return True if the setting is enabled."""
        value = self._value(self._register)
        return None if value is None else value > 0

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the setting."""
        await self._async_write(self._register, 1)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the setting."""
        await self._async_write(self._register, 0)


class NeviwebSwitch(NeviwebEntity, SwitchEntity):
    """An on/off setting of Neviweb."""

    entity_description: NeviwebSwitchDescription

    @property
    def is_on(self) -> bool:
        """Return True if the setting is enabled."""
        raw = self._raw
        if isinstance(raw, dict):
            return raw.get("temperature") in (1, "on")
        return raw == self.entity_description.on

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the setting."""
        await self._async_write(self.entity_description.on)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the setting."""
        await self._async_write(self.entity_description.off)
