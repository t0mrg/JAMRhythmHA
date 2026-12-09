"""Home Assistant support for JAM Rhythm speakers."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import JamConfigEntry


async def async_setup_entry(hass: HomeAssistant, entry: JamConfigEntry) -> bool:
    """Verify speaker identity before starting the media player."""
    from .const import PLATFORMS
    from .coordinator import JamCoordinator

    coordinator = JamCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator.start_keepalive(entry)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: JamConfigEntry) -> bool:
    """Unload the media player and let HA stop the coordinator."""
    from .const import PLATFORMS

    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
