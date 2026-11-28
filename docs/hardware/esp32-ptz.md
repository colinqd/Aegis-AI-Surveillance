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

## Bench test sequence

1. Test the ESP32 alone over USB with servos disconnected.
2. Attach one unloaded servo and verify neutral/Home behavior.
3. Add the second unloaded servo.
4. Verify end stops and direction at low speed.
5. Test a dummy load with measured phone-equivalent mass and center of gravity.
6. Monitor supply voltage, current, servo temperature, and ESP32 resets.
7. Only then mount the phone and enable automatic tracking.