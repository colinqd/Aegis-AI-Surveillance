# Android application

Multi-module Android client for site-local capture, event recording and synchronization.

## Modules

- `:app`: application entry point, camera foreground service, and first-run Edge device enrollment UI.
- `:core:camera`: CameraX camera dependencies and capture contracts.
- `:core:ai`: TensorFlow Lite dependency and inference interface (model integration remains outstanding).
- `:core:recording`: CameraX H.264/MP4 segmented recorder, event-window pinning and local retention.
- `:core:ptz`: bounded visual tracking controller.
- `:core:network`: site-scoped NAS recording uploader and MQTT topic helpers.
- `:core:database`: Room event, recording-segment, event-link and durable upload-job persistence.

## Build

Open this directory in Android Studio with JDK 17 and a compatible Android SDK (API 35). The Gradle wrapper is not included yet; use Android Studio's Gradle import or generate a wrapper with a locally installed Gradle distribution.

## Implemented Android recording path

- `CameraMonitorService` starts a camera foreground service and binds the rear CameraX video use case.
- `SegmentedVideoRecorder` writes H.264 MP4 segments to app-private storage, rolls segments according to the recording policy, verifies the video track and computes SHA-256.
- Finalized segment metadata and upload jobs are persisted in Room. Event windows are durable and pin overlapping segments.
- WorkManager schedules constrained NAS upload work. The worker uses the site/device-scoped endpoint, bearer authentication, idempotency key, digest and recording metadata headers, and bounded retry/backoff. It processes queued uploads in batches of eight and schedules subsequent batches until the currently due queue is empty.
- Local retention protects event-pinned recordings and recordings with pending, retrying or failed uploads.

## NAS Edge enrollment and upload setup

1. On the NAS deployment host, create a one-time enrollment grant for the target site (run from the repository root; replace the Site UUID):

   ```sh
   docker compose --env-file deploy/nas/.env -f deploy/nas/docker-compose.edge.yml exec edge-api \
     python -m aegis_edge.create_enrollment --site-id <SITE_UUID> --ttl-hours 24
   ```

   The command prints a high-entropy enrollment code once. Deliver it to the phone through a trusted channel; do not put it in source control, shell scripts, logs, or issue comments.

2. In Aegis, enter the Edge HTTPS base URL, Site ID, and one-time enrollment code. The app exchanges the code at `POST /api/v1/devices/enroll`, checks the returned site scope when supported by the Edge version, stores the device token using Android Keystore AES-GCM encryption, and queues existing `WAITING_CONFIG` recording jobs.
3. Use the same HTTPS hostname that appears in the server certificate. For a LAN-only deployment using the approved internal CA, install that CA on the Android device and ensure the app's network security policy trusts the installed CA. Certificate and hostname verification remain enabled; cleartext HTTP and TLS-bypass modes are not supported.
4. Keep the Edge API reachable over the LAN/VPN. The uploader sends one MP4 at a time, verifies local file size before upload, and relies on the Edge API to verify the received SHA-256 and device/site authorization. Check the local Room state for `UPLOADED` only after a successful HTTP response.

A device token is never shown in the UI or written to logs. Android app data removal also removes the locally encrypted credential; a fresh one-time enrollment grant is then required. The enrollment grant is single-use and expires after the configured TTL.

## Current limitations and release boundary

The Android camera-to-local-recording and durable upload code paths are implemented, but the complete phone-to-NAS workflow has not yet been accepted on physical target hardware. Staging configuration/enrollment, TLS trust, NAS authorization, network interruption recovery and storage-pressure behavior must be validated against a real staging Edge deployment. Do not claim 24/7 reliability or production readiness until the staged physical-device tests pass.

The AI interface has no production model implementation. MQTT client integration, reboot recovery, OEM-specific background execution qualification and real device soak testing remain outstanding. The NAS upload worker is not proof that an end-to-end deployment has been exercised.

## Field validation

See [INIT-025 physical-device soak test](docs/INIT-025-physical-device-soak.md) for the staged smoke, recording, upload, interruption, storage-pressure and 24-hour acceptance protocol.
