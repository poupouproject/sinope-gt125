"""Settings with a list of choices."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_GATEWAY_ID, CONF_NEVIWEB_TYPE, DOMAIN
from .coordinator import SinopeConfigEntry
from .entity import SinopeRegisterEntity, async_add_when_known
from .gt125 import Register
from .neviweb import FLOOR_THERMOSTAT
from .neviweb_coordinator import NeviwebCoordinator
from .neviweb_entity import NeviwebEntity, async_add_neviweb

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class NeviwebSelectDescription(SelectEntityDescription):
    """An attribute of Neviweb that takes a few values."""

    values: dict[str, str]


def _neviweb(key: str, name: str, **values: str) -> NeviwebSelectDescription:
    return NeviwebSelectDescription(
        key=key,
        translation_key=name,
        values=values,
        options=list(values),
        entity_category=EntityCategory.CONFIG,
    )


_CYCLES = {
    "s15": "short",
    "min5": "long5min",
    "min10": "long10min",
    "min15": "long15min",
    "min20": "long20min",
    "min25": "long25min",
    "min30": "long30min",
}
AUXILIARY = "auxOutputConfig"
AUXILIARY_CYCLE = "auxOutputCycleLength"
NEVIWEB_SELECTS = (
    _neviweb("airFloorMode", "floor_mode", room="airByFloor", floor="floor"),
    _neviweb(
        AUXILIARY,
        "auxiliary",
        off="off",
        expansion="slave",
        short_cycle="shortCycle",
        long_cycle="longCycle",
    ),
    _neviweb("cycleLength", "cycle_length", **_CYCLES),
    _neviweb(AUXILIARY_CYCLE, "auxiliary_cycle_length", **_CYCLES),
    _neviweb(
        "awayMode",
        "away_mode",
        none="none",
        auto="auto",
        on="manualOn",
        off="manualOff",
    ),
)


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
    async_add_neviweb(entry, async_add_entities, NEVIWEB_SELECTS, NeviwebSelect)
    if (neviweb := entry.runtime_data.neviweb) and neviweb.location_id:
        async_add_entities([NeviwebOccupancy(neviweb, entry)])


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


class NeviwebSelect(NeviwebEntity, SelectEntity):
    """A setting of Neviweb with choices."""

    entity_description: NeviwebSelectDescription

    def __init__(
        self,
        coordinator: NeviwebCoordinator,
        subentry: ConfigSubentry,
        description: NeviwebSelectDescription,
    ) -> None:
        """Offer only what the model accepts."""
        super().__init__(coordinator, subentry, description)
        if (
            description.key == AUXILIARY
            and subentry.data.get(CONF_NEVIWEB_TYPE) == FLOOR_THERMOSTAT
        ):
            self._attr_options = ["off", "expansion"]

    @property
    def current_option(self) -> str | None:
        """Return the choice, or None for a value we don't know."""
        raw = self._raw
        if isinstance(raw, dict):  # The away mode is an action.
            value = raw.get("value")
            raw = value.get("action") if isinstance(value, dict) else None
        for option, value in self.entity_description.values.items():
            if value == raw and option in self.options:
                return option
        return None

    async def async_select_option(self, option: str) -> None:
        """Change the choice."""
        value = self.entity_description.values[option]
        key = self.entity_description.key
        if key == "awayMode":
            await self._async_write({"type": "action", "value": {"action": value}})
        elif key == AUXILIARY_CYCLE:
            known = self.coordinator.data.get(self._neviweb_id, {})
            if known.get(AUXILIARY) in ("shortCycle", "longCycle"):
                # Both must agree, without turning on what is off.
                output = "shortCycle" if value == "short" else "longCycle"
                await self._async_write(value, **{AUXILIARY: output})
            else:
                await self._async_write(value)
        else:
            await self._async_write(value)


class NeviwebOccupancy(CoordinatorEntity[NeviwebCoordinator], SelectEntity):
    """The home or away mode of the whole location, on the page of the GT125."""

    _attr_has_entity_name = True
    _attr_translation_key = "occupancy"
    _attr_options = ["home", "away"]  # noqa: RUF012

    def __init__(
        self, coordinator: NeviwebCoordinator, entry: SinopeConfigEntry
    ) -> None:
        """Put the entity on the page of the gateway."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_neviweb_occupancy"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.data[CONF_GATEWAY_ID])}
        )

    @property
    def available(self) -> bool:
        """Return False until the mode is known."""
        return super().available and self.coordinator.occupancy is not None

    @property
    def current_option(self) -> str | None:
        """Return the mode."""
        mode = self.coordinator.occupancy
        return mode if mode in self.options else None

    async def async_select_option(self, option: str) -> None:
        """Change the mode of every device."""
        await self.coordinator.async_set_occupancy(option)
