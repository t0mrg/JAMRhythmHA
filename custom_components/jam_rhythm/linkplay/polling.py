"""Adaptive status collection with independent endpoint health."""

import asyncio
from dataclasses import dataclass

from .client import Client, UriEncoding
from .models import _ACTIVE, DeviceStatus, LinkPlayError, PlayerStatus, PlayState


@dataclass(frozen=True, slots=True)
class Snapshot:
    status: DeviceStatus | None
    player: PlayerStatus | None
    confirmed_encoding: UriEncoding | None = None

    @property
    def available(self) -> bool:
        return self.status is not None or self.player is not None

    @property
    def play_state(self) -> PlayState | None:
        if self.player and self.player.play_state is not None:
            return self.player.play_state
        return self.status.play_state if self.status else None

    @property
    def volume(self) -> int | None:
        if self.player and self.player.volume is not None:
            return self.player.volume
        return self.status.volume if self.status else None

    @property
    def mute(self) -> bool | None:
        if self.player and self.player.mute is not None:
            return self.player.mute
        return self.status.mute if self.status else None

    def diagnostics(self) -> dict[str, object]:
        """Allowlist bounded data. Device-supplied strings are excluded."""
        return {
            "available": self.available,
            "status_ok": self.status is not None,
            "player_status_ok": self.player is not None,
            "play_state": self.play_state,
            "volume": self.volume,
            "mute": self.mute,
            "confirmed_uri_encoding": self.confirmed_encoding,
        }


class Poller:
    """Collect status once per refresh, with no request overlap per client."""

    def __init__(self, client: Client) -> None:
        self.client = client
        self._lock = asyncio.Lock()
        self._failures = 0
        self.interval = 30

    async def refresh(self) -> Snapshot:
        async with self._lock:
            try:
                status = await self.client.get_status()
            except LinkPlayError:
                status = None
            try:
                player = await self.client.get_player_status()
            except LinkPlayError:
                player = None
            snapshot = Snapshot(status, player, self.client.confirmed_encoding)
            self._failures = 0 if snapshot.available else min(self._failures + 1, 2)
            if self._failures:
                self.interval = 30 * self._failures
            else:
                self.interval = 5 if snapshot.play_state in _ACTIVE else 30
            return snapshot
