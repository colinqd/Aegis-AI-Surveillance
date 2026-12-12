import json
import os
import ssl
import time
from datetime import datetime, timedelta, timezone
import paho.mqtt.client as mqtt
from sqlalchemy import or_, select
from aegis_edge.db import SessionLocal
from aegis_edge.models import OutboxEvent, Event

MAX_ATTEMPTS = 12
LEASE_SECONDS = 30
BATCH_SIZE = 25


def mqtt_client() -> mqtt.Client:
    host = os.environ["AEGIS_MQTT_HOST"]
    ca_file = os.getenv("AEGIS_MQTT_CA_FILE")
    # TLS is required when a CA is supplied; without one the operator is explicitly running a
    # plaintext broker, so the default port follows the same decision.
    port = int(os.getenv("AEGIS_MQTT_PORT", "8883" if ca_file else "1883"))
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="aegis-edge-outbox")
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
    return client


def connect_with_retry(max_delay: float = 60.0) -> mqtt.Client:
    """Waits for the broker instead of exiting.

    The worker is a long-lived service started alongside the broker. Crashing on a boot-time
    outage would leave the container restart-looping with no outbox progress, so a failed
    connect is retried with capped exponential backoff.
    """
    attempt = 0
    while True:
        try:
            return mqtt_client()
        except Exception as exc:
            attempt += 1
            delay = min(max_delay, 2 ** min(attempt, 6))
            print(f"outbox: broker unreachable ({exc}); retrying in {delay}s", flush=True)
            time.sleep(delay)


def claim_batch() -> list[int]:
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        rows = db.scalars(
            select(OutboxEvent)
            .where(
                OutboxEvent.status == "pending",
                OutboxEvent.available_at <= now,
                or_(OutboxEvent.lease_until.is_(None), OutboxEvent.lease_until < now),
            )
            .order_by(OutboxEvent.id)
            .limit(BATCH_SIZE)
            .with_for_update(skip_locked=True)
        ).all()
        ids = []
        for row in rows:
            row.lease_until = now + timedelta(seconds=LEASE_SECONDS)
            row.attempts += 1
            ids.append(row.id)
        return ids


def load_message(row_id: int) -> tuple[str, str] | None:
    with SessionLocal() as db:
        row = db.get(OutboxEvent, row_id)
        if not row or row.status != "pending":
            return None
        event = db.get(Event, row.event_id)
        if not event:
            return None
        topic = f"aegis/v1/{event.site_id}/events"
        return topic, json.dumps(row.payload, separators=(",", ":"), ensure_ascii=False)


def mark_published(row_id: int) -> None:
    with SessionLocal.begin() as db:
        row = db.get(OutboxEvent, row_id)
        if row and row.status == "pending":
            row.status = "published"
            row.published_at = datetime.now(timezone.utc)
            row.lease_until = None
            row.last_error = None


def mark_failed(row_id: int, error: str) -> None:
    with SessionLocal.begin() as db:
        row = db.get(OutboxEvent, row_id)
        if not row or row.status != "pending":
            return
        row.lease_until = None
        row.last_error = error[:1000]
        if row.attempts >= MAX_ATTEMPTS:
            row.status = "dead"
        else:
            delay = min(3600, 2 ** min(row.attempts, 10))
            row.available_at = datetime.now(timezone.utc) + timedelta(seconds=delay)


def run_forever() -> None:
    client = connect_with_retry()
    try:
        while True:
            ids = claim_batch()
            if not ids:
                time.sleep(1)
                continue
            for row_id in ids:
                message = load_message(row_id)
                if not message:
                    mark_failed(row_id, "outbox row or source event missing")
                    continue
                topic, payload = message
                try:
                    info = client.publish(topic, payload, qos=1, retain=False)
                    info.wait_for_publish(timeout=10)
                    if not info.is_published():
                        raise TimeoutError("MQTT publish did not complete")
                    mark_published(row_id)
                except Exception as exc:
                    mark_failed(row_id, str(exc))
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    run_forever()
