"""Schedule native speaker polling through Home Assistant."""

import asyncio
import logging
from datetime import datetime, timedelta
from time import monotonic

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util.dt import utcnow
from icmplib import ICMPLibError, async_ping  # type: ignore[import-untyped]

from .const import (
    CONF_PERIODIC_PING,
    CONF_URI_ENCODING,
    CONF_WAKE_ON_FAILURE,
    DOMAIN,
    speaker_unique_id,
)
from .linkplay import Client, Poller, Snapshot, UriEncoding

_LOGGER = logging.getLogger(__name__)
_KEEPALIVE_INTERVAL = timedelta(seconds=15)
_PING_COOLDOWN = 10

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
        self._host: str = entry.data[CONF_HOST]
        self._last_ping = float("-inf")
        self.wake_on_failure = entry.options.get(CONF_WAKE_ON_FAILURE, False)
        self.periodic_ping = entry.options.get(CONF_PERIODIC_PING, False)
        session = async_get_clientsession(hass)
        self.client = (
            Client(self._host, session, before_read_retry=self._async_ping)
            if self.wake_on_failure
            else Client(self._host, session)
        )
        self.encoding = UriEncoding(entry.data.get(CONF_URI_ENCODING, UriEncoding.HEX))
        self.poller = Poller(self.client)
        self.supports_volume = False
        self.supports_mute = False
        self.position_updated_at: datetime | None = None

    def start_keepalive(self, entry: JamConfigEntry) -> None:
        """Schedule pings independently of HTTP polling and cancel on unload."""
        if not self.periodic_ping:
            return

        @callback
        def keepalive(_now: datetime) -> None:
            entry.async_create_background_task(self.hass, self._async_ping(), "JAM Rhythm ping")

        entry.async_on_unload(
            async_track_time_interval(
                self.hass, keepalive, _KEEPALIVE_INTERVAL, cancel_on_shutdown=True
            )
        )

    async def _async_ping(self) -> None:
        now = monotonic()
        if now - self._last_ping < _PING_COOLDOWN:
            return
        self._last_ping = now
        try:
            async with asyncio.timeout(2):
                await async_ping(self._host, count=1, timeout=1, privileged=False)
        except (ICMPLibError, OSError):
            _LOGGER.debug("Could not send ICMP to the configured speaker")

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
