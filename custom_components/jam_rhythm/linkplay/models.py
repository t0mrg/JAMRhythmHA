"""Typed, validated snapshots from legacy LinkPlay status endpoints."""

import json
import re
from dataclasses import dataclass
from enum import StrEnum


class LinkPlayError(Exception):
    """LinkPlay operation failed; the message is safe to display."""


class ResponseError(LinkPlayError):
    """The firmware response was invalid or unrecognized."""


class PlayState(StrEnum):
    PLAYING = "playing"
    BUFFERING = "buffering"
    PAUSED = "paused"
    IDLE = "idle"


_ACTIVE = frozenset({PlayState.PLAYING, PlayState.BUFFERING})
_STATES = {
    "play": PlayState.PLAYING,
    "playing": PlayState.PLAYING,
    "loading": PlayState.BUFFERING,
    "buffering": PlayState.BUFFERING,
    "pause": PlayState.PAUSED,
    "paused": PlayState.PAUSED,
    "stop": PlayState.IDLE,
    "stopped": PlayState.IDLE,
    "idle": PlayState.IDLE,
}


@dataclass(frozen=True, slots=True)
class PlayerStatus:
    play_state: PlayState | None = None
    volume: int | None = None
    mute: bool | None = None
    title: str | None = None
    artist: str | None = None
    uri: str | None = None
    position_ms: int | None = None
    duration_ms: int | None = None


@dataclass(frozen=True, slots=True)
class DeviceStatus:
    identity: str
    name: str | None
    firmware: str | None
    play_state: PlayState | None
    volume: int | None
    mute: bool | None
    mac: str | None = None


def parse_fields(payload: str) -> dict[str, object]:
    """Accept JSON objects or legacy newline-delimited key/value pairs."""
    payload = payload.strip().lstrip("\ufeff").strip()
    if payload.startswith(("{", "[")):
        try:
            decoded = json.loads(payload)
        except (ValueError, RecursionError):
            decoded = None
        if isinstance(decoded, dict) and decoded:
            return {str(key).casefold(): value for key, value in decoded.items()}
        raise ResponseError("Invalid JSON status response")

    fields: dict[str, object] = {}
    for line in payload.splitlines():
        match = re.fullmatch(r"\s*([\w-]+)\s*[:=]\s*(.*?)\s*", line)
        if match:
            fields[match[1].casefold()] = match[2]
    if not fields:
        raise ResponseError("Missing status fields")
    return fields


def _text(fields: dict[str, object], *keys: str) -> str | None:
    for key in keys:
        value = fields.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _metadata(fields: dict[str, object], *keys: str) -> str | None:
    value = _text(fields, *keys)
    if value and re.fullmatch(r"(?:[0-9a-fA-F]{2})+", value):
        try:
            decoded = bytes.fromhex(value).decode("utf-8").rstrip("\x00")
        except UnicodeError:
            return value
        if decoded and decoded.isprintable():
            return decoded
    return value


def _integer(value: object, maximum: int = 2**53 - 1) -> int | None:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,16}", value.strip()):
        value = int(value)
    if type(value) is int and 0 <= value <= maximum:
        return value
    return None


def _state(fields: dict[str, object]) -> PlayState | None:
    return _STATES.get((_text(fields, "status", "playstate") or "").lower())


def _mute(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
        return value.strip().lower() == "true"
    numeric = _integer(value, 1)
    return bool(numeric) if numeric is not None else None


def parse_status(payload: str) -> DeviceStatus:
    fields = parse_fields(payload)
    uuid = _text(fields, "uuid")
    mac = _text(fields, "mac")
    normalized_mac = re.sub(r"[:-]", "", mac or "").lower()
    stable_mac = (
        normalized_mac
        if re.fullmatch(r"[a-f0-9]{12}", normalized_mac)
        and normalized_mac not in {"000000000000", "ffffffffffff"}
        else None
    )
    if uuid and re.fullmatch(r"[\da-zA-Z_.:-]{1,128}", uuid) and uuid.strip("0:-"):
        identity = f"uuid:{uuid.lower()}"
    elif stable_mac:
        identity = f"mac:{stable_mac}"
    else:
        raise ResponseError("Missing stable device identity")
    return DeviceStatus(
        identity=identity,
        name=_text(fields, "devicename"),
        firmware=_text(fields, "firmware", "firmwareversion"),
        play_state=_state(fields),
        volume=_integer(fields.get("vol", fields.get("volume")), 100),
        mute=_mute(fields.get("mute")),
        mac=stable_mac,
    )


def parse_player(payload: str) -> PlayerStatus:
    fields = parse_fields(payload)
    player = PlayerStatus(
        play_state=_state(fields),
        volume=_integer(fields.get("vol", fields.get("volume")), 100),
        mute=_mute(fields.get("mute")),
        title=_metadata(fields, "title", "track", "song"),
        artist=_metadata(fields, "artist"),
        uri=_metadata(fields, "uri", "url", "trackuri"),
        position_ms=_integer(fields.get("curpos")),
        duration_ms=_integer(fields.get("totlen")),
    )
    if player == PlayerStatus():
        raise ResponseError("Missing recognized player fields")
    return player
