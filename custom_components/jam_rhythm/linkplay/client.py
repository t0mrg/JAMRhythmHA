"""Asynchronous client for a single LinkPlay speaker."""

import asyncio
import math
import re
from collections.abc import Awaitable, Callable
from enum import StrEnum
from ipaddress import IPv4Address
from typing import TypeVar
from urllib.parse import quote, urlsplit

import aiohttp
from yarl import URL

from .models import (
    _ACTIVE,
    DeviceStatus,
    LinkPlayError,
    PlayerStatus,
    PlayState,
    ResponseError,
    parse_fields,
    parse_player,
    parse_status,
)

_T = TypeVar("_T")
_MAX_BODY = 64 * 1024


class UriEncoding(StrEnum):
    HEX = "hex"
    PLAIN = "plain"
    PERCENT = "percent"


class TransportError(LinkPlayError):
    """A request failed before a valid response was received."""


class CommandRejected(LinkPlayError):
    """The speaker explicitly rejected the command."""


class PlaybackUnconfirmed(LinkPlayError):
    """A command was acknowledged but fresh playback was not observed."""


def uri_command(uri: str, encoding: UriEncoding) -> str:
    invalid = False
    try:
        parsed = urlsplit(uri)
        invalid = not (
            parsed.scheme in {"http", "https"}
            and parsed.hostname
            and parsed.username is None
            and parsed.password is None
            and "#" not in uri
            and (parsed.port is None or parsed.port > 0)
        )
    except ValueError:
        invalid = True
    if invalid or any(character.isspace() or ord(character) < 32 for character in uri):
        raise ValueError("Expected an HTTP(S) media URL without credentials or a fragment")
    if encoding == UriEncoding.HEX:
        value = uri.encode("utf-8").hex()
    elif encoding == UriEncoding.PERCENT:
        value = quote(uri, safe="")
    elif encoding == UriEncoding.PLAIN:
        if not re.fullmatch(r"[A-Za-z0-9:/?=._~%+,;@!$()*'\[\]-]+", uri):
            raise ValueError("Plain URI encoding cannot safely carry this media URL")
        value = uri
    else:
        raise ValueError("Unknown media URL encoding")
    return f"setPlayerCmd:play:{value}"


class Client:
    """Share one instance per speaker across polling and commands."""

    def __init__(
        self,
        host: str,
        session: aiohttp.ClientSession,
        *,
        timeout: float = 2,
        read_retries: int = 1,
        port: int = 80,
        before_read_retry: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.host = str(IPv4Address(host))
        if not math.isfinite(timeout) or not 0 < timeout <= 10 or not 0 <= read_retries <= 2:
            raise ValueError("Invalid LinkPlay retry or timeout limits")
        self._endpoint = URL.build(scheme="http", host=self.host, port=port, path="/httpapi.asp")
        self._session = session
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._read_retries = read_retries
        self._before_read_retry = before_read_retry
        self._lock = asyncio.Lock()
        self.confirmed_encoding: UriEncoding | None = None

    async def _request(self, command: str) -> str:
        # Preserve firmware wire syntax, including the deliberate single %-encoding.
        url = URL(f"{self._endpoint}?command={command}", encoded=True)
        sent = False

        async def send_once(
            request: aiohttp.ClientRequest, handler: aiohttp.ClientHandlerType
        ) -> aiohttp.ClientResponse:
            # aiohttp treats GET as idempotent, including LinkPlay's mutating GETs.
            nonlocal sent
            if sent:
                raise TransportError("Speaker disconnected before acknowledging request")
            sent = True
            return await handler(request)

        try:
            async with self._session.get(
                url,
                timeout=self._timeout,
                allow_redirects=False,
                raise_for_status=False,
                auto_decompress=False,
                headers={"Accept-Encoding": "identity"},
                middlewares=(send_once,),
            ) as response:
                if response.status in {408, 429} or response.status >= 500:
                    raise TransportError("Transient speaker HTTP failure")
                if response.status != 200:
                    raise ResponseError("Unexpected speaker HTTP status")
                body = await response.content.readexactly(_MAX_BODY + 1)
        except asyncio.IncompleteReadError as error:
            body = error.partial
        except (TimeoutError, aiohttp.ClientError):
            raise TransportError("Speaker HTTP request failed") from None
        if len(body) > _MAX_BODY:
            raise ResponseError("Speaker HTTP response exceeded size limit")
        # Some firmware replies contain legacy Latin-1 device names.
        try:
            return body.decode("utf-8-sig")
        except UnicodeDecodeError:
            return body.decode("latin-1")

    async def _read(self, command: str, parser: Callable[[str], _T]) -> _T:
        for attempt in range(self._read_retries + 1):
            try:
                return parser(await self._request(command))
            except TransportError:
                if attempt == self._read_retries:
                    raise
                if self._before_read_retry is not None:
                    await self._before_read_retry()
                await asyncio.sleep(0.15 * (attempt + 1))
        raise AssertionError("Unreachable retry limit")

    async def get_status(self) -> DeviceStatus:
        async with self._lock:
            return await self._read("getStatus", parse_status)

    async def get_player_status(self) -> PlayerStatus:
        async with self._lock:
            return await self._read("getPlayerStatus", parse_player)

    async def get_network_status(self) -> dict[str, object]:
        """Read network status for local callers; may contain sensitive data."""
        async with self._lock:
            return await self._read("getNetworkStatus", parse_fields)

    async def _write(self, command: str) -> None:
        response = (await self._request(f"setPlayerCmd:{command}")).strip().casefold()
        if response == "ok":
            return
        if response in {"fail", "failed", "error", "unknown", "unsupported", "invalid"}:
            raise CommandRejected("Speaker rejected the command")
        raise ResponseError("Unrecognized speaker command acknowledgement")

    async def play(self) -> None:
        async with self._lock:
            await self._write("play")

    async def pause(self) -> None:
        async with self._lock:
            await self._write("pause")

    async def stop(self) -> None:
        async with self._lock:
            await self._write("stop")

    async def set_volume(self, volume: int) -> None:
        if type(volume) is not int or not 0 <= volume <= 100:
            raise ValueError("Volume must be an integer from 0 to 100")
        async with self._lock:
            await self._write(f"vol:{volume}")

    async def set_mute(self, mute: bool) -> None:
        if not isinstance(mute, bool):
            raise ValueError("Mute must be a boolean")
        async with self._lock:
            await self._write(f"mute:{int(mute)}")

    async def _playback_status(self) -> PlayerStatus:
        try:
            player = parse_player(await self._request("getPlayerStatus"))
            if player.play_state is not None:
                return player
        except LinkPlayError:
            player = PlayerStatus()
        try:
            status = parse_status(await self._request("getStatus"))
            return PlayerStatus(play_state=status.play_state, uri=player.uri)
        except LinkPlayError:
            return player

    async def play_uri(self, uri: str, encoding: UriEncoding = UriEncoding.HEX) -> None:
        command = uri_command(uri, encoding).removeprefix("setPlayerCmd:")
        async with self._lock:
            before = await self._playback_status()
            await self._write(command)
            for _ in range(3):
                await asyncio.sleep(0.5)
                after = await self._playback_status()
                if after.play_state != PlayState.PLAYING:
                    continue
                matched = before.uri is not None and before.uri != uri and after.uri == uri
                transitioned = (
                    before.play_state is not None
                    and before.play_state not in _ACTIVE
                    and after.uri in {None, uri}
                )
                if matched or transitioned:
                    self.confirmed_encoding = encoding
                    return
            raise PlaybackUnconfirmed("Speaker did not report fresh playback")
