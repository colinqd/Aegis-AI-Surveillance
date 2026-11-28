# Aegis architecture overview

## System topology

Aegis uses a hybrid Central + site-local Edge architecture. Each site has an Edge service, normally hosted on its Linux NAS. Android devices capture video, run local inference, and send site-scoped events to Edge. Central coordinates organizations, sites, device inventory, access policy, and privacy-filtered event summaries.

```text
Android camera + AI + local Room DB
       | REST / MQTT (site LAN or secure remote path)
       v
Site Edge (FastAPI) ---- PostgreSQL / recording storage
       | privacy-filtered event outbox
       v
Central management services

Android <---- WebRTC media path ----> authorized viewer
Android ---- PTZ control channel ---> ESP32 ---> Pan/Tilt servos
```

## Data residency

- Raw recordings, evidence files, face images, face embeddings, and person-level biometric records stay on the site Edge/NAS or the Android device.
- Central receives only an explicit allowlist of non-sensitive event metadata required for fleet operations.
- Do not place recording paths, face templates, or biometric identifiers in Central event payloads.
- Encrypt storage and transport; scope every device credential to one site and support revocation.

## Core services

- Android: CameraX capture, on-device inference, event rules, H.264 recording, Room persistence, sync outbox, and PTZ tracking controller.
- Edge: device enrollment, heartbeat ingestion, event API, recording index, local identity/animal data, command broker, and privacy-filtered outbox.
- Central: organization/site/device administration, RBAC, audit, health summaries, and fleet configuration.
- ESP32: deterministic servo actuation, command validation, slew limiting, deadman timeout, and safe return-to-home behavior.

## Media and recording

Use H.264 MP4 segments, typically 30-60 seconds, with a pre-event ring buffer and configurable post-event tail. Persist segment checksums and upload/index state. Resume transfers after network interruption. Real-time video/audio should use WebRTC P2P where possible, with TURN relay as a fallback; do not route high-bandwidth media through the Central API.

## Event and synchronization model

Persist the event and its outbox row in the same database transaction. The outbox publisher leases pending rows, publishes, and only then marks them delivered. Retries must be idempotent. Central payloads must pass a strict privacy allowlist rather than relying on a denylist.

## Reliability

Android 24/7 operation requires a camera foreground service, runtime permissions, reboot recovery, OEM battery-optimization configuration, thermal monitoring, and health reporting. Android vendor firmware can still terminate processes; the product must detect and report loss of service rather than promise uninterrupted operation.

## Implementation status

This document records architecture decisions, not proof of production readiness. API persistence, authentication hardening, migrations, CI, Android runtime behavior, and hardware qualification must be validated independently.