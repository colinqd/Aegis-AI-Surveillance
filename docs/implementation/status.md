# Implementation status

## Implemented in the current development branch

- [x] Repository README, ignore rules, architecture overview, and privacy/data-residency decisions.
- [x] ESP32 MG996R hardware guidance, conservative limits, PlatformIO source baseline, and PTZ command schema.
- [x] INIT-011 device enrollment with one-time site-scoped grants and HMAC-SHA-256 device credentials.
- [x] INIT-012 persisted device heartbeats and last-seen tracking.
- [x] INIT-013 idempotent event ingestion with transactional event + outbox insertion.
- [x] INIT-014 leased MQTT QoS 1 outbox publisher with TLS, retries, dead-letter state, and a strict Central payload allowlist.
- [x] Alembic initial Edge database migration and Python CI workflow.
- [x] INIT-015 Android Gradle multi-module foundation: app, CameraX, TFLite interface, recording policy, PTZ tracking controller, networking helpers, and Room local event storage.
- [x] Android camera foreground-service lifecycle baseline and debug-build CI workflow.

## Not yet implemented or validated

- [ ] Edge administrator RBAC, enrollment grant management API, rate limiting, token rotation/revocation API, and comprehensive audit logs.
- [ ] Central ingestion consumer and end-to-end outbox integration tests against PostgreSQL + MQTT.
- [ ] Android real CameraX capture, H.264 segment writer, pre-event ring buffer, and durable upload/sync worker.
- [ ] Android model loading, person/animal/face/fall inference pipelines, and accuracy/performance benchmarks.
- [ ] Android secure credential storage, API enrollment flow, authenticated REST calls, and MQTT TLS client integration.
- [ ] Android reboot recovery, thermal/battery policy, OEM-specific 24/7 soak tests, and WebRTC preview/two-way audio.
- [ ] ESP32 MQTT/TLS transport, per-device ACL, ACK/state telemetry, replay protection, secure OTA, and physical servo qualification.
- [ ] Full system deployment and end-to-end acceptance tests.

## Validation status

The current branch contains source code and CI workflows. The GitHub Actions workflows must complete successfully before merge. No claim is made that Android camera capture, 24/7 operation, AI accuracy, MQTT broker integration, database production migrations, or physical servo behavior has been validated. The ESP32 serial firmware remains a bench-test baseline only.
