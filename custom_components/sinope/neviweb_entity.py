"""Base of the entities that Neviweb feeds."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_NEVIWEB_ID, DOMAIN
from .coordinator import SinopeConfigEntry
from .neviweb_coordinator import NeviwebCoordinator


class NeviwebEntity(CoordinatorEntity[NeviwebCoordinator]):
    """An attribute of a device. The key of the description is its name."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: NeviwebCoordinator,
        subentry: ConfigSubentry,
        description: EntityDescription,
    ) -> None:
        """Put the entity on the page of its device."""
        super().__init__(coordinator)
        self.entity_description = description
        self._neviweb_id: str = subentry.data[CONF_NEVIWEB_ID]
        self._attr_unique_id = f"{subentry.subentry_id}_neviweb_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry.subentry_id)}, name=subentry.title
        )

    @property
    def _raw(self) -> Any:
        """Return the attribute as Neviweb gives it."""
        return self.coordinator.data.get(self._neviweb_id, {}).get(
            self.entity_description.key
        )

    @property
    def available(self) -> bool:
        """Return False until the attribute is known: never write blindly."""
        return super().available and self._raw is not None

    async def _async_write(self, value: Any, **others: Any) -> None:
        await self.coordinator.async_write(
            self._neviweb_id, {self.entity_description.key: value, **others}
        )


@callback
def async_add_neviweb[D: EntityDescription](
    entry: SinopeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    descriptions: Iterable[D],
    factory: Callable[[NeviwebCoordinator, ConfigSubentry, D], NeviwebEntity],
) -> None:
    """Add each entity once Neviweb has given its attribute."""
    if (coordinator := entry.runtime_data.neviweb) is None:
        return
    waiting = [
        (subentry, description)
        for subentry in coordinator.devices()
        for description in descriptions
    ]

    @callback
    def add_known() -> None:
        for item in list(waiting):
            subentry, description = item
            known = coordinator.data.get(subentry.data[CONF_NEVIWEB_ID], {})
            if known.get(description.key) is not None:
                waiting.remove(item)
                async_add_entities(
                    [factory(coordinator, subentry, description)],
                    config_subentry_id=subentry.subentry_id,
                )

    add_known()
    entry.async_on_unload(coordinator.async_add_listener(add_known))
