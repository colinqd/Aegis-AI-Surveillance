"""Best-effort MQTT mirror of PTZ traffic.

HTTPS polling stays the authoritative control path: the database is the source of truth and an
executor only acts on a command it fetched. MQTT is an additive push mirror so dashboards and
lower-latency consumers can follow commands and executor state without polling.

Two properties matter:

  - **Disabled by default.** Without ``AEGIS_MQTT_HOST`` the transport is a no-op, so nothing
    changes for an installation that has no broker.
  - **Never fails the request.** A publish error is logged and dropped. A surveillance loop must
    not become unavailable because a broker is down, and a command already committed to the
    database is still delivered by polling.
"""
from __future__ import annotations

import json
import logging
import os
import ssl
import threading
from typing import Protocol

from aegis_edge import mqtt_topics
from aegis_edge.models import PtzCommand, PtzState

logger = logging.getLogger("aegis.ptz.mqtt")


class PtzTransport(Protocol):
    def publish_command(self, command: PtzCommand) -> None: ...

    def publish_state(self, state: PtzState) -> None: ...


class NullTransport:
    """Used when no broker is configured, and by tests that only care about the database."""

    def publish_command(self, command: PtzCommand) -> None:
        return None

    def publish_state(self, state: PtzState) -> None:
        return None


def command_payload(command: PtzCommand) -> dict:
    """Serialises a stored command to the shape of shared/mqtt-schemas/ptz-command.schema.json."""
    payload: dict = {
        "command_id": command.id,
        "mode": command.mode,
        "valid_for_ms": command.valid_for_ms,
    }
    if command.track_id is not None:
        payload["track_id"] = command.track_id
    if command.pan_target_deg is not None:
        payload["pan_target_deg"] = command.pan_target_deg
    if command.tilt_target_deg is not None:
        payload["tilt_target_deg"] = command.tilt_target_deg
    if command.issued_at is not None:
        payload["issued_at"] = command.issued_at.isoformat()
    return payload


def state_payload(state: PtzState) -> dict:
    payload: dict = {
        "device_id": state.device_id,
        "mode": state.mode,
        "status": state.status,
        "pan_deg": state.pan_deg,
        "tilt_deg": state.tilt_deg,
    }
    if state.command_id is not None:
        payload["command_id"] = state.command_id
    if state.reported_at is not None:
        payload["reported_at"] = state.reported_at.isoformat()
    return payload


class MqttPtzTransport:
    """Publishes PTZ traffic. Connects lazily so startup never blocks on the broker."""

    def __init__(self, prefix: str | None = None) -> None:
        self._prefix = prefix
        self._client = None
        self._lock = threading.Lock()
        self._disabled = False

    def _ensure_client(self):
        if self._disabled:
            return None
        if self._client is not None:
            return self._client
        with self._lock:
            if self._client is not None:
                return self._client
            try:
                import paho.mqtt.client as mqtt

                host = os.environ["AEGIS_MQTT_HOST"]
                ca_file = os.getenv("AEGIS_MQTT_CA_FILE")
                port = int(os.getenv("AEGIS_MQTT_PORT", "8883" if ca_file else "1883"))
                client = mqtt.Client(
                    mqtt.CallbackAPIVersion.VERSION2, client_id="aegis-edge-ptz"
                )
                username = os.getenv("AEGIS_MQTT_USERNAME")
                if username:
                    client.username_pw_set(username, os.getenv("AEGIS_MQTT_PASSWORD"))
                if ca_file:
                    client.tls_set(
                        ca_certs=ca_file,
                        cert_reqs=ssl.CERT_REQUIRED,
                        tls_version=ssl.PROTOCOL_TLS_CLIENT,
                    )
                client.connect(host, port, keepalive=30)
                client.loop_start()
                self._client = client
            except Exception as exc:  # pragma: no cover - depends on the environment
                # One failure disables the mirror for the process; the loop keeps working.
                self._disabled = True
                logger.warning("mqtt_ptz_disabled reason=%s", exc)
                return None
        return self._client

    def _publish(self, topic: str, payload: dict) -> None:
        client = self._ensure_client()
        if client is None:
            return
        try:
            client.publish(
                topic, json.dumps(payload, separators=(",", ":"), ensure_ascii=False), qos=1
            )
        except Exception as exc:  # pragma: no cover - depends on the environment
            logger.warning("mqtt_ptz_publish_failed topic=%s error=%s", topic, exc)

    def publish_command(self, command: PtzCommand) -> None:
        self._publish(
            mqtt_topics.ptz_command_topic(command.site_id, command.device_id, self._prefix),
            command_payload(command),
        )

    def publish_state(self, state: PtzState) -> None:
        self._publish(
            mqtt_topics.ptz_state_topic(state.site_id, state.device_id, self._prefix),
            state_payload(state),
        )


_transport: PtzTransport = NullTransport()


def get_transport() -> PtzTransport:
    return _transport


def set_transport(transport: PtzTransport | None) -> None:
    """Replaces the process transport. Tests use this; production sets it from the environment."""
    global _transport
    _transport = transport if transport is not None else NullTransport()


def configure_from_environment() -> PtzTransport:
    """Installs the MQTT mirror when a broker is configured, otherwise keeps the no-op."""
    transport: PtzTransport
    if os.getenv("AEGIS_MQTT_HOST"):
        transport = MqttPtzTransport(os.getenv("AEGIS_MQTT_PREFIX"))
        logger.info("mqtt_ptz_enabled host=%s", os.getenv("AEGIS_MQTT_HOST"))
    else:
        transport = NullTransport()
    set_transport(transport)
    return transport


def publish_safely(publish, entity) -> None:
    """Runs a mirror publish without letting a broker problem reach the caller.

    The command is already committed when this runs; turning a publish error into a failed
    request would report a delivery problem that the authoritative path does not have.
    """
    try:
        publish(entity)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("mqtt_ptz_mirror_failed error=%s", exc)

