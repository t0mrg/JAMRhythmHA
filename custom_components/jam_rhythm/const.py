"""Constants for the JAM Rhythm integration."""

from hashlib import sha256

from homeassistant.const import Platform

DOMAIN = "jam_rhythm"
PLATFORMS = (Platform.MEDIA_PLAYER,)
CONF_URI_ENCODING = "uri_encoding"
CONF_WAKE_ON_FAILURE = "wake_on_failure"
CONF_PERIODIC_PING = "periodic_ping"
DEFAULT_NAME = "JAM Rhythm"


def speaker_unique_id(identity: str) -> str:
    """Derive a stable registry ID from the native speaker identity."""
    return sha256(identity.encode("utf-8")).hexdigest()
