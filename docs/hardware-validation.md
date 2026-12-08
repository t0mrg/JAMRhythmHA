# JAM Rhythm hardware validation

Run from a computer on the same LAN as the speaker, using Python 3.12 or newer.
Find the speaker’s IPv4 address in your router’s connected-device or DHCP lease
list. Compare the entry with the speaker’s name or label locally.

From an updated checkout, try the built-in 60-second playback test. Set a
comfortable speaker volume and unmute it before starting. Replace `SPEAKER_IP`
with the speaker address. Use `python3` if your system calls Python that.

```sh
python -m tools.jam_diagnostics SPEAKER_IP --local-play
```

If Python reports that `aiohttp` is missing, install the dependencies once
using `python -m pip install .` in your Python environment. If you already ran
the older probe successfully in a virtual environment, reuse that environment.

The probe serves a generated MP3 from your computer’s LAN interface and cleans
up the temporary server when it exits. Allow incoming Python connections on
your private network if your firewall prompts. The probe leaves volume and mute
settings alone. Press Ctrl+C to end early. Use the speaker controls to stop any
audio that continues from its buffer after the test ends.

For a read-only check, use `python -m tools.jam_diagnostics SPEAKER_IP --duration 60`.
For the full playback trial, disable competing speaker controllers and save the
sanitized JSON Lines report. Progress and troubleshooting messages still appear
in the terminal.

```sh
python -m tools.jam_diagnostics SPEAKER_IP --local-play --duration 1800 > jam-trial.jsonl
```

Report samples include endpoint health, state, and a count of GET requests to
the local MP3. A GET indicates the speaker requested the track. Verify audible
playback by listening. The report omits addresses, identifiers, network
configuration, media URLs and device-supplied text.

Listen for stalls and record their approximate times from the first audible
tone, including any symptom within the first 10 seconds. The JSON timer starts
after the playback command reports its result. Verify whether audio continues for at least
30 minutes. Native status can report playing during silence. Collect server-side
observations locally and report only sanitized summaries such as the HTTP status
and whether the speaker opened or dropped the stream.

Try adding `--encoding plain` or `--encoding percent` if needed. To provide your own media URL, use `--play` in place of `--local-play`. Stop the
previous stream before each run so the script can distinguish a new playback
transition. Plain encoding is intended for simple URLs without an ampersand,
spaces or non-ASCII characters. A timeout or ambiguous acknowledgement can leave
the speaker playing. Check it before restarting a trial.

## Raspberry Pi with Python 3.5

An updated checkout includes a standalone test that only needs the Python 3.5
standard library. Run it on the Pi to host the audio and control the speaker on
the same LAN. Set the speaker volume before starting.

```sh
python3 tools/jam_pi_test.py SPEAKER_IP
```

This starts a one-minute test. Add `--duration 1800 > jam-trial.jsonl` for a
30-minute trial with a shareable report. `media_requested` records whether the
speaker sent a GET for the MP3. Listen for audible playback and record any
interruptions separately. Press Ctrl+C to stop serving the test track.

If nothing starts, run a short trial with a different URL encoding and check
`command_result`. An HTTP timeout or rejection means the probe did not receive
a usable acknowledgement. If the command was acknowledged and
`media_requested` stays false, check the speaker's LAN path back to the Pi.

```sh
python3 tools/jam_pi_test.py SPEAKER_IP --encoding plain --duration 15
python3 tools/jam_pi_test.py SPEAKER_IP --encoding percent --duration 15
```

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
