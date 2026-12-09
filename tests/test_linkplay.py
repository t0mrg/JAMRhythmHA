"""Exercise native HTTP end to end with a synthetic speaker on loopback."""

import asyncio
import json
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from unittest.mock import AsyncMock

import aiohttp
import pytest
from aiohttp import web

from custom_components.jam_rhythm.linkplay import (
    Client,
    CommandRejected,
    PlaybackUnconfirmed,
    PlayState,
    Poller,
    ResponseError,
    TransportError,
    UriEncoding,
)
from custom_components.jam_rhythm.linkplay.client import uri_command
from custom_components.jam_rhythm.linkplay.models import parse_fields, parse_player, parse_status

URI = "http://speaker-test.invalid/media.mp3"
STATUS = '{"UUID":"TEST-42","DeviceName":"Private room","firmware":"fixture","vol":"40"}'
PLAYER = '{"status":"stop","mute":"0"}'


@dataclass
class Speaker:
    calls: list[str] = field(default_factory=list)
    replies: dict[str, deque[str]] = field(default_factory=lambda: defaultdict(deque))
    active: int = 0
    peak: int = 0
    client: Client = field(init=False)
    before_retry: AsyncMock = field(default_factory=AsyncMock)

    async def handle(self, request: web.Request) -> web.Response:
        assert request.raw_path.startswith("/httpapi.asp?command=")
        command = request.raw_path.split("=", 1)[1]
        self.calls.append(command)
        self.active += 1
        self.peak = max(self.active, self.peak)
        try:
            await asyncio.sleep(0.005)
            queued = self.replies[command]
            reply = (
                queued.popleft()
                if queued
                else {"getStatus": STATUS, "getPlayerStatus": PLAYER}.get(command, "OK")
            )
            if reply == "TRANSIENT":
                return web.Response(status=503)
            if reply == "REDIRECT":
                raise web.HTTPFound("/unexpected")
            if reply == "DROP":
                assert request.transport is not None
                request.transport.abort()
            if reply == "SLOW":
                await asyncio.sleep(0.15)
                reply = STATUS
            return web.Response(text=reply)
        finally:
            self.active -= 1


@pytest.fixture
async def speaker() -> AsyncIterator[Speaker]:
    device = Speaker()
    app = web.Application()
    app.router.add_get("/httpapi.asp", device.handle)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    try:
        async with aiohttp.ClientSession(raise_for_status=True) as session:
            device.client = Client(
                "127.0.0.1",
                session,
                port=runner.addresses[0][1],
                timeout=0.1,
                before_read_retry=device.before_retry,
            )
            yield device
    finally:
        await runner.cleanup()


def test_legacy_text_and_unicode_metadata() -> None:
    status = parse_status("UUID : TEST-42\r\nvol=44\r\nmute:false")
    assert (status.identity, status.volume, status.mute) == ("uuid:test-42", 44, False)
    assert parse_status('{"mac":"02:00:00:00:ab:cd"}').identity == "mac:02000000abcd"
    player = parse_player(
        f"STATUS=play\nTitle={('音楽').encode().hex()}\nTrackURI: {URI}?n=a=b\ncurpos=1230"
    )
    assert player.play_state is PlayState.PLAYING
    assert player.title == "音楽"
    assert player.uri == f"{URI}?n=a=b"
    assert player.position_ms == 1230
    assert parse_fields("mac=02:00:00:00:ab:cd")["mac"] == "02:00:00:00:ab:cd"


@pytest.mark.parametrize("payload", ["", "{}", "[]", "{\nstatus=play", '{"status":"missing"}'])
def test_rejects_malformed_and_unrecognized(payload: str) -> None:
    with pytest.raises(ResponseError):
        parse_player(payload)
    with pytest.raises(ResponseError):
        parse_status(payload)


def test_incomplete_fields_are_independent() -> None:
    player = parse_player('{"vol":101,"mute":"maybe","curpos":true,"status":"pause"}')
    assert player.play_state is PlayState.PAUSED
    assert player.volume is player.mute is player.position_ms is None


@pytest.mark.parametrize(
    ("encoding", "payload"),
    [
        (UriEncoding.HEX, URI.encode().hex()),
        (UriEncoding.PLAIN, URI),
        (UriEncoding.PERCENT, "http%3A%2F%2Fspeaker-test.invalid%2Fmedia.mp3"),
    ],
)
async def test_uri_variants_preserve_wire_encoding(
    speaker: Speaker, encoding: UriEncoding, payload: str
) -> None:
    speaker.replies["getPlayerStatus"].extend([PLAYER, json.dumps({"status": "play", "uri": URI})])
    await speaker.client.play_uri(URI, encoding)
    assert speaker.calls == ["getPlayerStatus", f"setPlayerCmd:play:{payload}", "getPlayerStatus"]
    assert speaker.client.confirmed_encoding == encoding


def test_rejects_unsafe_plain_and_invalid_urls() -> None:
    for url in ("http://user:secret@test.invalid/a", "file:///test", f"{URI}#x", f"{URI}\n"):
        with pytest.raises(ValueError):
            uri_command(url, UriEncoding.HEX)
    with pytest.raises(ValueError):
        uri_command(f"{URI}?a=1&b=2", UriEncoding.PLAIN)
    assert "%26" in uri_command(f"{URI}?a=1&b=2", UriEncoding.PERCENT)


