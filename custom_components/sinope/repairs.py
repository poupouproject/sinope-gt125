"""Repairs that the user confirms."""

from __future__ import annotations

from homeassistant.components.repairs import (
    ConfirmRepairFlow,
    RepairsFlow,
    RepairsFlowResult,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .legacy import async_adopt_neviweb_entities


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, str | int | float | None] | None
) -> RepairsFlow:
    """Return the flow of an issue."""
    return NeviwebTakeoverFlow(str((data or {}).get("entry_id")))


class NeviwebTakeoverFlow(ConfirmRepairFlow):
    """Replace the local entities with those of the Neviweb integration."""

    def __init__(self, entry_id: str) -> None:
        """Remember the gateway."""
        self._entry_id = entry_id

    async def async_step_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Take over once confirmed, while the entities are not in use."""
        if user_input is None:
            return await super().async_step_confirm()
        entries = self.hass.config_entries
        entry = entries.async_get_entry(self._entry_id)
        if entry is None:
            return self.async_abort(reason="failed")
        if entry.state is not ConfigEntryState.NOT_LOADED and (
            not entry.state.recoverable
            or not await entries.async_unload(entry.entry_id)
        ):
            return self.async_abort(reason="failed")
        try:
            async_adopt_neviweb_entities(self.hass, entry)
        finally:
            await entries.async_setup(entry.entry_id)
        return self.async_create_entry(data={})
