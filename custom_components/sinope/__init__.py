"""Local control of Sinopé devices through a GT125 gateway."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    CONF_API_KEY,
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.typing import ConfigType

from .const import CONF_GATEWAY_ID, DOMAIN, NEVIWEB_DOMAIN
from .coordinator import SinopeConfigEntry, SinopeCoordinator, settings_store
from .gt125 import AuthenticationFailed, GT125Client, GT125Error
from .legacy import (
    NEVIWEB_CONFIGURED,
    async_adopt_entities,
    async_check_neviweb_entities,
    async_import_yaml,
)
from .neviweb_coordinator import NeviwebCoordinator, async_forget_neviweb_issue
from .services import async_setup_services

# Version 1 was configured in YAML. Accept anything here: an old block with an
# error must not stop the entries that were already imported.
CONFIG_SCHEMA = vol.Schema({vol.Optional(DOMAIN): object}, extra=vol.ALLOW_EXTRA)

PLATFORMS = [
    Platform.CLIMATE,
    Platform.LIGHT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the services and import what version 1 left."""
    async_setup_services(hass)
    hass.data[NEVIWEB_CONFIGURED] = NEVIWEB_DOMAIN in config
    if DOMAIN in config:
        # Not awaited: the new entries wait for the end of this function.
        hass.async_create_task(async_import_yaml(hass, config[DOMAIN]))
    return True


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
    async_adopt_entities(hass, entry)
    async_check_neviweb_entities(hass, entry)
    coordinator = SinopeCoordinator(hass, entry, client, gateway.id)
    await coordinator.async_load_settings()
    entry.runtime_data = coordinator
    if CONF_PASSWORD in entry.data:
        coordinator.neviweb = NeviwebCoordinator(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    # Reading every device can take a while: do not hold up the startup.
    entry.async_create_background_task(
        hass, coordinator.async_refresh(), "sinope first refresh"
    )
    if coordinator.neviweb:
        entry.async_create_background_task(
            hass, coordinator.neviweb.async_refresh(), "sinope first neviweb refresh"
        )
    else:
        async_forget_neviweb_issue(hass, entry)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SinopeConfigEntry) -> bool:
    """Unload a gateway."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.async_save_now()
        if entry.runtime_data.neviweb:
            await entry.runtime_data.neviweb.async_close()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: SinopeConfigEntry) -> None:
    """Forget the saved settings."""
    await settings_store(hass, entry.entry_id).async_remove()


async def _async_reload(hass: HomeAssistant, entry: SinopeConfigEntry) -> None:
    """Reload when a device is added, changed or removed."""
    if entry.state is ConfigEntryState.LOADED and entry.runtime_data.importing:
        return  # The import does it once, at the end.
    await hass.config_entries.async_reload(entry.entry_id)
