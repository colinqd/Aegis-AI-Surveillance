# INIT-025 Android physical-device soak test

## Purpose and current release boundary

This is a field-test protocol, not a claim that Android 24/7 monitoring is already production-ready. The current Android README documents that the foreground service is still a lifecycle baseline and is not wired to open CameraX or continuously record. The NAS upload worker and recording modules exist, but the end-to-end phone-to-NAS path has not been exercised on a physical device.

Do not mark the 24-hour camera-to-NAS test as PASS until the foreground service, CameraX pipeline, durable segment index and NAS sync are integrated in the test build.

## Test environment

Record these before the run:

- Device model, Android version, build number and OEM firmware
- Aegis app version, Git commit and APK SHA-256
- Battery health, battery percentage and charging state
- Available local storage and NAS free space
- Wi-Fi SSID/VLAN, signal strength and WAN/LAN state
- NAS Edge API version, site ID, device ID and certificate issuer
- Test start/end time in UTC and operator

Use a dedicated staging site and non-production device identity. Never use a production surveillance site for fault injection.

## Staged sequence

1. **30-minute foreground-service smoke test:** start/stop repeatedly; verify notification, camera permission handling and that the process remains alive. Current code can only establish the implemented service-lifecycle baseline.
2. **2-hour recording integration test (once recording is wired):** confirm 30–60 second H.264 segments, monotonic timestamps, file finalization, SHA-256 metadata and Room index consistency.
3. **2-hour LAN upload test:** confirm HTTPS certificate validation, per-device bearer authentication, idempotent segment PUT, server digest verification and local upload state transition.
4. **2-hour network interruption test:** disable Wi-Fi for 15 minutes, restore it, and verify queued jobs retry without duplicate server records or local file loss.
5. **2-hour storage pressure test on a disposable test volume:** approach the configured free-space threshold, confirm recorder stop/resume hysteresis and preserve PINNED / pending-upload segments. Do not fill the NAS production volume.
6. **24-hour continuous soak:** only after steps 1–5 pass. Keep the phone on its intended power/thermal setup. Capture periodic health snapshots and do not disable Android/OEM power protections on the user's everyday device.

## Evidence to collect

Use ADB to capture:
- dumpsys activity services com.aegis.surveillance and dumpsys notification
- dumpsys battery and dumpsys thermalservice (where supported)
- df -h /sdcard
- logcat output filtered to Aegis, CameraX, WorkManager and upload errors
- Local segment count, byte total, oldest/newest timestamps and SHA-256 sample verification
- NAS indexed segment count, accepted bytes, duplicate/idempotency count, failed/retry queue count and free space
- Thermal throttling, camera disconnects, process restarts, skipped segment windows and WorkManager delays
- Before/after battery percentage and temperature; note screen state and charging status

Redact bearer tokens, Wi-Fi credentials, private IPs and household media from evidence before publishing.

## Pass / fail gates

PASS requires: no unexplained recording gaps; each finalized local segment has a matching index row; each accepted NAS segment has the expected size and SHA-256; retries are idempotent; PINNED segments are preserved; free-space stop/resume thresholds behave as configured; no certificate bypass; and no secrets appear in logs.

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

The APK is a debug build for staging validation only. It is not a signed production release and does not establish that the 24-hour recording-to-NAS pipeline is implemented.
