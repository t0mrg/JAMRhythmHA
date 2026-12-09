"""Exercise configuration and services through the Home Assistant runtime."""

import asyncio
import json
from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock, patch

import aiohttp
import pytest
from aiohttp import web
from homeassistant.components.media_source.error import Unresolvable
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_SSDP,
    SOURCE_USER,
    ConfigEntryState,
)
from homeassistant.const import CONF_HOST, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo
from homeassistant.util.dt import utcnow
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.jam_rhythm.const import (
    CONF_PERIODIC_PING,
    CONF_URI_ENCODING,
    CONF_WAKE_ON_FAILURE,
    DOMAIN,
    speaker_unique_id,
)
from custom_components.jam_rhythm.diagnostics import async_get_config_entry_diagnostics
from custom_components.jam_rhythm.linkplay import (
    Client,
    CommandRejected,
    DeviceStatus,
    LinkPlayError,
    PlaybackUnconfirmed,
    PlayerStatus,
    PlayState,
    ResponseError,
    TransportError,
    UriEncoding,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("enable_custom_integrations")]

HOST = "192.0.2.10"
OTHER_HOST = "192.0.2.11"
IDENTITY = "uuid:synthetic-id"
MEDIA_URL = "http://192.0.2.20:8097/stream.mp3?token=synthetic-token"
DEVICE = DeviceStatus(IDENTITY, "Test JAM Rhythm", "synthetic-firmware", PlayState.IDLE, 50, False)
PLAYER = PlayerStatus(
    play_state=PlayState.PLAYING,
    volume=40,
    mute=False,
    title="Synthetic track",
    uri=MEDIA_URL,
    position_ms=9000,
    duration_ms=120000,
)


@pytest.fixture
def native_client():
    """Patch the two client construction entry points with a shared device."""
    client = Mock(spec=Client)
    client.host = HOST
    client.confirmed_encoding = None
    client.get_status.return_value = DEVICE
    client.get_player_status.return_value = PLAYER
    with (
        patch("custom_components.jam_rhythm.config_flow.Client", return_value=client),
        patch("custom_components.jam_rhythm.coordinator.Client", return_value=client),
    ):
        yield client


