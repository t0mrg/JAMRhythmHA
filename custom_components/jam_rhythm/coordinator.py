"""Schedule native speaker polling through Home Assistant."""

import logging
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util.dt import utcnow

from .const import CONF_URI_ENCODING, DOMAIN, speaker_unique_id
from .linkplay import Client, Poller, Snapshot, UriEncoding

_LOGGER = logging.getLogger(__name__)

type JamConfigEntry = ConfigEntry[JamCoordinator]


class JamCoordinator(DataUpdateCoordinator[Snapshot]):
    """Keep one client and one polling loop for each loaded entry."""

    def __init__(self, hass: HomeAssistant, entry: JamConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(seconds=30),
        )
        self._unique_id = entry.unique_id
        self._identity_verified = False
        self.client = Client(entry.data[CONF_HOST], async_get_clientsession(hass))
        self.encoding = UriEncoding(entry.data.get(CONF_URI_ENCODING, UriEncoding.HEX))
        self.poller = Poller(self.client)
        self.supports_volume = False
        self.supports_mute = False
        self.position_updated_at: datetime | None = None

    async def _async_update_data(self) -> Snapshot:
        snapshot = await self.poller.refresh()
        self.update_interval = timedelta(seconds=self.poller.interval)
        if not snapshot.available:
            self._identity_verified = False
            raise UpdateFailed("Speaker did not answer either status command")
        if snapshot.status is not None:
            self._identity_verified = speaker_unique_id(snapshot.status.identity) == self._unique_id
        if not self._identity_verified:
            self.update_interval = timedelta(seconds=30)
            raise UpdateFailed("Configured speaker identity could not be verified")
        self.supports_volume |= snapshot.volume is not None
        self.supports_mute |= snapshot.mute is not None
        self.position_updated_at = (
            utcnow() if snapshot.player and snapshot.player.position_ms is not None else None
        )
        return snapshot
