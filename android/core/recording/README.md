# CameraX segmented recording

`SegmentedVideoRecorder` binds a CameraX `VideoCapture<Recorder>` use case to the supplied Android `LifecycleOwner` and records the back camera into app-private storage:

`<app external files>/Movies/Aegis/segment_<epoch>_<sequence>.mp4`

If app-specific external storage is unavailable, it falls back to the app internal files directory. CameraX Recorder selects a device-supported codec; H.264 AVC in an MP4 container is the common output, but the CameraX Recorder API does not expose a codec selector. This implementation inspects every finalized file with MediaExtractor and accepts only `video/avc`; a non-AVC segment is deleted and reported as an error. Audio is intentionally disabled; no microphone permission is requested.

The default recording policy uses 45-second segments (allowed range 30-60 seconds). When a segment finalizes, the recorder calculates duration, file size, and SHA-256 on a single background executor, then reports the metadata to the service. A failed finalize is retried after a five-second delay.

## Important limitations

- This first slice does not yet implement a pre-event ring buffer, event-triggered pinning, disk quota/retention, Room recording index, or NAS transfer queue.
- Segment metadata is currently emitted to Android logcat by the service. The next persistence step should store it in Room before scheduling Edge/NAS sync.
- Device-specific camera codec availability, thermal behavior, sustained bitrate, and file integrity must be verified on physical Android hardware.
- Camera permission must be granted before the camera foreground service starts. Android/OEM background-start restrictions still apply.
