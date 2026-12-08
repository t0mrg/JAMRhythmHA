"""Sample sanitized native API status, with optional explicit playback."""

import argparse
import asyncio
import getpass
import json
import sys
from ipaddress import IPv4Address

import aiohttp

from custom_components.jam_rhythm.linkplay import Client, LinkPlayError, Poller, UriEncoding

from .local_media import TestMedia, serve_test_media


def _duration(value: str) -> int:
    try:
        seconds = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("Enter a duration in seconds") from None
    if not 0 <= seconds <= 7200:
        raise argparse.ArgumentTypeError("Duration must be 0 through 7200 seconds")
    return seconds


def _host(value: str) -> str:
    try:
        return str(IPv4Address(value))
    except ValueError:
        raise argparse.ArgumentTypeError("Enter the speaker's IPv4 address") from None


async def run(
    host: str, duration: int, uri: str | None, encoding: UriEncoding, media: TestMedia | None = None
) -> int:
    async with aiohttp.ClientSession() as session:
        client = Client(host, session)
        poller = Poller(client)
        failed = False
        if uri is not None:
            try:
                await client.play_uri(uri, encoding)
                print(json.dumps({"playback_command": "confirmed", "encoding": encoding}))
            except (LinkPlayError, ValueError) as error:
                failed = True
                print(str(error), file=sys.stderr)
                print(json.dumps({"playback_command": "unconfirmed", "encoding": encoding}))

        clock = asyncio.get_running_loop().time
        started = clock()
        warned_volume = False
        while True:
            sample_start = clock()
            snapshot = await poller.refresh()
            print(
                json.dumps(
                    {
                        "elapsed_seconds": round(clock() - started, 2),
                        "sample_ms": round((clock() - sample_start) * 1000),
                        **snapshot.diagnostics(),
                        **({"media_get_requests": media.requests} if media is not None else {}),
                    }
                ),
                flush=True,
            )
            if media is not None and not warned_volume and (snapshot.mute or snapshot.volume == 0):
                print(
                    "The speaker reports mute or zero volume. Adjust it on the speaker.",
                    file=sys.stderr,
                )
                warned_volume = True
            remaining = duration - (clock() - started)
            if remaining <= 0:
                if media is not None:
                    if not media.requests:
                        print(
                            "The speaker made no request for the test MP3. Check that it can "
                            "reach this computer on the LAN and allow Python through the local firewall.",
                            file=sys.stderr,
                        )
                    failed |= not media.requests
                return int(failed or not snapshot.available)
            await asyncio.sleep(min(poller.interval, remaining))


async def run_local(host: str, duration: int, encoding: UriEncoding) -> int:
    try:
        async with serve_test_media(host, duration) as media:
            print(
                "Starting a generated test MP3. Set a comfortable speaker volume and listen "
                f"for interruptions during the {duration}-second trial.",
                file=sys.stderr,
            )
            return await run(host, duration, media.uri, encoding, media)
    except OSError:
        print(
            "Could not start the local test media server. Run from the repository checkout "
            "on a computer connected to the speaker's LAN.",
            file=sys.stderr,
        )
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=_host, help="Speaker IPv4 address")
    parser.add_argument(
        "--duration", type=_duration, help="Monitoring time in seconds (60 for --local-play)"
    )
    playback = parser.add_mutually_exclusive_group()
    playback.add_argument("--play", action="store_true", help="Prompt for a test media URL")
    playback.add_argument("--local-play", action="store_true", help="Play a built-in test MP3")
    parser.add_argument(
        "--encoding", type=UriEncoding, choices=list(UriEncoding), default=UriEncoding.HEX
    )
    args = parser.parse_args()
    try:
        if args.local_play:
            duration = 60 if args.duration is None else args.duration
            return asyncio.run(run_local(args.host, duration, args.encoding))
        if args.play and not sys.stdin.isatty():
            parser.error("--play requires an interactive terminal")
        uri = getpass.getpass("Test media URL: ") if args.play else None
        return asyncio.run(run(args.host, args.duration or 0, uri, args.encoding))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
