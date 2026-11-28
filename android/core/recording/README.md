# CameraX segmented recording

`SegmentedVideoRecorder` binds a CameraX `VideoCapture<Recorder>` use case to the supplied Android `LifecycleOwner` and records the back camera into app-private storage:

`<app external files>/Movies/Aegis/segment_<epoch>_<sequence>.mp4`

If app-specific external storage is unavailable, it falls back to the app internal files directory. CameraX Recorder selects a device-supported codec; H.264 AVC in an MP4 container is the common output, but the CameraX Recorder API does not expose a codec selector. This implementation inspects every finalized file with MediaExtractor and accepts only `video/avc`; a non-AVC segment is deleted and reported as an error. Audio is intentionally disabled; no microphone permission is requested.

The default recording policy uses 45-second segments (allowed range 30–60 seconds). When a segment finalizes, the recorder calculates duration, file size, and SHA-256 on a single background executor, then reports metadata to the service. A failed finalize is retried after a five-second delay.

## Local Room index and event pinning

Finalized segments are indexed in the local Room database with local path, start/end timestamps, duration, byte size, SHA-256, codec MIME, and lifecycle state. Recording metadata and local file paths remain on the Android device and are not sent to Central.

The database schema is version 2 and includes a non-destructive migration from the existing version 1 local-event schema. The database provider is a process-wide singleton.

The service accepts an explicit event marker through `CameraMonitorService.ACTION_MARK_EVENT`, with `EXTRA_EVENT_ID` and optional `EXTRA_EVENT_AT_EPOCH_MS`. The default event window is 10 seconds before and 20 seconds after the event. Already-finalized segments intersecting the window are pinned immediately; segments finalized later are matched against the persisted event window and pinned as well. Event-to-segment links use a composite key and are idempotent.

**Important precision limitation:** pinning is segment-granular, not frame-accurate. With 45-second files, an event may retain up to roughly one whole segment beyond either requested boundary. It does not trim or concatenate clips. A true short rolling buffer requires shorter internal chunks or a separate encoded ring buffer.

## Remaining limitations

- No storage quota enforcement, retention cleanup, event-window expiry, or NAS upload queue yet.
- No event source is wired to call the service action automatically; AI/event ingestion must invoke the marker action.
- CameraX codec availability, sustained thermal behavior, bitrate, file integrity, and 24/7 operation must be verified on physical Android hardware.
- Camera permission must be granted before the camera foreground service starts. Android/OEM background-start restrictions still apply.