async def _add_speaker(hass: HomeAssistant, host=HOST, encoding=UriEncoding.HEX.value):
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={CONF_HOST: host, CONF_URI_ENCODING: encoding},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def test_manual_config_flow(hass: HomeAssistant, native_client):
    """Report invalid form inputs, add a speaker, and reject duplicate identity."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    flow_id = result["flow_id"]
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_HOST: "http://192.0.2.10", CONF_URI_ENCODING: "hex"}
    )
    assert result["errors"] == {CONF_HOST: "invalid_host"}
    native_client.get_status.assert_not_called()

    native_client.get_status.side_effect = LinkPlayError("read failed")
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_HOST: HOST, CONF_URI_ENCODING: "hex"}
    )
    assert result["errors"] == {"base": "cannot_connect"}
    native_client.get_status.side_effect = None

    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_HOST: HOST, CONF_URI_ENCODING: "hex"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={CONF_HOST: OTHER_HOST, CONF_URI_ENCODING: "hex"},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure_preserves_identity(hass: HomeAssistant, native_client):
    """An address change preserves the existing registry entry."""
    entry = await _add_speaker(hass)
    unique_id = entry.unique_id
    context = {"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id}

    native_client.get_status.return_value = replace(DEVICE, identity="uuid:other")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context=context, data={CONF_HOST: OTHER_HOST, CONF_URI_ENCODING: "plain"}
    )
    assert result["reason"] == "unique_id_mismatch"
    assert entry.data[CONF_HOST] == HOST

    native_client.get_status.return_value = DEVICE
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context=context, data={CONF_HOST: OTHER_HOST, CONF_URI_ENCODING: "percent"}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert entry.unique_id == unique_id
    assert entry.data == {CONF_HOST: OTHER_HOST, CONF_URI_ENCODING: "percent"}


async def test_ssdp_confirmation_and_source_validation(hass: HomeAssistant, native_client):
    """Require the matching descriptor, source address and confirmation."""
    advertisement = SsdpServiceInfo(
        ssdp_usn="uuid:synthetic-id::urn:schemas-upnp-org:device:MediaRenderer:1",
        ssdp_st="urn:schemas-upnp-org:device:MediaRenderer:1",
        upnp={"modelName": "JAM Rhythm"},
        ssdp_location=f"http://{OTHER_HOST}:49152/device.xml",
        ssdp_headers={"_host": HOST},
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_SSDP}, data=advertisement
    )
    assert result["reason"] == "invalid_discovery"
    native_client.get_status.assert_not_called()

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_SSDP},
        data=replace(advertisement, ssdp_location=f"http://{HOST}:49152/device.xml"),
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "discovery_confirm"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 0
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert result["result"].state is ConfigEntryState.LOADED


async def test_media_player_and_music_assistant_service(hass: HomeAssistant, native_client):
    """Match HA service contracts, including the MA stream dispatch shape."""
    entry = await _add_speaker(hass, encoding="percent")
    (state,) = hass.states.async_all("media_player")
    assert state.state == "playing"
    assert state.attributes["volume_level"] == 0.4
    assert state.attributes["media_position"] == 9
    assert state.attributes["media_duration"] == 120
    assert state.attributes["media_title"] == "Synthetic track"
    assert state.attributes.get("media_content_id") is None
    assert entry.runtime_data.update_interval == timedelta(seconds=5)

    for service, data in (
        ("media_play", {}),
        ("media_pause", {}),
        ("media_stop", {}),
        ("volume_set", {"volume_level": 0.37}),
        ("volume_mute", {"is_volume_muted": True}),
        (
            "play_media",
            {
                "media_content_id": MEDIA_URL,
                "media_content_type": "music",
                "enqueue": "replace",
                "extra": {"metadata": {"title": "Synthetic track"}},
            },
        ),
    ):
        await hass.services.async_call(
            "media_player", service, {"entity_id": state.entity_id, **data}, blocking=True
        )
    native_client.play.assert_awaited_once_with()
    native_client.pause.assert_awaited_once_with()
    native_client.stop.assert_awaited_once_with()
    native_client.set_volume.assert_awaited_once_with(37)
    native_client.set_mute.assert_awaited_once_with(True)
    native_client.play_uri.assert_awaited_once_with(MEDIA_URL, UriEncoding.PERCENT)


async def test_partial_failure_identity_latch_and_redaction(hass: HomeAssistant, native_client):
    """Maintain partial availability until an explicit identity mismatch."""
    entry = await _add_speaker(hass)
    coordinator = entry.runtime_data
    (state,) = hass.states.async_all("media_player")
    entity_id = state.entity_id

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["available"] is True
    assert diagnostics["poll_interval_seconds"] == 5
    encoded = json.dumps(diagnostics)
    for secret in (HOST, IDENTITY, DEVICE.name, DEVICE.firmware, MEDIA_URL, PLAYER.title):
        assert secret not in encoded

    native_client.get_status.side_effect = LinkPlayError("status endpoint unavailable")
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "playing"

    native_client.get_player_status.side_effect = LinkPlayError("player endpoint unavailable")
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE
    await coordinator.async_refresh()
    assert coordinator.update_interval == timedelta(seconds=60)

    native_client.get_player_status.side_effect = None
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE

    native_client.get_status.side_effect = None
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "playing"

    native_client.get_status.return_value = replace(DEVICE, identity="uuid:different")
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE
    await hass.services.async_call(
        "media_player", "media_play", {"entity_id": entity_id}, blocking=True
    )
    native_client.play.assert_not_awaited()

    native_client.get_status.side_effect = LinkPlayError("status endpoint unavailable")
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE
    assert (await async_get_config_entry_diagnostics(hass, entry))["available"] is False

    native_client.get_status.side_effect = None
    native_client.get_status.return_value = DEVICE
    native_client.get_player_status.side_effect = LinkPlayError("player endpoint unavailable")
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "idle"
    assert coordinator.update_interval == timedelta(seconds=30)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert await async_get_config_entry_diagnostics(hass, entry) == {"available": False}


async def test_polling_schedule_and_unload(hass: HomeAssistant, native_client):
    """Schedule near five seconds while playing and near thirty while idle."""
    entry = await _add_speaker(hass)
    native_client.get_player_status.reset_mock()
    native_client.get_player_status.return_value = replace(PLAYER, play_state=PlayState.IDLE)

    async_fire_time_changed(hass, utcnow() + timedelta(seconds=2))
    await hass.async_block_till_done()
    native_client.get_player_status.assert_not_awaited()

    async_fire_time_changed(hass, utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done(wait_background_tasks=True)
    native_client.get_player_status.assert_awaited_once()
    assert entry.runtime_data.update_interval == timedelta(seconds=30)
    native_client.get_player_status.reset_mock()

    async_fire_time_changed(hass, utcnow() + timedelta(seconds=10))
    await hass.async_block_till_done()
    native_client.get_player_status.assert_not_awaited()

    async_fire_time_changed(hass, utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done(wait_background_tasks=True)
    native_client.get_player_status.assert_awaited_once()
    native_client.get_player_status.reset_mock()

    assert await hass.config_entries.async_unload(entry.entry_id)
    async_fire_time_changed(hass, utcnow() + timedelta(seconds=90))
    await hass.async_block_till_done(wait_background_tasks=True)
    native_client.get_player_status.assert_not_awaited()


async def test_media_source_error_hides_urls(hass: HomeAssistant, native_client):
    """Map failures to messages that omit the source and media URL."""
    await _add_speaker(hass)
    (state,) = hass.states.async_all("media_player")
    media_source_id = "media-source://media_source/local/synthetic.mp3"
    service_data = {
        "entity_id": state.entity_id,
        "media_content_type": "music",
        "media_content_id": media_source_id,
    }
    with (
        patch(
            "custom_components.jam_rhythm.media_player.media_source.async_resolve_media",
            side_effect=Unresolvable(MEDIA_URL),
        ),
        pytest.raises(HomeAssistantError, match="The media URL could not be resolved") as error,
    ):
        await hass.services.async_call("media_player", "play_media", service_data, blocking=True)
    assert MEDIA_URL not in str(error.value)
    native_client.play_uri.assert_not_awaited()


@pytest.mark.parametrize(
    ("native_error", "message"),
    [
        (PlaybackUnconfirmed, "acknowledged the play command"),
        (CommandRejected, "rejected the command"),
        (TransportError, "HTTP command request failed"),
        (ResponseError, "unexpected command response"),
        (ValueError, "arguments are invalid"),
        (LinkPlayError, "speaker command failed"),
    ],
)
async def test_command_errors_are_distinct_and_hide_urls(
    hass: HomeAssistant, native_client, native_error: type[Exception], message: str
):
    await _add_speaker(hass)
    (entity,) = hass.states.async_all("media_player")
    native_client.play_uri.side_effect = native_error(MEDIA_URL)
    with pytest.raises(HomeAssistantError, match=message) as error:
        await hass.services.async_call(
            "media_player",
            "play_media",
            {
                "entity_id": entity.entity_id,
                "media_content_type": "music",
                "media_content_id": MEDIA_URL,
            },
            blocking=True,
        )
    assert MEDIA_URL not in str(error.value)


async def test_retry_saved_entry_when_speaker_returns(hass: HomeAssistant, native_client):
    """Retry loading a persisted speaker after a startup outage."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Synthetic JAM Rhythm",
        unique_id=speaker_unique_id(IDENTITY),
        data={CONF_HOST: HOST, CONF_URI_ENCODING: "hex"},
    )
    entry.add_to_hass(hass)
    native_client.get_status.side_effect = LinkPlayError("status endpoint unavailable")
    native_client.get_player_status.side_effect = LinkPlayError("player endpoint unavailable")

    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not hass.states.async_all("media_player")

    native_client.get_status.side_effect = None
    native_client.get_player_status.side_effect = None
    async_fire_time_changed(hass, utcnow() + timedelta(seconds=60))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.async_all("media_player")[0].state == "playing"


