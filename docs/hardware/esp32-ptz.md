# ESP32 two-axis PTZ hardware

## Selected hardware

- ESP32 DevKit / ESP32-WROOM-32.
- Two MG996R servos: one Pan axis and one Tilt axis.
- The complete Android phone and its clamp are mounted on the moving two-axis cradle.

## Wiring

| Signal | ESP32 |
|---|---:|
| Pan servo signal | GPIO 18 |
| Tilt servo signal | GPIO 19 |

Power both servos from a separate regulated supply sized for their combined peak/stall current. Do not power MG996R servos from the ESP32 3.3 V pin or its USB regulator. Connect the servo supply ground and ESP32 ground together. Add suitable bulk capacitance near the servo power distribution and keep high-current servo wiring away from sensitive signal wiring.

Use a fuse and a supply with adequate transient response. Brownouts and servo current spikes can reset the ESP32. Do not share a marginal phone charger with the servos.

## Mechanical qualification

The Tilt servo carries gravity torque. Measure the complete phone + clamp mass and the perpendicular offset from the Tilt axis. Static torque is approximately `T = m × 9.81 × d` N·m. Select a conservative safety margin and account for acceleration, friction, arm geometry, clone-to-clone MG996R variation, and supply voltage.

MG996R stall torque is not a continuous operating rating. Balance the phone so its center of mass is close to the Tilt axis. Use a rigid cradle, mechanical stops, strain relief for cables, and a secondary safety tether. Stop testing if a servo buzzes continuously, overheats, stalls, or cannot hold position.

## Calibration defaults

- Pan software range: 8-172 degrees.
- Tilt software range: 35-145 degrees.
- Home: 90/90 degrees.
- Initial slew limit: 20 degrees/second.

These are conservative starting values, not verified safe travel limits. Calibrate with the phone removed, confirm mechanical clearance, then repeat with a dummy load matching the phone's mass and center of gravity. Only mount the phone after the load test passes.

## Feedback limitation

Standard MG996R servos accept position commands but do not provide measured shaft position to the ESP32. Firmware state therefore represents the commanded position, not verified physical position. Detecting slip or actual position requires external feedback or a servo with position telemetry.

## Control safety

Commands must carry a short validity period. Reject expired, malformed, non-finite, or out-of-range targets. Apply slew limits and a deadman timeout. On target loss, wait through a grace period before smoothly returning to Home. A physical power disconnect must remain available during bench testing.

## Control transports

The firmware exposes two channels that share one validation and safety path
(`applyCommand`), so the rules cannot drift between them:

1. **Serial bench interface** (`115200` baud, newline-delimited JSON). No credentials and no
   network; it exists to calibrate and to bring up servos.
2. **HTTPS control channel** (`src/ptz_client.h`). The executor polls
   `GET /api/v1/sites/{site_id}/devices/{device_id}/ptz/commands/next` and reports
   `POST .../ptz/state` with the angles it actually commanded.

The network transport **fails closed**: if the Edge URL, device identity or TLS CA is missing,
the firmware prints `{"net":"disabled","reason":"tls_ca_required"}` and stays on the serial
channel. It never falls back to an unverified connection, because an unauthenticated control
channel is worse than no channel.

Configuration is supplied entirely as build flags so no credential is ever committed:

```ini
build_flags =
  -DAEGIS_WIFI_SSID='"ssid"'
  -DAEGIS_WIFI_PASSWORD='"password"'
  -DAEGIS_EDGE_BASE_URL='"https://nas.example.net"'
  -DAEGIS_SITE_ID='"test-site-01"'
  -DAEGIS_DEVICE_ID='"<device uuid>"'
  -DAEGIS_DEVICE_TOKEN='"<device token>"'
  -DAEGIS_TLS_CA_PEM='"-----BEGIN CERTIFICATE-----\n...\n-----END CERTIFICATE-----\n"'
```

Supply these on the command line or in a local, git-ignored `platformio_override.ini`; never in
the committed `platformio.ini`.

Transport timing: poll every 250 ms with HTTP keep-alive, 3 s request timeout. Edge delivers a
command once and drops it after `valid_for_ms`, so a device that reconnects late cannot replay a
stale target; the executor re-checks the deadline before acting.

## Verification status

The firmware compiles for `esp32dev` (PlatformIO, `esp32dev` board, Arduino framework):
`firmware.bin` about 1.1 MB, RAM 15.9 %, flash 84.2 %. CI runs the same build.

The safety rules (`include/ptz_control.h`) have **no Arduino dependency on purpose**, so the
exact code that runs on the device is compiled and executed by a host test suite:

```bash
pio test -e native -d firmware/esp32-ptz
```

10 host tests cover command acceptance and refusal, TTL bounds, non-finite and out-of-range
targets, STOP holding position, tracker expiry followed by the grace period and Home return,
the manual deadman, slew-rate capping and Home completion. CI runs this too.

It has **not** run on hardware. The servo loop, the HTTPS transport, slew behaviour, the
deadman and the Home return are all unqualified on a real device; the host tests prove the
state machine, not the mechanics or the electrical behaviour. In the meantime the control
loop is exercised by `deploy/nas/ptz-simulator.py`, which speaks the same Edge contract and
applies the same safety rules.



## Bench test sequence

1. Test the ESP32 alone over USB with servos disconnected.
2. Attach one unloaded servo and verify neutral/Home behavior.
3. Add the second unloaded servo.
4. Verify end stops and direction at low speed.
5. Test a dummy load with measured phone-equivalent mass and center of gravity.
6. Monitor supply voltage, current, servo temperature, and ESP32 resets.
7. Only then mount the phone and enable automatic tracking.