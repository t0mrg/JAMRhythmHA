"""Serve a generated test track from the LAN interface facing the speaker."""

import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory

from aiohttp import web


@dataclass(slots=True)
class TestMedia:
    uri: str
    requests: int = 0


def _local_address(speaker: str) -> str:
    # A UDP connect selects the outgoing interface without sending a packet.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect((speaker, 80))
        address: str = route.getsockname()[0]
        return address


@asynccontextmanager
async def serve_test_media(speaker: str, duration: int) -> AsyncIterator[TestMedia]:
    """Serve only the test MP3, with byte ranges and a URL unique to this run."""
    address = _local_address(speaker)
    frames = Path(__file__).with_name("test-tone.mp3").read_bytes()
    path = f"/{token_hex(12)}/test.mp3"
    with TemporaryDirectory(prefix="jam-test-") as directory:
        audio = Path(directory) / "test.mp3"
        with audio.open("wb") as output:
            # The source has no ID3, Xing header or bit reservoir. Repeating its
            # independent frames creates an ordinary seekable CBR MP3.
            for _ in range((duration + 60) // 4 + 1):
                output.write(frames)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind((address, 0))
            port = listener.getsockname()[1]
            media = TestMedia(f"http://{address}:{port}{path}")

            async def track(request: web.Request) -> web.FileResponse:
                if request.method == "GET":
                    media.requests += 1
                return web.FileResponse(audio, headers={"Content-Type": "audio/mpeg"})

            app = web.Application()
            app.router.add_get(path, track)
            runner = web.AppRunner(app, access_log=None, shutdown_timeout=2)
            await runner.setup()
            try:
                await web.SockSite(runner, listener).start()
                yield media
            finally:
                await runner.cleanup()
