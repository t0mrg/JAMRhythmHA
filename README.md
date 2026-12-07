# JAMRhythmHA

Experimental Home Assistant integration for legacy JAM Rhythm Wi-Fi speakers.
It uses the native LinkPlay HTTP API on the LAN for control and URI playback.
Manual IPv4 setup works without SSDP. SSDP is available for matching discovery
advertisements.

## Installation and testing

- [Home Assistant installation, Music Assistant, and troubleshooting](docs/integration.md)
- [Standalone speaker probe and 30-minute hardware trial](docs/hardware-validation.md)

The integration has automated coverage against simulated speakers and the Home
Assistant test runtime. Physical JAM Rhythm firmware, sustained audible playback,
and the Music Assistant library and AirPlay Receiver paths still require validation.

## Development

Install the native development tools with `python -m pip install -e '.[dev]'`.
Run `python -m pytest --ignore=tests/ha` for the native suite. In a separate
Python 3.14 environment, install the Home Assistant test requirements with
`python -m pip install '.[dev]' -r requirements-ha.txt` and run
`python -m pytest tests/ha`.

See [GitHub issues](https://github.com/t0mrg/JAMRhythmHA/issues) for status and
release gates. Keep speaker HTTP endpoints on the LAN. Share sanitized diagnostic
output and omit private addresses, identifiers, credentials, and media URLs.
