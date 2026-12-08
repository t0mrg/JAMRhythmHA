# ruff: noqa: UP006, UP032, UP035, UP041, UP045
"""Run a local JAM Rhythm playback trial with Python 3.5 and no packages."""

import argparse
import json
import os
import re
import socket
import sys
import threading
import time
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import IPv4Address
from pathlib import Path
from socketserver import ThreadingMixIn
from typing import Optional, Tuple, cast
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, OpenerDirector, ProxyHandler, build_opener


class MediaServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True

    def __init__(self, host: str, track: bytes) -> None:
        self.track = track
        self.track_path = "/{}/test.mp3".format(os.urandom(12).hex())
        self.media_requested = threading.Event()
        super().__init__((host, 0), TrackHandler)


class TrackHandler(BaseHTTPRequestHandler):
    wbufsize = 4096

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_HEAD(self) -> None:
        self.serve_track(False)

    def do_GET(self) -> None:
        self.serve_track(True)

    def serve_track(self, send_body: bool) -> None:
        server = cast(MediaServer, self.server)
        if self.path != server.track_path:
            self.send_error(404)
            return
        size = len(server.track)
        first, last = 0, size - 1
        range_header = self.headers.get("Range")
        if range_header:
            match = re.fullmatch(r"bytes=([0-9]{0,12})-([0-9]{0,12})", range_header)
            if match and (match.group(1) or match.group(2)):
                if match.group(1):
                    first = int(match.group(1))
                    if match.group(2):
                        last = min(last, int(match.group(2)))
                else:
                    first = size - min(size, int(match.group(2)))
            if not match or not (match.group(1) or match.group(2)) or first > last:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */{}".format(size))
                self.end_headers()
                return
        self.send_response(206 if range_header else 200)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Type", "audio/mpeg")
        self.send_header("Content-Length", str(last - first + 1))
        if range_header:
            self.send_header("Content-Range", "bytes {}-{}/{}".format(first, last, size))
        self.end_headers()
        if send_body:
            server.media_requested.set()
            try:
                self.wfile.flush()
                self.connection.sendall(memoryview(server.track)[first : last + 1])
            except OSError:
                pass


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def request(
    opener: OpenerDirector, speaker: str, command: str, timeout: int = 2
) -> Tuple[str, str]:
    url = "http://{}/httpapi.asp?command={}".format(speaker, command)
    try:
        with opener.open(url, timeout=timeout) as response:
            body = response.read(65537)
            if len(body) <= 65536:
                return "response", bytes(body).decode("utf-8-sig", errors="replace").strip()
    except HTTPError as error:
        error.close()
        return "http_error", ""
    except URLError as error:
        return ("timeout" if isinstance(error.reason, socket.timeout) else "connection_error"), ""
    except (socket.timeout, TimeoutError):
        return "timeout", ""
    except HTTPException:
        return "invalid_response", ""
    except OSError:
        return "connection_error", ""
    return "invalid_response", ""


def play_result(outcome: str, payload: str) -> str:
    if outcome != "response":
        return outcome
    reply = payload.lower()
    if reply == "ok":
        return "acknowledged"
    if reply in {"fail", "failed", "error", "unknown", "unsupported", "invalid"}:
        return "rejected"
    return "unexpected_reply"


def safe_state(payload: str) -> Optional[str]:
    try:
        fields = json.loads(payload)
    except ValueError:
        fields = dict(re.findall(r"(?m)^\s*(\w+)[=:]\s*(\w+)\s*$", payload))
    if not isinstance(fields, dict):
        return None
    fields = {key.lower(): value for key, value in fields.items()}
    state = fields.get("status", fields.get("playstate"))
    if isinstance(state, str):
        return {
            "play": "playing",
            "playing": "playing",
            "loading": "buffering",
            "buffering": "buffering",
            "pause": "paused",
            "paused": "paused",
            "stop": "idle",
            "stopped": "idle",
            "idle": "idle",
        }.get(state.lower())
    return None


def play(speaker: str, duration: int, encoding: str = "hex") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect((speaker, 80))
        host = route.getsockname()[0]
    frames = Path(__file__).with_name("test-tone.mp3").read_bytes()
    server = MediaServer(host, frames * ((duration + 60) // 4 + 1))
    try:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            return monitor(server, host, speaker, duration, encoding)
        finally:
            server.shutdown()
            thread.join()
    finally:
        server.server_close()


def monitor(server: MediaServer, host: str, speaker: str, duration: int, encoding: str) -> int:
    opener = build_opener(ProxyHandler({}), NoRedirects())
    uri = "http://{}:{}{}".format(host, server.server_port, server.track_path)
    print(
        "Starting the test tone. Set a comfortable volume and unmute the speaker.", file=sys.stderr
    )
    started = time.monotonic()
    encoded_uri = {"hex": uri.encode("ascii").hex(), "plain": uri, "percent": quote(uri, safe="")}
    outcome, reply = request(
        opener, speaker, "setPlayerCmd:play:" + encoded_uri[encoding], timeout=5
    )
    result = play_result(outcome, reply)
    print(
        json.dumps(
            {
                "command_acknowledged": result == "acknowledged",
                "command_result": result,
                "command_ms": round((time.monotonic() - started) * 1000),
                "encoding": encoding,
            }
        ),
        flush=True,
    )
    while True:
        outcome, payload = request(opener, speaker, "getPlayerStatus")
        status = safe_state(payload)
        elapsed = time.monotonic() - started
        print(
            json.dumps(
                {
                    "elapsed_seconds": round(elapsed, 2),
                    "play_state": status,
                    "status_result": outcome,
                    "media_requested": server.media_requested.is_set(),
                }
            ),
            flush=True,
        )
        if elapsed >= duration:
            break
        time.sleep(min(5, duration - elapsed))
    if not server.media_requested.is_set():
        print("No MP3 request reached the Pi.", file=sys.stderr)
        if result == "acknowledged":
            print("Check whether the speaker can reach the Pi over the LAN.", file=sys.stderr)
        else:
            print("The play command result was {}.".format(result), file=sys.stderr)
    return 0 if server.media_requested.is_set() else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("speaker", type=IPv4Address)
    parser.add_argument("--duration", type=int, default=60, help="Trial length in seconds")
    parser.add_argument("--encoding", choices=("hex", "plain", "percent"), default="hex")
    args = parser.parse_args()
    if not 1 <= args.duration <= 7200:
        parser.error("duration must be between 1 and 7200 seconds")
    try:
        return play(str(args.speaker), args.duration, args.encoding)
    except KeyboardInterrupt:
        return 130
    except OSError:
        print(
            "Could not serve the test MP3. Check the checkout and the Pi's LAN connection.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
