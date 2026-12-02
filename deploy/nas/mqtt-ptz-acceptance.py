#!/usr/bin/env python3
"""Verifies that a PTZ command reaches an MQTT broker.

Subscribes to the site's command topic, issues a command through the site administration API,
and asserts the broker delivered it with a payload matching
shared/mqtt-schemas/ptz-command.schema.json.

Usage:
    python mqtt-ptz-acceptance.py --broker 127.0.0.1 --port 18830 \
        --site test-site-01 --device <executor-uuid> \
        --edge-url http://127.0.0.1:8080 \
        --user-id <site-user-uuid> --token <site-user-token> [--mode MANUAL]
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.request

import paho.mqtt.client as mqtt


def issue_command(args) -> int:
    body = {"device_id": args.device, "mode": args.mode, "valid_for_ms": 800}
    if args.mode in ("TRACK", "MANUAL"):
        body["pan_target_deg"] = args.pan
        body["tilt_target_deg"] = args.tilt
    request = urllib.request.Request(
        f"{args.edge_url.rstrip('/')}/api/v1/admin/sites/{args.site}/ptz/commands",
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {args.token}",
            "X-Site-User-ID": args.user_id,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as error:
        print(f"FAIL: command rejected HTTP {error.code}: {error.read().decode()[:200]}")
        return error.code


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--broker", required=True)
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--site", required=True)
    parser.add_argument("--device", required=True)
    parser.add_argument("--edge-url", required=True)
    parser.add_argument("--user-id", required=True)
    parser.add_argument("--token", required=True)
    parser.add_argument("--mode", default="MANUAL")
    parser.add_argument("--pan", type=float, default=120.0)
    parser.add_argument("--tilt", type=float, default=70.0)
    parser.add_argument("--timeout", type=float, default=15.0)
    args = parser.parse_args()

    expected_topic = f"aegis/v1/{args.site}/{args.device}/ptz/cmd"
    received: list[tuple[str, dict]] = []
    subscribed = threading.Event()

    def on_connect(client, userdata, flags, reason_code, properties=None):
        client.subscribe(f"aegis/v1/{args.site}/+/ptz/cmd", qos=1)

    def on_subscribe(client, userdata, mid, reason_codes, properties=None):
        subscribed.set()

    def on_message(client, userdata, message):
        try:
            received.append((message.topic, json.loads(message.payload.decode())))
        except Exception as error:  # noqa: BLE001 - report, do not mask
            print(f"FAIL: undecodable payload on {message.topic}: {error}")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="aegis-mqtt-acceptance")
    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    client.connect(args.broker, args.port, keepalive=30)
    client.loop_start()

    try:
        if not subscribed.wait(timeout=10):
            print("FAIL: subscription was not acknowledged by the broker")
            return 1

        status = issue_command(args)
        if status not in (200, 201):
            return 1
        print(f"issued {args.mode} command (HTTP {status})")

        deadline = time.time() + args.timeout
        while time.time() < deadline and not received:
            time.sleep(0.1)
        if not received:
            print(f"FAIL: no message on {expected_topic} within {args.timeout}s")
            return 1

        topic, payload = received[0]
        print(f"received on {topic}")
        print(f"payload: {json.dumps(payload, ensure_ascii=False, sort_keys=True)}")

        problems = []
        if topic != expected_topic:
            problems.append(f"topic was {topic}, expected {expected_topic}")
        if payload.get("mode") != args.mode:
            problems.append(f"mode was {payload.get('mode')!r}")
        if not payload.get("command_id"):
            problems.append("command_id missing")
        if args.mode in ("TRACK", "MANUAL"):
            # The schema requires both angles for these modes.
            if payload.get("pan_target_deg") is None or payload.get("tilt_target_deg") is None:
                problems.append("angles missing for a mode that requires them")
        extra = set(payload) - {
            "command_id", "mode", "track_id", "pan_target_deg",
            "tilt_target_deg", "valid_for_ms", "issued_at",
        }
        if extra:
            problems.append(f"additional properties not allowed by the schema: {sorted(extra)}")

        if problems:
            for problem in problems:
                print(f"FAIL: {problem}")
            return 1
        print("RESULT: PASS - PTZ command mirrored to MQTT")
        return 0
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    sys.exit(main())