async def test_requests_serialized_across_polling_and_controls(speaker: Speaker) -> None:
    poller = Poller(speaker.client)
    await asyncio.gather(
        poller.refresh(),
        poller.refresh(),
        speaker.client.play(),
        speaker.client.pause(),
        speaker.client.stop(),
        speaker.client.set_volume(25),
        speaker.client.set_mute(True),
    )
    assert speaker.peak == 1
    assert set(speaker.calls) == {
        "getStatus",
        "getPlayerStatus",
        "setPlayerCmd:play",
        "setPlayerCmd:pause",
        "setPlayerCmd:stop",
        "setPlayerCmd:vol:25",
        "setPlayerCmd:mute:1",
    }


@pytest.mark.parametrize("first", ["TRANSIENT", "DROP", "SLOW"])
async def test_retries_transient_reads(speaker: Speaker, first: str) -> None:
    speaker.replies["getStatus"].append(first)

    async def wake() -> None:
        assert speaker.calls == ["getStatus"]

    speaker.before_retry.side_effect = wake
    assert (await speaker.client.get_status()).identity == "uuid:test-42"
    assert speaker.calls == ["getStatus", "getStatus"]
    speaker.before_retry.assert_awaited_once_with()


async def test_retry_limit_and_sanitized_exception(speaker: Speaker) -> None:
    speaker.replies["getStatus"].extend(["SLOW", "SLOW", STATUS])
    with pytest.raises(TransportError, match="^Speaker HTTP request failed$"):
        await speaker.client.get_status()
    assert speaker.calls == ["getStatus", "getStatus"]
    speaker.before_retry.assert_awaited_once_with()


async def test_dropped_write_response_is_never_replayed(speaker: Speaker) -> None:
    # Prime a persistent connection before the mutation.
    await speaker.client.get_status()
    speaker.replies["setPlayerCmd:stop"].append("DROP")
    with pytest.raises(TransportError):
        await speaker.client.stop()
    assert speaker.calls.count("setPlayerCmd:stop") == 1
    speaker.before_retry.assert_not_awaited()


async def test_redirects_large_bodies_and_invalid_ack(speaker: Speaker) -> None:
    speaker.replies["getStatus"].extend(["REDIRECT", "a" * (64 * 1024 + 1)])
    with pytest.raises(ResponseError, match="Unexpected speaker HTTP status"):
        await speaker.client.get_status()
    with pytest.raises(ResponseError, match="exceeded size limit"):
        await speaker.client.get_status()
    speaker.replies["setPlayerCmd:stop"].extend(["FAIL", ""])
    with pytest.raises(CommandRejected):
        await speaker.client.stop()
    with pytest.raises(ResponseError, match="acknowledgement"):
        await speaker.client.stop()


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ('{"status":"play"}', '{"status":"play"}'),
        (PLAYER, '{"status":"buffering"}'),
        ('{"status":"play","uri":"' + URI + '"}', '{"status":"play","uri":"' + URI + '"}'),
        ("garbled", '{"status":"play"}'),
        ('{"status":"play"}', '{"status":"play","uri":"' + URI + '"}'),
    ],
)
async def test_ack_or_old_playback_does_not_confirm(
    speaker: Speaker, before: str, after: str
) -> None:
    speaker.replies["getPlayerStatus"].extend([before, after, after, after])
    with pytest.raises(PlaybackUnconfirmed):
        await speaker.client.play_uri(URI)
    assert speaker.client.confirmed_encoding is None


async def test_poll_transitions_partial_offline_recovery_and_redaction(speaker: Speaker) -> None:
    poller = Poller(speaker.client)
    speaker.replies["getStatus"].extend([STATUS, "FAIL", "FAIL", "FAIL", STATUS])
    speaker.replies["getPlayerStatus"].extend(
        [
            PLAYER,
            json.dumps({"status": "play", "uri": URI, "Title": "Private song"}),
            "FAIL",
            "FAIL",
            PLAYER,
        ]
    )
    idle = await poller.refresh()
    assert idle.available and idle.play_state == PlayState.IDLE and poller.interval == 30
    active = await poller.refresh()
    assert active.available and active.status is None
    assert active.play_state == PlayState.PLAYING and poller.interval == 5
    assert not (await poller.refresh()).available and poller.interval == 30
    assert not (await poller.refresh()).available and poller.interval == 60
    assert (await poller.refresh()).available and poller.interval == 30
    diagnostic = json.dumps({"idle": idle.diagnostics(), "active": active.diagnostics()})
    for sensitive in ("TEST-42", "test-42", "fixture", "Private", URI):
        assert sensitive not in diagnostic


async def test_lost_baseline_reply_cannot_confirm_existing_uri(speaker: Speaker) -> None:
    unchanged = json.dumps({"status": "play", "uri": URI})
    speaker.replies["getPlayerStatus"].extend(["DROP", unchanged, unchanged, unchanged])
    speaker.replies["getStatus"].append('{"uuid":"TEST-42","status":"play"}')
    with pytest.raises(PlaybackUnconfirmed):
        await speaker.client.play_uri(URI)
    assert speaker.calls[0:2] == ["getPlayerStatus", "getStatus"]


async def test_known_uri_change_confirms_playback_while_already_playing(speaker: Speaker) -> None:
    speaker.replies["getPlayerStatus"].extend(
        [
            json.dumps({"status": "play", "uri": "http://speaker-test.invalid/previous.mp3"}),
            json.dumps({"status": "play", "uri": URI}),
        ]
    )
    await speaker.client.play_uri(URI)
    assert speaker.client.confirmed_encoding == UriEncoding.HEX
