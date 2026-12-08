"""Expose JAM Rhythm transport and volume as a Home Assistant media player."""

from collections.abc import Awaitable, Callable
from datetime import datetime
from functools import partial
from typing import Any

from homeassistant.components import media_source
from homeassistant.components.media_player import MediaPlayerEntity
from homeassistant.components.media_player.browse_media import async_process_play_media_url
from homeassistant.components.media_player.const import (
    MediaPlayerDeviceClass,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.components.media_source.error import MediaSourceError
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DEFAULT_NAME, DOMAIN
from .coordinator import JamConfigEntry, JamCoordinator
from .linkplay import (
    CommandRejected,
    LinkPlayError,
    PlaybackUnconfirmed,
    PlayState,
    ResponseError,
    TransportError,
)

_STATES = {
    PlayState.PLAYING: MediaPlayerState.PLAYING,
    PlayState.BUFFERING: MediaPlayerState.BUFFERING,
    PlayState.PAUSED: MediaPlayerState.PAUSED,
    PlayState.IDLE: MediaPlayerState.IDLE,
}
_TRANSPORT = (
    MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.PLAY_MEDIA
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JamConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one player for the speaker."""
    async_add_entities([JamMediaPlayer(entry)])


class JamMediaPlayer(CoordinatorEntity[JamCoordinator], MediaPlayerEntity):
    """Control a speaker over the native HTTP API."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.SPEAKER

    def __init__(self, entry: JamConfigEntry) -> None:
        super().__init__(entry.runtime_data)
        assert entry.unique_id is not None
        self._attr_unique_id = entry.unique_id
        status = self.coordinator.data.status
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id)},
            name=entry.title,
            manufacturer="JAM Audio",
            model=DEFAULT_NAME,
            sw_version=status.firmware if status else None,
        )

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        features = _TRANSPORT
        if self.coordinator.supports_volume:
            features |= MediaPlayerEntityFeature.VOLUME_SET
        if self.coordinator.supports_mute:
            features |= MediaPlayerEntityFeature.VOLUME_MUTE
        return features

    @property
    def state(self) -> MediaPlayerState | None:
        state = self.coordinator.data.play_state
        return _STATES[state] if state else None

    @property
    def volume_level(self) -> float | None:
        volume = self.coordinator.data.volume
        return volume / 100 if volume is not None else None

    @property
    def is_volume_muted(self) -> bool | None:
        return self.coordinator.data.mute

    @property
    def media_title(self) -> str | None:
        player = self.coordinator.data.player
        return player.title if player else None

    @property
    def media_artist(self) -> str | None:
        player = self.coordinator.data.player
        return player.artist if player else None

    @property
    def media_content_type(self) -> MediaType | None:
        return (
            MediaType.MUSIC
            if self.state
            in {
                MediaPlayerState.PLAYING,
                MediaPlayerState.BUFFERING,
                MediaPlayerState.PAUSED,
            }
            else None
        )

    @property
    def media_duration(self) -> int | None:
        player = self.coordinator.data.player
        if player and player.duration_ms is not None:
            return player.duration_ms // 1000
        return None

    @property
    def media_position(self) -> int | None:
        player = self.coordinator.data.player
        if player and player.position_ms is not None:
            return player.position_ms // 1000
        return None

    @property
    def media_position_updated_at(self) -> datetime | None:
        return self.coordinator.position_updated_at

    async def async_media_play(self) -> None:
        await self._async_command(self.coordinator.client.play)

    async def async_media_pause(self) -> None:
        await self._async_command(self.coordinator.client.pause)

    async def async_media_stop(self) -> None:
        await self._async_command(self.coordinator.client.stop)

    async def async_set_volume_level(self, volume: float) -> None:
        await self._async_command(partial(self.coordinator.client.set_volume, round(volume * 100)))

    async def async_mute_volume(self, mute: bool) -> None:
        await self._async_command(partial(self.coordinator.client.set_mute, mute))

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """Resolve HA media sources and send an HTTP(S) URL to the speaker."""
        if not media_id:
            raise HomeAssistantError("A media URL is required")
        try:
            if media_source.is_media_source_id(media_id):
                media_id = (
                    await media_source.async_resolve_media(self.hass, media_id, self.entity_id)
                ).url
            playback_url = async_process_play_media_url(self.hass, media_id)
        except (MediaSourceError, ValueError):
            raise HomeAssistantError("The media URL could not be resolved") from None
        await self._async_command(
            partial(self.coordinator.client.play_uri, playback_url, self.coordinator.encoding)
        )

    async def _async_command(self, operation: Callable[[], Awaitable[None]]) -> None:
        if not self.available:
            raise HomeAssistantError("The speaker is unavailable")
        try:
            await operation()
        except PlaybackUnconfirmed:
            raise HomeAssistantError(
                "The speaker acknowledged the play command, but its status did not confirm "
                "new playback. Listen for audio before retrying"
            ) from None
        except CommandRejected:
            raise HomeAssistantError("The speaker rejected the command") from None
        except TransportError:
            raise HomeAssistantError("The speaker's HTTP command request failed") from None
        except ResponseError:
            raise HomeAssistantError(
                "The speaker returned an unexpected command response"
            ) from None
        except ValueError:
            raise HomeAssistantError(
                "The command arguments are invalid for the selected settings"
            ) from None
        except LinkPlayError:
            raise HomeAssistantError("The speaker command failed") from None
        finally:
            await self.coordinator.async_request_refresh()
