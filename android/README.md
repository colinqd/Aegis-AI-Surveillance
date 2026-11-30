# Android application

Multi-module Android client for site-local capture, event recording and synchronization.

## Modules

- `:app`: application entry point and camera foreground service.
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
- WorkManager schedules constrained NAS upload work. The worker uses the site/device-scoped endpoint, bearer authentication, idempotency key, digest and recording metadata headers, and bounded retry/backoff.
- Local retention protects event-pinned recordings and recordings with pending, retrying or failed uploads.

## Current limitations and release boundary

The Android camera-to-local-recording and durable upload code paths are implemented, but the complete phone-to-NAS workflow has not yet been accepted on physical target hardware. Staging configuration/enrollment, TLS trust, NAS authorization, network interruption recovery and storage-pressure behavior must be validated against a real staging Edge deployment. Do not claim 24/7 reliability or production readiness until the staged physical-device tests pass.

The AI interface has no production model implementation. MQTT client integration, enrollment/configuration UI, reboot recovery, OEM-specific background execution qualification and real device soak testing remain outstanding. The NAS upload worker is not proof that an end-to-end deployment has been exercised.

## Field validation

See [INIT-025 physical-device soak test](docs/INIT-025-physical-device-soak.md) for the staged smoke, recording, upload, interruption, storage-pressure and 24-hour acceptance protocol.
