# INIT-025 Android physical-device soak test

## Purpose and current release boundary

This is a field-test protocol, not a claim that Android 24/7 monitoring is production-ready. The Android foreground service now starts CameraX rear-camera segmented H.264/MP4 recording, persists finalized segment metadata and durable upload jobs in Room, and schedules the NAS sync worker. The uploader and recorder are implemented in code, but the end-to-end phone-to-NAS path has not yet been accepted on a physical device against a staging NAS.

Do not mark the 24-hour camera-to-NAS test as PASS until the staged checks below pass on the target hardware and staging Edge deployment.

## Test environment

Record these before the run:

- Device model, Android version, build number and OEM firmware
- Aegis app version, Git commit and APK SHA-256
- Battery health, battery percentage and charging state
- Available local storage and NAS free space
- Wi-Fi SSID/VLAN, signal strength and WAN/LAN state
- NAS Edge API version, site ID, device ID and certificate issuer
- Test start/end time in UTC and operator

Use a dedicated staging site and non-production device identity. Never use a production surveillance site for fault injection. Do not place production bearer tokens or private keys in test notes or logs.

## Staged sequence

1. **30-minute foreground-service and camera smoke test:** install the checksum-verified CI APK, grant camera/notification permissions, start/stop monitoring repeatedly, and verify the ongoing notification, rear-camera binding, process lifecycle and clean stop behavior.
2. **2-hour segmented-recording test:** confirm the configured 30–60 second H.264 segments, monotonic start/end timestamps, successful MP4 finalization, SHA-256 metadata, Room index consistency, durable upload-job creation and event-window pinning.
3. **2-hour LAN upload test:** configure a dedicated staging site/device identity and trusted HTTPS endpoint; confirm certificate validation, per-device bearer authorization, idempotent segment PUT, server digest verification and the Room upload state transition. Confirm the NAS index matches local segment IDs, sizes and digests.
4. **2-hour network interruption test:** disable Wi-Fi for 15 minutes, restore it, and verify queued jobs retry without duplicate server records, local file loss or unbounded retry loops.
5. **2-hour storage-pressure test on a disposable test volume:** approach the configured local free-space threshold, confirm recorder stop/resume hysteresis and preserve PINNED / pending-upload segments. Do not fill the NAS production volume.
6. **24-hour continuous soak:** only after steps 1–5 pass. Keep the phone on its intended power/thermal setup. Capture periodic health snapshots and do not disable Android/OEM power protections on the user's everyday device.

## Evidence to collect

Use ADB to capture:
- `dumpsys activity services com.aegis.surveillance` and `dumpsys notification`
- `dumpsys battery` and `dumpsys thermalservice` (where supported)
- `df -h /sdcard`
- Logcat output filtered to Aegis, CameraX, WorkManager and upload errors
- Local segment count, byte total, oldest/newest timestamps and SHA-256 sample verification
- Room recording-index and upload-job state counts
- NAS indexed segment count, accepted bytes, duplicate/idempotency count, failed/retry queue count and free space
- Thermal throttling, camera disconnects, process restarts, skipped segment windows and WorkManager delays
- Before/after battery percentage and temperature; note screen state and charging status

Redact bearer tokens, Wi-Fi credentials, private IPs and household media from evidence before publishing.

## Pass / fail gates

PASS requires: no unexplained recording gaps; each finalized local segment has a matching Room index row and upload job; each accepted NAS segment has the expected size and SHA-256; retries are idempotent; PINNED segments are preserved; free-space stop/resume thresholds behave as configured; TLS certificate validation remains enabled; and no secrets appear in logs.

A single missing segment, digest mismatch, unauthorized upload, TLS verification bypass, dropped protected file, unrecoverable upload job, thermal shutdown or unbounded local storage growth is FAIL and blocks production rollout.

## Result record

| Field | Value |
|---|---|
| Test ID | |
| Device / Android version | |
| App build / commit | |
| Start UTC / End UTC | |
| Duration | |
| Segment count / bytes | |
| NAS accepted count / bytes | |
| Retries / duplicates / failures | |
| Max battery temperature | |
| Thermal throttling / process restart | |
| Data integrity sample result | |
| Outcome / evidence location | |
| Operator sign-off | |

## Obtain the exact CI APK for the field run

The Android CI workflow uploads a seven-day artifact named `aegis-android-debug-apk` containing `app-debug.apk` and `app-debug.apk.sha256`.

1. Open the PR's latest successful **Android CI** run and download the artifact.
2. In the extracted directory run `sha256sum -c app-debug.apk.sha256`; do not install if the checksum fails.
3. Record the workflow Run ID, commit SHA, APK SHA-256, Android version and device model in the test record.
4. Install on the dedicated staging device with `adb install -r app-debug.apk` and confirm the package/build identity before starting the smoke test.

The APK is a debug build for staging validation only. It is not a signed production release and does not establish production readiness.
