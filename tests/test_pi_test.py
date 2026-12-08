"""Keep the standalone Pi probe compatible with the legacy trial path."""

import ast
import json
from pathlib import Path
from urllib.parse import unquote
from urllib.request import Request, urlopen

import pytest

from tools import jam_pi_test


def test_legacy_python_syntax() -> None:
    source = Path(jam_pi_test.__file__).read_text()
    ast.parse(source, feature_version=(3, 5))


@pytest.mark.parametrize("encoding", ["hex", "plain", "percent"])
def test_legacy_probe_serves_audio(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], encoding: str
) -> None:
    fetched = []

    def simulated_request(opener, speaker, command, timeout=2):
        if command == "getPlayerStatus":
            return "response", '{"status":"play","uri":"http://private.invalid/token"}'
        assert timeout == 5
        value = command.removeprefix("setPlayerCmd:play:")
        if encoding == "hex":
            uri = bytes.fromhex(value).decode("ascii")
        elif encoding == "percent":
            assert value.startswith("http%3A%2F%2F")
            uri = unquote(value)
        else:
            uri = value
        with urlopen(uri, timeout=2) as response:
            assert len(response.read()) == int(response.headers["Content-Length"])
        with urlopen(Request(uri, headers={"Range": "bytes=0-15"}), timeout=2) as response:
            assert response.status == 206
            assert response.headers["Content-Type"] == "audio/mpeg"
            assert len(response.read()) == 16
        fetched.append(uri)
        return "response", "OK"

    monkeypatch.setattr(jam_pi_test, "request", simulated_request)
    assert jam_pi_test.play("127.0.0.1", 1, encoding) == 0
    output = capsys.readouterr()
    records = [json.loads(line) for line in output.out.splitlines()]
    assert records[0]["command_acknowledged"] is True
    assert records[0]["command_result"] == "acknowledged"
    assert records[0]["encoding"] == encoding
    assert records[-1]["media_requested"] is True
    assert records[-1]["play_state"] == "playing"
    assert fetched[0] not in output.out + output.err
    assert "private.invalid" not in output.out + output.err


@pytest.mark.parametrize(
    ("outcome", "reply", "expected"),
    [
        ("timeout", "", "timeout"),
        ("http_error", "", "http_error"),
        ("response", "FAIL", "rejected"),
        ("response", "private reply", "unexpected_reply"),
    ],
)
def test_pi_probe_classifies_command_result(outcome: str, reply: str, expected: str) -> None:
    assert jam_pi_test.play_result(outcome, reply) == expected
