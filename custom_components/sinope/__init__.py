"""Local control of Sinopé devices through a GT125 gateway."""

from __future__ import annotations

from homeassistant.const import CONF_API_KEY, CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr

from .const import CONF_GATEWAY_ID, DOMAIN
from .coordinator import SinopeConfigEntry, SinopeCoordinator, settings_store
from .gt125 import AuthenticationFailed, GT125Client, GT125Error

PLATFORMS = [
    Platform.CLIMATE,
    Platform.LIGHT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup_entry(hass: HomeAssistant, entry: SinopeConfigEntry) -> bool:
    """Set up a gateway and its devices."""
    client = GT125Client(
        entry.data[CONF_HOST],
        entry.data[CONF_GATEWAY_ID],
        entry.data[CONF_API_KEY],
        entry.data[CONF_PORT],
    )
    try:
        async with client.session():
            pass
    except AuthenticationFailed as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except GT125Error as err:
        raise ConfigEntryNotReady(str(err)) from err

    gateway = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.data[CONF_GATEWAY_ID])},
        manufacturer="Sinopé",
        model="GT125",
        name="GT125",
    )
    coordinator = SinopeCoordinator(hass, entry, client, gateway.id)
    await coordinator.async_load_settings()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    # Reading every device can take a while: do not hold up the startup.
    entry.async_create_background_task(
        hass, coordinator.async_refresh(), "sinope first refresh"
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SinopeConfigEntry) -> bool:
    """Unload a gateway."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.async_save_now()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: SinopeConfigEntry) -> None:
    """Forget the saved settings."""
    await settings_store(hass, entry.entry_id).async_remove()


async def _async_reload(hass: HomeAssistant, entry: SinopeConfigEntry) -> None:
    """Reload when a device is added, changed or removed."""
    await hass.config_entries.async_reload(entry.entry_id)
