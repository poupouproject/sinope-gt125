"""Base entities."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Protocol

from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import CONF_TYPE
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_DEVICE_ID, CONF_NEVIWEB_ID, CONF_WATTAGE, DOMAIN
from .coordinator import SinopeConfigEntry, SinopeCoordinator
from .gt125 import Register
from .registers import MAX_LOAD, setting_registers, state_registers


class RegisterDescription(Protocol):
    """An entity description linked to a register."""

    register: Register


def usable_load(value: object) -> float | None:
    """Return a load entered by the user; version 1 kept it as free text."""
    try:
        watts = float(str(value))
    except ValueError:
        return None
    return watts if 0 < watts <= MAX_LOAD else None


class SinopeEntity(CoordinatorEntity[SinopeCoordinator]):
    """An entity of a device.

    Its identity comes from the subentry, not from the Sinopé ID, so that it
    stays the same when a broken device is replaced.
    """

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: SinopeCoordinator, subentry: ConfigSubentry
    ) -> None:
        """Link the entity to its device."""
        super().__init__(coordinator)
        self._device_id: str = subentry.data[CONF_DEVICE_ID]
        self._entered_load = usable_load(subentry.data.get(CONF_WATTAGE))
        self._neviweb_id: str | None = subentry.data.get(CONF_NEVIWEB_ID)
        self._attr_unique_id = subentry.subentry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry.subentry_id)},
            manufacturer="Sinopé",
            name=subentry.title,
            serial_number=self._device_id,
            via_device_id=coordinator.gateway_device_id,
        )

    @property
    def available(self) -> bool:
        """Return False while the device or the gateway does not answer."""
        return super().available and self._device_id in self.coordinator.data

    def _value(self, register: Register) -> float | None:
        return self.coordinator.data.get(self._device_id, {}).get(register)

    def _load(self) -> float | None:
        """Return the connected load: the one entered, or else the device's."""
        return self._entered_load or self._value(Register.CONNECTED_LOAD)

    def _keypad(self) -> str | None:
        """Return the keypad lock as version 1 wrote it."""
        value = self._value(Register.KEYPAD_LOCK)
        return None if value is None else "Locked" if value else "Unlocked"

    async def _async_write(self, register: Register, value: float) -> None:
        await self.coordinator.async_command(self._device_id, {register: value})


class SinopeRegisterEntity(SinopeEntity):
    """A setting or a measurement on the page of a device."""

    def __init__(
        self,
        coordinator: SinopeCoordinator,
        subentry: ConfigSubentry,
        description: EntityDescription,
        register: Register,
    ) -> None:
        """Link the entity to its register."""
        super().__init__(coordinator, subentry)
        self.entity_description = description
        self._register = register
        self._attr_unique_id = f"{subentry.subentry_id}_{description.key}"

    @property
    def available(self) -> bool:
        """Return False until the value is known: never write blindly."""
        return super().available and self._value(self._register) is not None


@callback
def async_add_when_known(
    entry: SinopeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    descriptions: Iterable[RegisterDescription],
    factory: Callable[..., SinopeRegisterEntity],
) -> None:
    """Add each entity once its device has answered for its register."""
    coordinator = entry.runtime_data
    waiting = [
        (subentry, description)
        for subentry in coordinator.devices()
        for description in descriptions
        if description.register
        in (
            *state_registers(subentry.data[CONF_TYPE]),
            *setting_registers(subentry.data[CONF_TYPE]),
        )
    ]

    @callback
    def add_known() -> None:
        for item in list(waiting):
            subentry, description = item
            state = coordinator.data.get(subentry.data[CONF_DEVICE_ID], {})
            if description.register in state:
                waiting.remove(item)
                async_add_entities(
                    [factory(coordinator, subentry, description, description.register)],
                    config_subentry_id=subentry.subentry_id,
                )

    add_known()
    entry.async_on_unload(coordinator.async_add_listener(add_known))
