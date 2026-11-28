# CameraX segmented recording

`SegmentedVideoRecorder` binds a CameraX `VideoCapture<Recorder>` use case to the supplied Android `LifecycleOwner` and records the back camera into app-private storage:

`<app external files>/Movies/Aegis/<segment-uuid>.mp4`

If app-specific external storage is unavailable, it falls back to the app internal files directory. CameraX Recorder selects a device-supported codec; H.264 AVC in an MP4 container is the common output, but the CameraX Recorder API does not expose a codec selector. This implementation inspects every finalized file with MediaExtractor and accepts only `video/avc`; a non-AVC segment is deleted and reported as an error. Audio is intentionally disabled; no microphone permission is requested.

The default recording policy uses 45-second segments (allowed range 30–60 seconds). When a segment finalizes, the recorder calculates duration, file size, and SHA-256 on a single background executor, then reports metadata to the service. A failed finalize is retried after a five-second delay.

## Local Room index and event pinning

Finalized segments are indexed in the local Room database with local path, start/end timestamps, duration, byte size, SHA-256, codec MIME, and lifecycle state. Recording metadata and local file paths remain on the Android device and are not sent to Central.

The database schema is version 3 and includes non-destructive migrations from v1 to v2 and v2 to v3. Version 3 adds a durable recording upload-job table. The database provider is a process-wide singleton.

The service accepts an explicit event marker through `CameraMonitorService.ACTION_MARK_EVENT`, with `EXTRA_EVENT_ID` and optional `EXTRA_EVENT_AT_EPOCH_MS`. The default event window is 10 seconds before and 20 seconds after the event. Already-finalized segments intersecting the window are pinned immediately; segments finalized later are matched against the persisted event window and pinned as well. Event-to-segment links use a composite key and are idempotent.

**Important precision limitation:** pinning is segment-granular, not frame-accurate. With 45-second files, an event may retain up to roughly one whole segment beyond either requested boundary. It does not trim or concatenate clips. A true short rolling buffer requires shorter internal chunks or a separate encoded ring buffer.

## Storage pressure, quota, and retention

`SegmentedVideoRecorder` checks available filesystem space every 10 seconds. It stops the active segment below 512 MiB free and only resumes when at least 1 GiB is free (hysteresis); it checks before every new segment and retries every 30 seconds while waiting. `RecordingRetentionWorker` runs every six hours. It enforces a soft 10 GiB local quota and expires unconfigured local recordings after seven days. It never selects PINNED segments or segments whose NAS jobs are pending, uploading, retrying, or terminally failed. When the quota is exceeded, it removes the oldest eligible files first. Deletion is claimed in Room before file removal, and interrupted deletion claims are recovered on the next run. Event-window expiry is not yet implemented, so event-pinned files remain protected until an explicit event-retention policy is added.

## NAS upload queue

Each finalized segment creates a durable `recording_upload_jobs` row in the same Room transaction as its metadata. The Android client uses WorkManager with connected-network constraints, a one-time trigger after segment finalization, and a 15-minute periodic reconciliation. Upload state survives process death; stale UPLOADING leases are recovered. Retries use exponential delay from 30 seconds up to six hours and stop after 12 attempts. HTTP 507 (NAS reserve exhausted) is treated as retryable. The bearer credential and NAS settings are encrypted using an AES-GCM key held by Android Keystore.

The client contract is `PUT /api/v1/sites/{siteId}/devices/{deviceId}/recordings/{segmentId}` with the MP4 body and SHA-256 / timestamp / codec headers. The endpoint must require HTTPS and bearer authentication, verify the digest, and make `segmentId` idempotent. The site-local FastAPI receiver is implemented with device/site authorization, bounded streaming writes, SHA-256 validation, idempotent segment IDs, atomic file placement, and metadata sidecars. The Android-to-NAS path has not yet been exercised against a deployed NAS and TLS certificate. The configuration API is exposed through `NasSyncConfigStore.save(context, NasSyncConfig(...))`; no settings UI or enrollment-to-NAS credential provisioning exists yet.

## Remaining limitations

- Event-window expiry and exact clip extraction are not implemented.
- No event source is wired to call the service action automatically; AI/event ingestion must invoke the marker action.
- CameraX codec availability, sustained thermal behavior, bitrate, file integrity, and 24/7 operation must be verified on physical Android hardware.
- Camera permission must be granted before the camera foreground service starts. Android/OEM background-start restrictions still apply.
