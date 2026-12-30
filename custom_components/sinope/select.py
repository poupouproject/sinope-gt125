"""Settings with a list of choices."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SinopeConfigEntry
from .entity import SinopeRegisterEntity, async_add_when_known
from .gt125 import Register

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SinopeSelectDescription(SelectEntityDescription):
    """A register that takes a few values."""

    register: Register
    values: dict[str, int]


def _select(key: str, register: Register, **values: int) -> SinopeSelectDescription:
    return SinopeSelectDescription(
        key=key,
        translation_key=key,
        register=register,
        values=values,
        options=list(values),
        entity_category=EntityCategory.CONFIG,
    )


SELECTS = (
    _select("backlight", Register.BACKLIGHT_IDLE, on_demand=0, always_on=100),
    _select("second_display", Register.SECOND_DISPLAY, setpoint=0, outdoor=1),
    _select("temperature_format", Register.TEMPERATURE_FORMAT, celsius=0, fahrenheit=1),
    _select("time_format", Register.TIME_FORMAT, h24=0, h12=1),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SinopeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the settings with choices."""
    async_add_when_known(entry, async_add_entities, SELECTS, SinopeSelect)


class SinopeSelect(SinopeRegisterEntity, SelectEntity):
    """A setting with choices."""

    entity_description: SinopeSelectDescription

    @property
    def current_option(self) -> str | None:
        """Return the choice, or None for a value we don't know."""
        value = self._value(self._register)
        for option, code in self.entity_description.values.items():
            if code == value:
                return option
        return None

    async def async_select_option(self, option: str) -> None:
        """Change the choice."""
        await self._async_write(self._register, self.entity_description.values[option])
