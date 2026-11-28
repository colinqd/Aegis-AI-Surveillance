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
- [x] Android camera foreground service lifecycle baseline.
- [x] CameraX back-camera video capture and rolling 45-second segments in app-private storage; finalized files are inspected and only H.264 AVC (`video/avc`) is accepted.
- [x] Segment finalization metadata: duration, byte size, SHA-256, and start/end timestamps.
- [x] Room v2 recording segment index with a non-destructive v1-to-v2 migration.
- [x] Durable event capture windows and idempotent event-to-segment links; overlapping finalized segments are marked PINNED.
- [x] Android debug-build CI workflow and recording-policy unit tests.

## Not yet implemented or validated

- [ ] Frame-accurate pre-event ring buffer or short-chunk clip extraction; current pinning retains whole overlapping 45-second segments.
- [ ] Automatic event-source integration that invokes the recording marker.
- [ ] Disk quota, retention cleanup, event-window expiry, and durable NAS upload/sync queue.
- [ ] Android real-time inference model loading and person/animal/face/fall pipelines.
- [ ] Android secure credential storage, API enrollment flow, authenticated REST calls, and MQTT TLS client integration.
- [ ] Android reboot recovery, thermal/battery policy, OEM-specific 24/7 soak tests, and WebRTC preview/two-way audio.
- [ ] Central ingestion consumer and end-to-end outbox integration tests against PostgreSQL + MQTT.
- [ ] ESP32 MQTT/TLS transport, per-device ACL, ACK/state telemetry, replay protection, secure OTA, and physical servo qualification.
- [ ] Full system deployment and end-to-end acceptance tests.

## Validation status

The current branch contains source code and CI workflows. The latest Android and Edge workflow runs must be checked against the current branch head before merge. The CameraX recorder has not yet been tested on a physical Android device. No claim is made that camera capture, H.264 segment output, 24/7 operation, AI accuracy, MQTT broker integration, or physical servo behavior has been hardware-validated. Android/OEM camera and foreground-service behavior must be qualified on the actual target devices.
