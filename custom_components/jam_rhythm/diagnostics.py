"""Return an allowlist of status fields safe to share in a bug report."""

from homeassistant.core import HomeAssistant

from .coordinator import JamConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: JamConfigEntry
) -> dict[str, object]:
    """Exclude configuration, device identifiers, media metadata and network data."""
    coordinator = getattr(entry, "runtime_data", None)
    if coordinator is None:
        return {"available": False}
    interval = coordinator.update_interval
    details = (
        coordinator.data.diagnostics() if coordinator.last_update_success else {"available": False}
    )
    return {
        **details,
        "poll_interval_seconds": interval.total_seconds() if interval is not None else None,
    }
