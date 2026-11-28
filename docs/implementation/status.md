# Implementation status

## Repository bootstrap

- [x] Repository README and ignore rules.
- [x] Architecture overview and privacy/data-residency decisions.
- [x] MG996R / ESP32 hardware wiring and mechanical qualification notes.
- [x] ESP32 PlatformIO project baseline and serial JSON control loop.
- [x] PTZ command JSON Schema.

## Not yet implemented

- [ ] Edge database models and Alembic migrations.
- [ ] Enrollment grant persistence, device token hashing/rotation/revocation, and site-scoped authorization.
- [ ] Heartbeat upsert and device last-seen persistence.
- [ ] Event API idempotency and transactional event + outbox writes.
- [ ] Outbox lease/retry/dead-letter publisher and Central privacy allowlist enforcement.
- [ ] Android multi-module Gradle project, CameraX foreground service, Room persistence, and on-device AI integration.
- [ ] Android visual tracker and PTZ controller integration.
- [ ] ESP32 MQTT over TLS, per-device credentials/ACL, command ACK/state telemetry, watchdog, and secure OTA.
- [ ] Automated tests, CI, dependency scanning, and deployment validation.

## Validation status

The ESP32 firmware is a source baseline only. It has not been compiled, flashed, or tested against physical servos in this repository workflow. The serial interface is for controlled bench testing only; it is not a production network control channel. Calibrate PWM pulse widths and mechanical travel limits with the phone removed before connecting the full payload.

No claim is made that Android 24/7 operation, AI detection accuracy, database durability, or remote media streaming has been validated.