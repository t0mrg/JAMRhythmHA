"""Exercise the built-in hardware trial with a simulated speaker."""

import json
from functools import partial

import aiohttp
import pytest
from aiohttp import web

from custom_components.jam_rhythm.linkplay import Client, UriEncoding
from tools import jam_diagnostics
from tools.local_media import serve_test_media


async def test_local_server_supports_range_and_closes() -> None:
    async with aiohttp.ClientSession() as session:
        async with serve_test_media("127.0.0.1", 0) as media:
            async with session.head(media.uri) as response:
                assert response.status == 200
                assert response.content_type == "audio/mpeg"
                assert response.content_length is not None and response.content_length > 400_000
                assert media.requests == 0
            async with session.get(media.uri, headers={"Range": "bytes=0-15"}) as response:
                assert response.status == 206
                assert response.headers["Content-Range"].startswith("bytes 0-15/")
                assert len(await response.read()) == 16
            assert media.requests == 1

        with pytest.raises(aiohttp.ClientConnectionError):
            await session.get(media.uri)


async def test_local_trial_speaker_fetches_mp3(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fetched_uri = None

    async def speaker(request: web.Request) -> web.Response:
        nonlocal fetched_uri
        command = request.query["command"]
        if command == "getStatus":
            return web.json_response({"uuid": "simulated-unique-id"})
        if command == "getPlayerStatus":
            return web.json_response(
                {"status": "play" if fetched_uri else "stop", "uri": fetched_uri, "vol": "20"}
            )
        assert command.startswith("setPlayerCmd:play:")
        uri = bytes.fromhex(command.split(":", 2)[2]).decode()
        async with aiohttp.ClientSession() as session, session.get(uri) as response:
            assert response.status == 200
            assert await response.content.read(16)
        fetched_uri = uri
        return web.Response(text="OK")

    app = web.Application()
    app.router.add_get("/httpapi.asp", speaker)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        monkeypatch.setattr(jam_diagnostics, "Client", partial(Client, port=runner.addresses[0][1]))
        assert await jam_diagnostics.run_local("127.0.0.1", 0, UriEncoding.HEX) == 0
    finally:
        await runner.cleanup()

    result = capsys.readouterr()
    command, sample = [json.loads(line) for line in result.out.splitlines()]
    assert command["playback_command"] == "confirmed"
    assert sample["media_get_requests"] == 1
    assert sample["play_state"] == "playing"
    assert fetched_uri is not None
    assert fetched_uri not in result.out + result.err
    assert "simulated-unique-id" not in result.out + result.err
