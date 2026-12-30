"""Take over an installation of version 1, without losing its entities.

Version 1 kept its credentials in the `sinope:` block of configuration.yaml and
its devices in one file per gateway under .storage. Both are only read: they
stay in place.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from homeassistant.config_entries import (
    SOURCE_IMPORT,
    ConfigEntry,
    ConfigSubentryData,
)
from homeassistant.const import CONF_API_KEY, CONF_HOST, CONF_TYPE, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from .const import (
    CONF_DEVICE_ID,
    CONF_GATEWAY_ID,
    CONF_SUBENTRIES,
    CONF_WATTAGE,
    DOMAIN,
    SUBENTRY_DEVICE,
    TYPE_DIMMER,
    TYPE_LIGHT,
    TYPE_LOAD_CONTROLLER,
    TYPE_THERMOSTAT,
)
from .gt125 import FrameError
from .gt125.protocol import (
    normalize_api_key,
    normalize_device_id,
    normalize_gateway_id,
)

_LOGGER = logging.getLogger(__name__)

# End of the YAML keys of each gateway, and its device file.
GATEWAYS = (("", "sinope_devices.json"), ("_2", "sinope_devices_2.json"))
KEYS = ("server", "id", "api_key")

DEVICE_TYPES = {
    10: TYPE_THERMOSTAT,
    20: TYPE_THERMOSTAT,
    21: TYPE_THERMOSTAT,
    102: TYPE_LIGHT,
    112: TYPE_DIMMER,
    120: TYPE_LOAD_CONTROLLER,
}
MAIN_PLATFORMS = {
    TYPE_THERMOSTAT: Platform.CLIMATE,
    TYPE_LIGHT: Platform.LIGHT,
    TYPE_DIMMER: Platform.LIGHT,
    TYPE_LOAD_CONTROLLER: Platform.SWITCH,
}


async def async_import_yaml(hass: HomeAssistant, config: Any) -> None:
    """Create an entry for each gateway of the YAML block not yet configured."""
    try:
        gateways = await hass.async_add_executor_job(
            _read_gateways, config, Path(hass.config.path(".storage"))
        )
    except (OSError, ValueError) as err:
        _LOGGER.error("The version 1 configuration was not imported: %s", err)
        ir.async_create_issue(
            hass,
            DOMAIN,
            "yaml_import_failed",
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key="yaml_import_failed",
            translation_placeholders={"error": str(err)},
        )
        return
    for gateway in gateways:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_IMPORT}, data=gateway
        )
        if result["type"] is FlowResultType.CREATE_ENTRY:
            _LOGGER.info(
                "Imported a gateway of version 1 with %d devices",
                len(gateway[CONF_SUBENTRIES]),
            )
    ir.async_create_issue(
        hass,
        DOMAIN,
        "yaml_imported",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="yaml_imported",
    )


def _read_gateways(config: Any, storage: Path) -> list[dict[str, Any]]:
    """Return the data of the import flows. Nothing is imported on an error."""
    if not isinstance(config, dict):
        raise ValueError("the sinope block is empty")
    gateways = []
    for suffix, file_name in GATEWAYS:
        values = {key: config.get(key + suffix) for key in KEYS}
        if suffix and not any(values.values()):
            continue
        if missing := [key + suffix for key, value in values.items() if not value]:
            raise ValueError(f"missing in the sinope block: {', '.join(missing)}")
        gateways.append(
            {
                CONF_HOST: str(values["server"]).strip(),
                CONF_GATEWAY_ID: normalize_gateway_id(str(values["id"])),
                CONF_API_KEY: normalize_api_key(str(values["api_key"])),
                CONF_SUBENTRIES: _read_devices(storage / file_name),
            }
        )
    return gateways


def _read_devices(path: Path) -> list[ConfigSubentryData]:
    """Read one JSON list per line: id, name, type and connected load."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        _LOGGER.warning("%s does not exist: no device to import", path)
        return []
    devices: dict[str, ConfigSubentryData] = {}
    # The first two lines hold the credentials and the column names.
    for line in [line for line in text.splitlines() if line.strip()][2:]:
        try:
            raw_id, name, code, *rest = json.loads(line)
            device_id = normalize_device_id(str(raw_id))
            device_type = DEVICE_TYPES[int(code)]
        except (FrameError, KeyError, TypeError, ValueError):
            _LOGGER.warning("Not imported from %s, invalid device: %s", path, line)
            continue
        data = {CONF_DEVICE_ID: device_id, CONF_TYPE: device_type}
        if rest and (wattage := str(rest[0]).strip()):
            data[CONF_WATTAGE] = wattage
        devices.setdefault(
            device_id,
            ConfigSubentryData(
                data=data,
                subentry_type=SUBENTRY_DEVICE,
                title=str(name).strip() or device_id,
                unique_id=device_id,
            ),
        )
    return list(devices.values())


@callback
def async_adopt_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Link the entities of version 1 to the devices of this entry.

    They keep their entity ID, and so their history, automations and dashboards.
    This also works for a device added by hand rather than imported.
    """
    registry = er.async_get(hass)
    # Version 1 used the Sinopé ID as unique ID and had no config entry.
    orphans = {
        (item.domain, item.unique_id.lower()): item.entity_id
        for item in registry.entities.values()
        if item.platform == DOMAIN and item.config_entry_id is None
    }
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_DEVICE:
            continue
        platform = MAIN_PLATFORMS[subentry.data[CONF_TYPE]]
        entity_id = orphans.get((platform, subentry.data[CONF_DEVICE_ID]))
        if entity_id is None or registry.async_get_entity_id(
            platform, DOMAIN, subentry.subentry_id
        ):
            continue
        # Home Assistant shows the name of the device, then that of the entity.
        # The main entity has no name of its own: the one chosen by the user
        # goes to the device, or it would be shown after the default name.
        if (item := registry.async_get(entity_id)) and item.name:
            devices = dr.async_get(hass)
            device = devices.async_get_or_create(
                config_entry_id=entry.entry_id,
                config_subentry_id=subentry.subentry_id,
                identifiers={(DOMAIN, subentry.subentry_id)},
                name=subentry.title,
            )
            devices.async_update_device(device.id, name_by_user=item.name)
        registry.async_update_entity(
            entity_id,
            name=None,
            new_unique_id=subentry.subentry_id,
            config_entry_id=entry.entry_id,
            config_subentry_id=subentry.subentry_id,
        )
        _LOGGER.info("%s was taken over from version 1", entity_id)
