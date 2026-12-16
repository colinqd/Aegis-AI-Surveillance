#!/usr/bin/env python3
"""Stand-in for the ESP32 PTZ executor.

The firmware is the real actuator, but it cannot be exercised without hardware. This
simulator speaks the exact same Edge contract as the planned firmware transport, so the
control loop (controller -> Edge -> executor -> state) can be verified end to end:

    GET  /api/v1/sites/{site}/devices/{device}/ptz/commands/next
    POST /api/v1/sites/{site}/devices/{device}/ptz/state

It applies the same safety rules the firmware must apply:

* clamp to the mechanical travel limits;
* slew limit (degrees per second), so a far target is approached, not jumped to;
* reject a command whose expiry has already passed (deadman);
* HOME returns to the calibrated centre, STOP holds position.
"""
from __future__ import annotations

import argparse
import json
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

PAN_MIN, PAN_MAX = 8.0, 172.0
TILT_MIN, TILT_MAX = 35.0, 145.0
HOME_PAN, HOME_TILT = 90.0, 90.0


def build_opener(ca_file: str | None) -> urllib.request.OpenerDirector:
    if ca_file:
        # Verify the chain against the CA the Android debug build trusts. Never disable
        # verification: an unverifiable control channel is worse than no channel.
        context = ssl.create_default_context(cafile=ca_file)
    else:
        context = ssl.create_default_context()
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=context))


def request(opener, method: str, url: str, token: str, device_id: str, body: dict | None = None):
    data = None
    headers = {"Authorization": f"Bearer {token}", "X-Device-ID": device_id}
    if body is not None:
        data = json.dumps(body, separators=(",", ":")).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener.open(req, timeout=15) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        raw = error.read()
        return error.code, (json.loads(raw) if raw else None)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def slew(current: float, target: float, max_step: float) -> float:
    delta = target - current
    if abs(delta) <= max_step:
        return target
    return current + (max_step if delta > 0 else -max_step)


def apply_command(command: dict, pan: float, tilt: float, max_step: float) -> tuple[float, float, str]:
    mode = command["mode"]
    if mode == "HOME":
        return slew(pan, HOME_PAN, max_step), slew(tilt, HOME_TILT, max_step), "applied"
    if mode == "STOP":
        return pan, tilt, "applied"

    target_pan = clamp(float(command["pan_target_deg"]), PAN_MIN, PAN_MAX)
    target_tilt = clamp(float(command["tilt_target_deg"]), TILT_MIN, TILT_MAX)
    return slew(pan, target_pan, max_step), slew(tilt, target_tilt, max_step), "applied"


def main() -> int:
    parser = argparse.ArgumentParser(description="Aegis PTZ executor simulator")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--site-id", required=True)
    parser.add_argument("--device-id", required=True)
    parser.add_argument("--token", required=True)
    parser.add_argument("--ca", default=None, help="CA certificate used to verify the endpoint")
    parser.add_argument("--polls", type=int, default=20)
    parser.add_argument("--interval", type=float, default=0.5)
    parser.add_argument("--slew-deg-per-sec", type=float, default=120.0)
    args = parser.parse_args()

    base = f"{args.base_url.rstrip('/')}/api/v1/sites/{args.site_id}/devices/{args.device_id}/ptz"
    opener = build_opener(args.ca)
    max_step = args.slew_deg_per_sec * args.interval

    pan, tilt = HOME_PAN, HOME_TILT
    applied = 0

    print(f"ptz simulator: {args.device_id} -> {base}", flush=True)
    for poll in range(args.polls):
        status, command = request(opener, "GET", f"{base}/commands/next", args.token, args.device_id)
        if status == 204 or command is None:
            time.sleep(args.interval)
            continue
        if status != 200:
            print(f"  poll {poll}: unexpected status {status}", flush=True)
            time.sleep(args.interval)
            continue

        expires_at = datetime.fromisoformat(command["expires_at"].replace("Z", "+00:00"))
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= datetime.now(timezone.utc):
            print(f"  poll {poll}: command {command['command_id']} expired before execution", flush=True)
            request(
                opener,
                "POST",
                f"{base}/state",
                args.token,
                args.device_id,
                {"command_id": command["command_id"], "mode": command["mode"],
                 "pan_deg": pan, "tilt_deg": tilt, "status": "stale"},
            )
            time.sleep(args.interval)
            continue

        pan, tilt, state = apply_command(command, pan, tilt, max_step)
        request(
            opener,
            "POST",
            f"{base}/state",
            args.token,
            args.device_id,
            {"command_id": command["command_id"], "mode": command["mode"],
             "pan_deg": round(pan, 3), "tilt_deg": round(tilt, 3), "status": state},
        )
        applied += 1
        print(
            f"  poll {poll}: {command['mode']} -> pan={pan:.1f} tilt={tilt:.1f} "
            f"({command['command_id'][:8]})",
            flush=True,
        )
        time.sleep(args.interval)

    print(f"ptz simulator: applied {applied} command(s)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
