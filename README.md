# JAMRhythmHA

Experimental local Home Assistant integration for legacy JAM Rhythm speakers using the native LinkPlay HTTP API. Not yet installable. No hardware validation has been completed.

## Development

See [issues](https://github.com/t0mrg/JAMRhythmHA/issues) for epics and tasks. Initial scope: manual IP setup, serialized requests, native URL playback, media player controls and redacted diagnostics. Music Assistant compatibility is a separate validation gate.

## Security

LAN only. Never commit device addresses, credentials, Wi-Fi configuration, or raw diagnostic responses. Do not expose speaker HTTP endpoints publicly.

## Installation

Installation instructions will be published after integration and hardware testing. Do not install this development snapshot.

Run the standalone native HTTP probe before testing the Home Assistant path.
See [hardware validation](docs/hardware-validation.md) for setup, a 30-minute
playback trial and sanitized reporting.
