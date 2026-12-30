"""Base entity."""

from __future__ import annotations

from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_DEVICE_ID, DOMAIN
from .coordinator import SinopeCoordinator
from .gt125 import Register


class SinopeEntity(CoordinatorEntity[SinopeCoordinator]):
    """The main entity of a device."""

    _attr_has_entity_name = True
    _attr_name = None

    def __init__(
        self, coordinator: SinopeCoordinator, subentry: ConfigSubentry
    ) -> None:
        """Link the entity to its device."""
        super().__init__(coordinator)
        self._device_id: str = subentry.data[CONF_DEVICE_ID]
        self._attr_unique_id = self._device_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._device_id)},
            manufacturer="Sinopé",
            name=subentry.title,
            via_device_id=coordinator.gateway_device_id,
        )

    @property
    def available(self) -> bool:
        """Return False while the device or the gateway does not answer."""
        return super().available and self._device_id in self.coordinator.data

    def _value(self, register: Register) -> float | None:
        return self.coordinator.data.get(self._device_id, {}).get(register)
