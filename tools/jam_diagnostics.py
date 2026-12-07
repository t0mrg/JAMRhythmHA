"""Sample sanitized native API status, with optional explicit playback."""

import argparse
import asyncio
import getpass
import json
import sys
from ipaddress import IPv4Address

import aiohttp

from custom_components.jam_rhythm.linkplay import Client, LinkPlayError, Poller, UriEncoding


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


async def run(host: str, duration: int, uri: str | None, encoding: UriEncoding) -> int:
    async with aiohttp.ClientSession() as session:
        client = Client(host, session)
        poller = Poller(client)
        failed = False
        if uri is not None:
            try:
                await client.play_uri(uri, encoding)
                print(json.dumps({"playback_command": "confirmed", "encoding": encoding}))
            except (LinkPlayError, ValueError):
                failed = True
                print(json.dumps({"playback_command": "unconfirmed", "encoding": encoding}))

        clock = asyncio.get_running_loop().time
        started = clock()
        while True:
            sample_start = clock()
            snapshot = await poller.refresh()
            print(
                json.dumps(
                    {
                        "elapsed_seconds": round(clock() - started, 2),
                        "sample_ms": round((clock() - sample_start) * 1000),
                        **snapshot.diagnostics(),
                    }
                ),
                flush=True,
            )
            remaining = duration - (clock() - started)
            if remaining <= 0:
                return int(failed or not snapshot.available)
            await asyncio.sleep(min(poller.interval, remaining))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=_host, help="Speaker IPv4 address")
    parser.add_argument("--duration", type=_duration, default=0, help="Monitoring time in seconds")
    parser.add_argument("--play", action="store_true", help="Prompt for a test media URL")
    parser.add_argument(
        "--encoding", type=UriEncoding, choices=list(UriEncoding), default=UriEncoding.HEX
    )
    args = parser.parse_args()
    try:
        if args.play and not sys.stdin.isatty():
            parser.error("--play requires an interactive terminal")
        uri = getpass.getpass("Test media URL: ") if args.play else None
        return asyncio.run(run(args.host, args.duration, uri, args.encoding))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
