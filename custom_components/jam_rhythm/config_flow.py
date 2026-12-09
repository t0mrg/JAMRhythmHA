"""Configure the speaker by address or confirm a supported SSDP advertisement."""

from collections.abc import Mapping
from ipaddress import IPv4Address
from typing import Any
from urllib.parse import urlsplit

import probatio
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
)
from homeassistant.helpers.service_info.ssdp import ATTR_UPNP_MODEL_NAME, SsdpServiceInfo

from .const import (
    CONF_PERIODIC_PING,
    CONF_URI_ENCODING,
    CONF_WAKE_ON_FAILURE,
    DEFAULT_NAME,
    DOMAIN,
    speaker_unique_id,
)
from .linkplay import Client, LinkPlayError, UriEncoding

_URI_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=[
            SelectOptionDict(value=UriEncoding.HEX.value, label="UTF-8 hexadecimal"),
            SelectOptionDict(value=UriEncoding.PLAIN.value, label="Plain URL"),
            SelectOptionDict(value=UriEncoding.PERCENT.value, label="Percent-encoded URL"),
        ]
    )
)


class JamConfigFlow(ConfigFlow, domain=DOMAIN):
    """Validate a native API response before accepting a speaker."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> "JamOptionsFlow":
        """Expose experimental ICMP options for existing speakers."""
        return JamOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Request an IPv4 address from the user."""
        return await self._async_manual("user", user_input, {})

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow an address or playback encoding change."""
        return await self._async_manual(
            "reconfigure", user_input, self._get_reconfigure_entry().data
        )

    async def _async_manual(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
        defaults: Mapping[str, Any],
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                host = _speaker_address(user_input[CONF_HOST])
            except ValueError:
                errors[CONF_HOST] = "invalid_host"
            else:
                entry = self._get_reconfigure_entry() if step_id == "reconfigure" else None
                if entry is None or entry.data[CONF_HOST] != host:
                    self._async_abort_entries_match({CONF_HOST: host})
                coordinator = getattr(entry, "runtime_data", None)
                client = (
                    coordinator.client
                    if coordinator and coordinator.client.host == host
                    else Client(host, async_get_clientsession(self.hass))
                )
                try:
                    status = await client.get_status()
                except LinkPlayError:
                    errors["base"] = "cannot_connect"
                else:
                    await self.async_set_unique_id(
                        speaker_unique_id(status.identity), raise_on_progress=False
                    )
                    data = {
                        CONF_HOST: host,
                        CONF_URI_ENCODING: UriEncoding(
                            user_input.get(CONF_URI_ENCODING, UriEncoding.HEX)
                        ).value,
                    }
                    if entry is not None:
                        self._abort_if_unique_id_mismatch()
                        return self.async_update_reload_and_abort(entry, data_updates=data)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title=status.name or DEFAULT_NAME, data=data)

        selected = user_input if user_input is not None else defaults
        host_key = (
            probatio.Required(CONF_HOST, default=selected[CONF_HOST])
            if CONF_HOST in selected
            else probatio.Required(CONF_HOST)
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=probatio.Schema(
                {
                    host_key: str,
                    probatio.Required(
                        CONF_URI_ENCODING,
                        default=selected.get(CONF_URI_ENCODING, UriEncoding.HEX.value),
                    ): _URI_SELECTOR,
                }
            ),
            errors=errors,
        )

    async def async_step_ssdp(self, discovery_info: SsdpServiceInfo) -> ConfigFlowResult:
        """Probe only a matching model at the advertising source address."""
        if discovery_info.upnp.get(ATTR_UPNP_MODEL_NAME) != DEFAULT_NAME:
            return self.async_abort(reason="not_jam_rhythm")
        try:
            source = _speaker_address(discovery_info.ssdp_headers.get("_host"))
            location = urlsplit(discovery_info.ssdp_location or "")
        except ValueError:
            return self.async_abort(reason="invalid_discovery")
        if (
            not IPv4Address(source).is_private
            or location.scheme != "http"
            or location.hostname != source
            or location.username is not None
        ):
            return self.async_abort(reason="invalid_discovery")

        self._async_abort_entries_match({CONF_HOST: source})
        try:
            status = await Client(source, async_get_clientsession(self.hass)).get_status()
        except LinkPlayError:
            return self.async_abort(reason="cannot_connect")
        await self.async_set_unique_id(speaker_unique_id(status.identity))
        self._abort_if_unique_id_configured()

        self._discovered_host = source
        self._discovered_name = status.name or DEFAULT_NAME
        self.context["title_placeholders"] = {"name": self._discovered_name}
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Require user confirmation before saving a discovered speaker."""
        if user_input is None:
            return self.async_show_form(
                step_id="discovery_confirm",
                description_placeholders={"name": self._discovered_name},
            )
        self._async_abort_entries_match({CONF_HOST: self._discovered_host})
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=self._discovered_name,
            data={
                CONF_HOST: self._discovered_host,
                CONF_URI_ENCODING: UriEncoding.HEX.value,
            },
        )


class JamOptionsFlow(OptionsFlowWithReload):
    """Configure optional ICMP packets for a speaker."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Save settings and reload the speaker."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        key, default=self.config_entry.options.get(key, False)
                    ): BooleanSelector()
                    for key in (CONF_WAKE_ON_FAILURE, CONF_PERIODIC_PING)
                }
            ),
        )


def _speaker_address(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Expected an IPv4 address")
    ip = IPv4Address(value.strip())
    if ip.is_unspecified or ip.is_loopback or ip.is_multicast or ip.is_reserved:
        raise ValueError("Expected a unicast IPv4 address on the network")
    return str(ip)