async def test_imported_player_plain_url_through_native_http(hass: HomeAssistant, socket_enabled):
    """Run the imported-player dispatch through the actual native client and HTTP wire."""
    command_paths: list[str] = []
    fetched = False
    starting = False

    async def native(request: web.Request) -> web.Response:
        nonlocal fetched, starting
        command_paths.append(request.raw_path)
        command = request.query["command"]
        if command == "getStatus":
            return web.json_response({"uuid": "synthetic-native", "DeviceName": "Test JAM Rhythm"})
        if command == "getPlayerStatus":
            if starting:
                starting = False
                return web.json_response({"status": "loading"})
            return web.json_response({"status": "play" if fetched else "stop"})

        assert command == "setPlayerCmd:play:" + stream_url
        async with (
            aiohttp.ClientSession() as session,
            session.get(command.removeprefix("setPlayerCmd:play:")) as response,
        ):
            assert response.status == 200
            assert response.content_type == "audio/mpeg"
            assert await response.read() == b"synthetic stream"
        fetched = starting = True
        return web.Response(text="OK")

    async def stream(request: web.Request) -> web.Response:
        assert request.query["token"] == "synthetic-token"
        return web.Response(body=b"synthetic stream", content_type="audio/mpeg")

    app = web.Application()
    app.router.add_get("/httpapi.asp", native)
    app.router.add_get("/stream.mp3", stream)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        port = runner.addresses[0][1]
        stream_url = f"http://127.0.0.1:{port}/stream.mp3?token=synthetic-token"

        def loopback_client(host, session):
            assert host == HOST
            return Client("127.0.0.1", session, port=port)

        with (
            patch("custom_components.jam_rhythm.config_flow.Client", side_effect=loopback_client),
            patch("custom_components.jam_rhythm.coordinator.Client", side_effect=loopback_client),
        ):
            entry = await _add_speaker(hass, encoding="plain")
            (entity,) = hass.states.async_all("media_player")
            assert entity.state == "idle"
            await hass.services.async_call(
                "media_player",
                "play_media",
                {
                    "entity_id": entity.entity_id,
                    "media_content_id": stream_url,
                    "media_content_type": "music",
                    "enqueue": "replace",
                    "extra": {"metadata": {"title": "Synthetic stream"}},
                },
                blocking=True,
            )
            assert fetched
            assert command_paths.count("/httpapi.asp?command=setPlayerCmd:play:" + stream_url) == 1
            assert hass.states.get(entity.entity_id).state == "playing"
            diagnostics = await async_get_config_entry_diagnostics(hass, entry)
            assert diagnostics["confirmed_uri_encoding"] == "plain"
            assert stream_url not in json.dumps(diagnostics)
            assert await hass.config_entries.async_unload(entry.entry_id)
    finally:
        await runner.cleanup()


