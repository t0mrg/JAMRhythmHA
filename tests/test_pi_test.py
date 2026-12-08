"""Keep the standalone Pi probe compatible with the legacy trial path."""

import ast
import json
from pathlib import Path
from urllib.request import Request, urlopen

import pytest

from tools import jam_pi_test


def test_legacy_python_syntax() -> None:
    source = Path(jam_pi_test.__file__).read_text()
    ast.parse(source, feature_version=(3, 5))


def test_legacy_probe_serves_audio(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fetched = []

    def simulated_request(opener, speaker, command):
        if command == "getPlayerStatus":
            return '{"status":"play","uri":"http://private.invalid/token"}'
        uri = bytes.fromhex(command.removeprefix("setPlayerCmd:play:")).decode("ascii")
        with urlopen(uri, timeout=2) as response:
            assert len(response.read()) == int(response.headers["Content-Length"])
        with urlopen(Request(uri, headers={"Range": "bytes=0-15"}), timeout=2) as response:
            assert response.status == 206
            assert response.headers["Content-Type"] == "audio/mpeg"
            assert len(response.read()) == 16
        fetched.append(uri)
        return "OK"

    monkeypatch.setattr(jam_pi_test, "request", simulated_request)
    assert jam_pi_test.play("127.0.0.1", 1) == 0
    output = capsys.readouterr()
    records = [json.loads(line) for line in output.out.splitlines()]
    assert records[0]["command_acknowledged"] is True
    assert records[-1]["media_requested"] is True
    assert records[-1]["play_state"] == "playing"
    assert fetched[0] not in output.out + output.err
    assert "private.invalid" not in output.out + output.err
