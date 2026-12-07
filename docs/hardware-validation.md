# JAM Rhythm hardware validation

Run from a computer on the same LAN as the speaker, using Python 3.12 or newer.
Find the speaker’s IPv4 address in your router’s connected-device or DHCP lease
list. Compare the entry with the speaker’s name or label locally.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -e .
python -m tools.jam_diagnostics SPEAKER_IP --duration 60
```

The first run reads native HTTP status without changing playback. The output is
JSON Lines with response health, playback state and the duration of each status
sample. It omits addresses, identifiers, network configuration, media URLs and
device-supplied text.

Place a known-good MP3 with at least 30 minutes of audio in a dedicated local
folder as `test.mp3`. From that folder, start a temporary HTTP server on the
computer’s LAN interface. Replace `MEDIA_HOST_IP` with that computer’s LAN
address.

```sh
python -m http.server 8000 --bind MEDIA_HOST_IP
```

Check `http://MEDIA_HOST_IP:8000/test.mp3` from another device on the speaker’s
network. Set a comfortable speaker volume and disable competing speaker
controllers during the native-only trial. Run the probe in a second terminal
and enter the test URL at the concealed prompt. Stop the temporary HTTP server
with Ctrl+C when the trials are complete.

```sh
python -m tools.jam_diagnostics SPEAKER_IP --play --encoding hex --duration 1800 > jam-hex.jsonl
```

Listen for stalls and record their approximate elapsed times, including any
symptom within the first 10 seconds. Verify whether audio continues for at least
30 minutes. Native status can report playing during silence. Collect server-side
observations locally and report only sanitized summaries such as the HTTP status
and whether the speaker opened or dropped the stream.

Try `--encoding plain` and `--encoding percent` separately if needed. Stop the
previous stream before each run so the script can distinguish a new playback
transition. Plain encoding is intended for simple URLs without an ampersand,
spaces or non-ASCII characters. A timeout or ambiguous acknowledgement can leave
the speaker playing. Check it before restarting a trial.

Report firmware version as displayed by your local controller, encoding, media
format, audible results, test duration, and the JSON Lines file on
[#11](https://github.com/t0mrg/JAMRhythmHA/issues/11) or
[#21](https://github.com/t0mrg/JAMRhythmHA/issues/21). Keep identifiers, raw
responses, IP addresses and sensitive URLs out of GitHub.

| Environment | Validation |
| --- | --- |
| Simulated LinkPlay HTTP | See the automated test suite |
| Physical JAM Rhythm firmware | Pending |
| Home Assistant on physical hardware | Pending |
| Music Assistant library playback and AirPlay Receiver | Pending |

The client currently expects an `OK` command acknowledgement and reports
`curpos` and `totlen` in milliseconds. Both need verification on physical
firmware. Playback confirmation requires a fresh playing transition with no
conflicting URI or an observed change to the requested URI. Restarting an
already playing URL can therefore yield an unconfirmed result.