async def test_ping_options_reload_and_cancel_keepalive(hass: HomeAssistant, native_client):
    """Keep both settings off for existing entries until explicitly enabled."""
    entry = await _add_speaker(hass)
    assert not entry.runtime_data.wake_on_failure
    assert not entry.runtime_data.periodic_ping

    form = await hass.config_entries.options.async_init(entry.entry_id)
    assert form["type"] is FlowResultType.FORM
    ping_started = asyncio.Event()
    ping_cancelled = asyncio.Event()

    async def pending_ping(*args, **kwargs):
        ping_started.set()
        try:
            await asyncio.Future()
        finally:
            ping_cancelled.set()

    with patch(
        "custom_components.jam_rhythm.coordinator.async_ping", side_effect=pending_ping
    ) as ping:
        result = await hass.config_entries.options.async_configure(
            form["flow_id"], {CONF_WAKE_ON_FAILURE: True, CONF_PERIODIC_PING: True}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done(wait_background_tasks=True)
        assert entry.runtime_data.wake_on_failure
        assert entry.runtime_data.periodic_ping

        async_fire_time_changed(hass, utcnow() + timedelta(seconds=16))
        await asyncio.wait_for(ping_started.wait(), timeout=1)
        ping.assert_awaited_once_with(HOST, count=1, timeout=1, privileged=False)
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert ping_cancelled.is_set()
        async_fire_time_changed(hass, utcnow() + timedelta(seconds=60))
        await hass.async_block_till_done(wait_background_tasks=True)
        ping.assert_awaited_once()


async def test_wake_is_best_effort_and_rate_limited(hass: HomeAssistant, native_client):
    """Continue through a missing socket permission and suppress overlapping pings."""
    entry = await _add_speaker(hass)
    with patch(
        "custom_components.jam_rhythm.coordinator.async_ping",
        side_effect=PermissionError,
    ) as ping:
        await entry.runtime_data._async_ping()
        await entry.runtime_data._async_ping()
        ping.assert_awaited_once()
