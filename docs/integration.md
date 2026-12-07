# Home Assistant and Music Assistant

JAMRhythmHA is a development integration for local control of a legacy JAM Rhythm speaker. Check the native API and basic playback on your speaker before depending on the Home Assistant path. [Hardware validation procedure](hardware-validation.md)

## Install and add a speaker

### HACS custom repository

Use this method when the integration revision is available on a branch or release that your HACS installation can download. The repository is private during development. Use the manual method for the current pilot if HACS cannot access it.

1. Open **HACS**, then the top-right menu and **Custom repositories**.
2. Enter `https://github.com/t0mrg/JAMRhythmHA`, select **Integration**, and add the repository.
3. Open **JAM Rhythm**, choose **Download**, and select the intended version.
4. Restart Home Assistant.

### Manual installation

1. Download or check out the intended repository revision.
2. Copy the entire `custom_components/jam_rhythm` directory into Home Assistant's configuration directory so it contains `custom_components/jam_rhythm/manifest.json`. For Home Assistant OS, the configuration directory is usually `/config`.
3. Restart Home Assistant.

### Add the speaker

1. Find the speaker's IPv4 address in your router's DHCP lease table or connected-devices list. If several devices have similar names, compare the list with the speaker powered off and powered on. Reserve that address for the speaker in the router to keep it stable.
2. In Home Assistant, open **Settings → Devices & services → Add integration → JAM Rhythm**.
3. Enter the IPv4 address and leave media URL encoding at **UTF-8 hexadecimal** for the first trial. If your hardware trial identifies a different working encoding, select it instead.
4. Confirm the device has a media player entity. Test playback with a short HTTP MP3 URL reachable from the speaker's network. Check pause, resume, stop, volume and mute.
5. If the address or playback encoding changes, use **Reconfigure** from the integration entry menu. The new address must report the same native speaker identity.

Home Assistant may offer an SSDP discovery card for a MediaRenderer that advertises the exact model name `JAM Rhythm`. Discovery requires a matching local packet source and description address, a valid native API response and user confirmation. Firmware with different advertisements can be configured by IPv4. Once configured, playback and polling use the native HTTP API.

## Music Assistant playback

1. Connect Music Assistant to Home Assistant through Music Assistant's **Home Assistant** plugin. Follow the provider's instructions for your installation. [Music Assistant Home Assistant plugin](https://music-assistant.io/plugins/home-assistant/)
2. Add the **Home Assistant MediaPlayers** player provider in Music Assistant and select the JAM Rhythm entity. Disable duplicate entries for the same physical speaker from other Music Assistant player providers during the trial. [Home Assistant player provider](https://music-assistant.io/player-support/home-assistant/)
3. Make sure the speaker can reach Music Assistant's stream address and port across your local network. Test a Music Assistant library track, then repeat with a 30-minute playlist or stream. Record any audible silence, unexpected stop or device unavailability separately.
4. If direct playback remains stable but Music Assistant fails, record the Music Assistant version, output codec, network arrangement in general terms and which layer stopped reporting playback. Use the issue below to track findings. [Music Assistant validation issue](https://github.com/t0mrg/JAMRhythmHA/issues/13)

The Home Assistant service test exercises the dispatch used by Music Assistant's imported player. It supplies a stream URL to `media_player.play_media` with content type `music`, enqueue mode `replace` and optional metadata. Music Assistant supports a state-based fallback for entities that omit the potentially signed URL from their state. Actual stream preparation, codec compatibility and playback on the speaker require a local trial. [Music Assistant player source](https://github.com/music-assistant/server/blob/08133c982159b80e030983029b41b247711b08b3/music_assistant/providers/hass_players/player.py)

## AirPlay Receiver

1. After the Music Assistant library playback trial, add its **AirPlay Receiver** plugin and select the imported JAM Rhythm player under **Connected players**. The plugin advertises an AirPlay target on the Music Assistant host. [AirPlay Receiver documentation](https://music-assistant.io/plugins/airplay-receiver/)
2. With the sender on the same local discovery network, select the advertised receiver from the Apple device's AirPlay menu and start a track. Observe both the Music Assistant player and the Home Assistant media player while listening for silence or interruptions.
3. Record results separately from the direct native and Music Assistant library trials. Note whether the issue follows the AirPlay receiver, Music Assistant streaming or the native speaker path.

## Update or remove

For HACS, download the new version from the integration's HACS page and restart Home Assistant. For a manual update, replace the integration directory with the complete directory from the new revision and restart. Keep a backup before testing a new release.

To remove it, unlink the corresponding Music Assistant player and AirPlay Receiver assignment, then delete the JAM Rhythm entry under **Settings → Devices & services**. Remove it through HACS or delete the manually installed integration directory and restart Home Assistant.

## Troubleshoot and collect diagnostics

- For setup failures, confirm the speaker's current IPv4 address and that Home Assistant can reach its HTTP port on the LAN. Use **Reconfigure** after a DHCP address change.
- For immediate playback failures, try a LAN-hosted HTTP MP3 first. A reachable HTTP API and status reports do not establish that the speaker fetched or decoded the media. Check the media host's access log locally and try one URL encoding per hardware trial.
- For audio that goes silent while the entity still reports playing, record what was audible and whether the native status, player status and media host each remained responsive. Repeat with the standalone utility to isolate Home Assistant and Music Assistant.
- From the JAM Rhythm integration entry menu, choose **Download diagnostics** if available. The integration reports endpoint reachability, transport state, reported volume and mute, and any confirmed media URL encoding. Home Assistant wraps the integration report in a larger file and may include an entry ID in the file name. Copy only the top-level `data` object to a new snippet or file before sharing. Filter addresses, names, authentication material and media URLs out of any separately collected logs.
- Open a GitHub issue with the tested revision, Home Assistant and Music Assistant versions, firmware version if known, the playback source path and reproduction steps. Include the sanitized results, audible interruption timings, and whether the speaker recovered by itself. [Report a bug](https://github.com/t0mrg/JAMRhythmHA/issues/new)

## Compatibility

| Component | Version or model | Validation |
| --- | --- | --- |
| Home Assistant Core | 2026.10.4 | Automated config flow and media player service tests with a simulated device |
| Home Assistant Core | 2026.12.1 | Clean manual installation, native HTTP URI dispatch, diagnostics and unload smoke test with a simulated speaker |
| JAM Rhythm firmware | Legacy LinkPlay firmware version pending | Physical playback, URI encoding, status field units and discovery pending |
| Music Assistant | Imported Home Assistant media player | Service call shape tested in HA. Stream playback and end-to-end compatibility pending |
| Music Assistant AirPlay Receiver | Plugin on a supported Music Assistant installation | End-to-end LAN testing pending |
| HACS installation | Custom repository | Metadata included. Download, upgrade and uninstall trials pending |
