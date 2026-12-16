"""Topic naming for the MQTT mirror.

Kept in one place so the publisher, ACLs and any subscriber cannot drift apart. The shape
matches the baseline in docs/baseline/04-api-and-messaging.md.
"""

DEFAULT_PREFIX = "aegis/v1"


def _prefix(prefix: str | None = None) -> str:
    return (prefix or DEFAULT_PREFIX).strip("/")


def ptz_command_topic(site_id: str, device_id: str, prefix: str | None = None) -> str:
    return f"{_prefix(prefix)}/{site_id}/{device_id}/ptz/cmd"


def ptz_state_topic(site_id: str, device_id: str, prefix: str | None = None) -> str:
    return f"{_prefix(prefix)}/{site_id}/{device_id}/ptz/state"
