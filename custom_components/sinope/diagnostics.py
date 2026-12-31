"""Diagnostics, without the credentials."""

from __future__ import annotations

import statistics
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_API_KEY, CONF_EMAIL, CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant

from .const import CONF_GATEWAY_ID, CONF_NEVIWEB_ID, CONF_NEVIWEB_LOCATION
from .coordinator import SinopeConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SinopeConfigEntry
) -> dict[str, Any]:
    """Return what is useful to understand a problem."""
    coordinator = entry.runtime_data
    times = [round(1000 * value) for value in coordinator.read_times]
    return {
        "entry": async_redact_data(
            dict(entry.data),
            {
                CONF_API_KEY,
                CONF_EMAIL,
                CONF_GATEWAY_ID,
                CONF_HOST,
                CONF_NEVIWEB_LOCATION,
                CONF_PASSWORD,
            },
        ),
        "last_update_success": coordinator.last_update_success,
        "read_ms": {
            "count": len(times),
            "median": statistics.median(times) if times else None,
            "max": max(times, default=None),
        },
        "outdoor_temperature": bool(entry.options),
        "devices": [
            {
                "name": subentry.title,
                **subentry.data,
                "neviweb": coordinator.neviweb
                and coordinator.neviweb.data.get(subentry.data.get(CONF_NEVIWEB_ID)),
                "state": {
                    register.name.lower(): value
                    for register, value in coordinator.data.get(
                        subentry.data["device_id"], {}
                    ).items()
                },
                "saved_settings": {
                    register.name.lower(): value
                    for register, value in coordinator.saved_settings(
                        subentry.subentry_id
                    ).items()
                },
            }
            for subentry in coordinator.devices()
        ],
    }
