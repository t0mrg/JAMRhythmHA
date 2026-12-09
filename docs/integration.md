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
3. Enter the IPv4 address and select the media URL encoding that worked in your native trial. **Plain URL** worked on the physical JAM Rhythm tested so far. For a speaker with no prior test result, start with **UTF-8 hexadecimal** and use the hardware probe to compare encodings.
4. Confirm the device has a media player entity. Test playback with a short HTTP MP3 URL reachable from the speaker's network. Check pause, resume, stop, volume and mute.
5. If the address or playback encoding changes, use **Reconfigure** from the integration entry menu. The new address must report the same native speaker identity.

Home Assistant may offer an SSDP discovery card for a MediaRenderer that advertises the exact model name `JAM Rhythm`. Discovery requires a matching local packet source and description address, a valid native API response and user confirmation. Firmware with different advertisements can be configured by IPv4. Once configured, playback and polling use the native HTTP API.

For the first Home Assistant playback check, use **Developer tools → Actions**
and run `media_player.play_media` with a short, known-good MP3. Replace the entity
ID and URL with your own. The speaker needs to reach the audio host. For the
**Plain URL** setting, use an ordinary URL without spaces or an ampersand.

```yaml
action: media_player.play_media
target:
  entity_id: media_player.jam_rhythm
data:
  media_content_id: "http://MEDIA_HOST_IP:8000/test.mp3"
  media_content_type: music
```

Listen for audio and check the Home Assistant player state separately. Once a
short track plays, continue with the Music Assistant pilot below. The
30-minute standalone stability check remains open. Two native trials stopped
early while the Pi audio server was running, and the source of the stall remains
unknown. [Physical trial evidence](https://github.com/t0mrg/JAMRhythmHA/issues/11)

## Music Assistant playback

1. Connect Music Assistant to Home Assistant through Music Assistant's **Home Assistant** plugin. Follow the provider's instructions for your installation. [Music Assistant Home Assistant plugin](https://music-assistant.io/plugins/home-assistant/)
2. Add the **Home Assistant MediaPlayers** player provider in Music Assistant and select the JAM Rhythm entity. Disable duplicate entries for the same physical speaker from other Music Assistant player providers during the trial. [Home Assistant player provider](https://music-assistant.io/player-support/home-assistant/)
3. Make sure the speaker can reach Music Assistant's stream address and port across your local network. Test a Music Assistant library track, then repeat with a 30-minute playlist or stream. Record any audible silence, unexpected stop or device unavailability separately.
4. If Music Assistant fails, record whether the same symptom also occurred in the direct Home Assistant or standalone trial. Include the Music Assistant version, output codec, network arrangement in general terms and which layer stopped reporting playback. Use the issue below to track findings. [Music Assistant validation issue](https://github.com/t0mrg/JAMRhythmHA/issues/13)

The Home Assistant service test exercises the dispatch used by Music Assistant's imported player. An HTTP simulation also covers the **Plain URL** setting, an initial buffering response, and the speaker fetching the stream before reporting playing. The call supplies a stream URL to `media_player.play_media` with content type `music`, enqueue mode `replace` and optional metadata. Music Assistant supports a state-based fallback for entities that omit the potentially signed URL from their state. Actual stream preparation, codec compatibility and playback on the speaker require a local trial. [Music Assistant player source](https://github.com/music-assistant/server/blob/08133c982159b80e030983029b41b247711b08b3/music_assistant/providers/hass_players/player.py)

## AirPlay Receiver

1. After the Music Assistant library playback trial, add its **AirPlay Receiver** plugin and select the imported JAM Rhythm player under **Connected players**. The plugin advertises an AirPlay target on the Music Assistant host. [AirPlay Receiver documentation](https://music-assistant.io/plugins/airplay-receiver/)
2. With the sender on the same local discovery network, select the advertised receiver from the Apple device's AirPlay menu and start a track. Observe both the Music Assistant player and the Home Assistant media player while listening for silence or interruptions.
3. Record results separately from the direct native and Music Assistant library trials. Note whether the issue follows the AirPlay receiver, Music Assistant streaming or the native speaker path.

## Optional ICMP wake and keepalive

If an ICMP ping from your Home Assistant host restores the speaker's HTTP
service, open **Settings → Devices & services → JAM Rhythm → Configure**.
Both switches are off by default:

- **Ping before retrying a failed HTTP status read** sends one ping before an
  existing read retry on a transport failure.
- **Ping the speaker every 15 seconds** sends a separate keepalive while the
  integration is loaded, including when the speaker is idle.

Enable one at a time to compare how the speaker behaves. Both settings share
a 10-second ping cooldown. If the Home Assistant host can't send ICMP or the
speaker doesn't reply, HTTP operations continue. Test on your own hardware
to determine whether either setting helps with control or audible dropouts.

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
| JAM Rhythm firmware | Legacy LinkPlay firmware version pending | Audible native playback with plain URL encoding confirmed on one unit. Sustained playback, firmware version, status field units and discovery pending |
| Music Assistant | Imported Home Assistant media player | Service call shape tested in HA. Stream playback and end-to-end compatibility pending |
| Music Assistant AirPlay Receiver | Plugin on a supported Music Assistant installation | End-to-end LAN testing pending |
| HACS installation | Custom repository | Metadata included. Download, upgrade and uninstall trials pending |
