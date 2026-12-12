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
- [x] Segment finalization metadata: duration, byte size, SHA-256, and start/end timestamps; UUID segment IDs match the NAS API contract.
- [x] Android recording disk-pressure guard: stop below 512 MiB free, resume at 1 GiB, check every 10 seconds, and retry while waiting.
- [x] Room v3 recording segment index and durable upload-job queue with non-destructive v1-to-v2 and v2-to-v3 migrations.
- [x] Durable event capture windows and idempotent event-to-segment links; overlapping finalized segments are marked PINNED.
- [x] Android debug-build CI workflow and recording-policy unit tests.

## Not yet implemented or validated

- [ ] Frame-accurate pre-event ring buffer or short-chunk clip extraction; current pinning retains whole overlapping 45-second segments.
- [ ] Automatic event-source integration that invokes the recording marker.
- [x] Soft 10 GiB recording quota, six-hour retention worker, and seven-day expiry for unconfigured non-pinned recordings; active/retrying uploads and event-pinned segments are protected.
- [x] Durable Room NAS upload queue, Android Keystore AES-GCM credential storage, WorkManager network-constrained uploader, idempotency/digest headers, retry handling, periodic reconciliation, and server-side digest verification tests.
- [x] Site-local FastAPI streaming receiver with device/site authorization, SHA-256 validation, bounded streaming writes, idempotency, metadata sidecars, and a configurable NAS free-space reserve.
- [x] Authenticated NAS storage status endpoint and fail-closed mount validation to prevent writes to the container root when the NAS volume is absent.
- [ ] NAS enrollment/configuration UI, event-window expiry, NAS-side archival/deletion retention policy, and end-to-end Android-to-NAS deployment verification.
- [ ] Android real-time inference model loading and person/animal/face/fall pipelines.
- [ ] Device enrollment UI, authenticated Edge REST calls, and MQTT TLS client integration.
- [ ] Android reboot recovery, thermal/battery policy, OEM-specific 24/7 soak tests, and WebRTC preview/two-way audio.
- [ ] Central ingestion consumer and end-to-end outbox integration tests against PostgreSQL + MQTT.
- [ ] ESP32 MQTT/TLS transport, per-device ACL, ACK/state telemetry, replay protection, secure OTA, and physical servo qualification.
- [ ] Full system deployment and end-to-end acceptance tests.

## Validation status

The current branch contains source code and CI workflows. Edge API CI passed for integrity implementation commit efd4c71. Android CI for the same head is still running; no physical NAS restore or Android hardware validation has been performed. No physical Android/NAS hardware validation has been performed. The CameraX recorder has not yet been tested on a physical Android device. No claim is made that camera capture, H.264 segment output, 24/7 operation, AI accuracy, MQTT broker integration, or physical servo behavior has been hardware-validated. Android/OEM camera and foreground-service behavior must be qualified on the actual target devices.

- [x] NAS PostgreSQL recording index with Alembic revision 0002, idempotent upload upsert, per-device recording listing, and JSON sidecar retained as filesystem metadata.
- [x] NAS event-to-recording association API; event-linked segments become protected and are excluded from retention candidates.
- [x] NAS retention preview API with expiry deadlines, disk-file existence checks, and explicit preview-only/no-delete behavior.
- [x] NAS retention operator workflow: preview-only default, explicit deletion enable flag, DELETE_PENDING -> same-volume .trash rename -> grace-period purge, crash recovery, path traversal protection, and action audit records.
- [x] NAS integrity scan and recovery manifest: indexed-file existence, size and SHA-256 verification, path/symlink safety checks, orphan MP4 discovery, persistent integrity outcomes, and append-only scan ledger. Scan never mutates media files.
- [x] INIT-018 per-site NAS quota policy, warning/critical thresholds, operator-only policy CLI with audit trail, quota-aware capacity status, and upload-time hard quota rejection.
- [ ] Authenticated site-admin UI/API for storage policy, capacity history/trend metrics, tiered event retention, and a tested end-to-end restore runbook remain outstanding.


## INIT-018 validation notes

Per-site quotas are opt-in and are not retroactively assigned to sites. The capacity endpoint reports indexed site usage separately from physical NAS volume usage. Upload admission uses the site policy row lock and a conservative indexed-byte sum; filesystem reconciliation and multi-process load testing remain required before treating quotas as a strict accounting boundary.

- [x] INIT-019 durable upload quota reservations, PostgreSQL per-site serialized admission, lease renewal, actual-byte reconciliation, atomic index/reservation commit, failure release, expiry reclamation, and reserved-capacity reporting.
- [ ] PostgreSQL multi-process contention tests, NAS throughput/interrupt testing, and reservation reconciliation soak tests remain outstanding.


## INIT-020 event-aware retention and legal holds

- [x] Site-scoped retention rules by exact event type + severity, with severity-wide wildcard fallback and existing global retention as fallback.
- [x] Event-to-recording association extends the segment deadline but does not create an indefinite legal hold.
- [x] Operator-managed legal holds with required actor/reason, mandatory release reason, and append-only retention audit records.
- [x] Retention preview, trash transition, and grace-period purge all exclude active legal holds; event links remain as evidence associations but no longer block expiry by themselves.
- [ ] Existing legacy event-linked rows remain conservatively protected; review/backfill is required before any policy-based release.
- [ ] Site-admin authenticated policy/hold API, UI, legal/compliance workflow, and PostgreSQL concurrency tests remain outstanding.


## INIT-021 site administration and storage governance

- [x] Site-scoped management identities with HMAC-SHA-256 bearer-token digests, expiry, revocation and role constraint.
- [x] RBAC roles: viewer (read), operator (read + place Legal Hold), site_admin (policy changes, hold release, user lifecycle and audit).
- [x] Site isolation checks on all administrative routes; device credentials remain separate.
- [x] Admin APIs for quota policy, event retention policy, recording metadata, Legal Holds, retention preview, user lifecycle and audit history.
- [x] Site capacity snapshot table, collector CLI and history endpoint; collection requires trusted scheduler configuration.
- [x] No HTTP physical-delete endpoint; existing two-key operator deletion gate remains unchanged.
- [ ] React/Tauri management UI, OIDC/SSO + MFA, token rotation, approval workflow and external immutable audit export remain outstanding.
- [ ] PostgreSQL multi-session RBAC, legal-hold race and policy update concurrency tests remain outstanding.
- [ ] INIT-021 Edge API and Android CI validation for final branch head is pending.


## INIT-022 Web Management Console

- [x] React + TypeScript + Vite console scaffold under `web-admin/`.
- [x] Overview: physical volume, site quota, recording index/status and capacity summary.
- [x] Recordings: paginated site-wide metadata, integrity state, active Legal Hold indicator, hold placement and read-only retention preview.
- [x] Retention: event/severity policy editor and per-site storage quota editor; no arbitrary retention or quota defaults are imposed.
- [x] Legal Holds: active/history list; Site Admin-only release requires a reason and server-side audit.
- [x] Administration: Site Admin-only user creation/revocation and audit log; newly issued token is shown once in the active browser session.
- [x] Browser bearer credentials are memory-only; no localStorage/sessionStorage persistence, cookies omitted, no media download or physical-delete UI.
- [x] Added authenticated `GET /api/v1/admin/sites/{site_id}/me` so UI role gating is derived from the server-authenticated identity rather than a browser-selected role; site scope is enforced.
- [x] Added API tests for identity response and cross-site rejection.
- [x] Added Web Admin CI workflow and deployment/security notes.
- [x] INIT-022 Edge API CI: compileall passed; 38 tests passed, 1 warning (workflow run 46218511522).\n- [x] Web Admin CI: TypeScript type-check and Vite production build passed (workflow run 46218511532).\n- [ ] Android CI for the same head is still assembling the debug APK (workflow run 46218511513).
- [ ] Same-origin HTTPS reverse proxy deployment, OIDC/SSO + MFA, approval workflow, browser session renewal and production usability testing remain follow-up work.

The console is a functional API-backed first release, not a production SSO portal. The UI role is informational only; Edge API RBAC remains authoritative for every request. No NAS or camera hardware deployment was performed in this phase.


## INIT-023 Web Console hardening and NAS deployment preparation

- [x] Added site-scoped read-only event timeline API with bounded pagination, severity/event-type/time filters, recording associations and summary allowlist.
- [x] Added API test coverage for event-to-recording association, site isolation, metadata minimization and invalid time ranges.
- [x] Added capacity history trend chart using the existing trusted snapshot collector API; no synthetic samples or arbitrary defaults.
- [x] Added automated role-capability and trend-projection unit tests.
- [x] Added Playwright browser smoke tests for authenticated overview, capacity chart, event timeline and Viewer role gating; test API is mocked.
- [x] Added 30-minute inactivity logout and immediate memory-session clearing on HTTP 401; bearer token remains non-persistent.
- [x] Added a multi-stage Caddy container image for same-origin HTTPS static hosting and `/api/*` reverse proxy.
- [x] Added NAS deployment, TLS, capacity-scheduler, backup/restore and role acceptance runbook.
- [ ] Live NAS deployment, real browser/API end-to-end tests, PostgreSQL multi-process contention tests, external identity federation/MFA and physical restore drill remain outstanding.


### INIT-023 CI validation snapshot
- Edge API CI on `1d7dc3958f24720e424c4c343bc41d1668d91bed`: compileall passed; **40 tests passed, 1 warning** (run `46238435584`).
- Web Admin CI on the same head: unit tests and TypeScript/Vite production build passed; Playwright browser smoke tests passed (run `46238435589`). Docker image build and Caddy configuration validation were still running at the time of this status update.
- Android CI for the unchanged Android source tree passed on `41a0d554419cf0bb07fc8ef6eae2116c9a5a64f4` (run `46238181085`); a newer branch-head run is in progress.
- CI package installation reported six npm dependency advisories (3 moderate, 1 high, 2 critical). These have not yet been individually triaged; review and remediation are required before production promotion.
- Browser E2E tests use a mocked API contract. No actual NAS, DNS, ACME certificate, live Edge API, Android device, or physical restore test has been performed.


## INIT-024 — Dependency security and NAS deployment acceptance

- [x] Upgraded `vite` to 8.4.0, `@vitejs/plugin-react` to 6.3.0, `vitest` to 5.1.2 and `@playwright/test` to 1.65.1; pinned the selected toolchain versions and declared Node.js 22.12+ as the runtime minimum.
- [x] Restricted Vite development and preview servers to loopback (`127.0.0.1`) instead of binding to every network interface.
- [x] Added an npm High/Critical audit gate and a separate audit-inventory workflow intended to export the generated npm lockfile and advisory report.
- [x] Added Caddy health endpoint and optional `tls internal` support for LAN-only deployments.
- [x] Added hardened Docker Compose deployment with an external private Edge network, only Caddy published, read-only root filesystem, dropped capabilities, persistent Caddy state, healthcheck and log rotation.
- [x] Added NAS preflight and non-destructive role/security acceptance scripts covering HTTPS, response headers, 401/403 boundaries, site identity, no-store, and data-field minimization.
- [ ] Commit and verify `package-lock.json`; then switch CI and Docker to `npm ci`. CI inventory export has not succeeded because GitHub Actions jobs for recent commits failed before runner steps and produced no logs/artifacts.
- [ ] Re-run dependency audit against the generated lockfile and confirm zero High/Critical findings. Public advisories identify patched Vitest lines (Vitest 5.1.2) and Vite security fixes; actual post-upgrade npm audit remains unverified.
- [ ] Live NAS Compose deployment, public ACME or trusted internal CA issuance, role-based acceptance using live credentials, PostgreSQL deployment review and restore drill remain outstanding.
- [ ] Keep PR #1 Draft and do not merge until a lockfile is committed, CI is green on the final head, and a staging NAS acceptance run is recorded.


### INIT-024 validation status at commit 4c06527
- The previous verified baseline is commit `4bf9fb410c9bfd7027cc655ad6bd6c5afd33cb25e`: Web Admin tests/build, Docker image and Caddy validation passed; Edge API CI passed (40 tests on a later source-equivalent run) and Android Debug APK assembly passed.
- INIT-024 upgrades and new deployment scripts are committed, but they are not yet CI-verified. GitHub Actions runs on subsequent heads returned failed jobs with `steps=null`, no runner logs and no downloadable artifacts. This is an Actions execution blocker; it does not establish whether the new dependency tree builds or fails.
- `package-lock.json` is still absent. The README was corrected to use `npm install` temporarily and to prohibit claiming `npm ci` reproducibility until a lockfile is generated, reviewed and committed.
- The npm package versions have been bumped and the CI High/Critical audit gate is configured, but post-upgrade `npm audit` has not successfully run; zero advisories must not be claimed.
- NAS Compose, preflight and role acceptance scripts are committed. Bash syntax was checked locally and the Compose YAML was parsed locally; Docker Compose/Caddy runtime validation after INIT-024 and live NAS deployment remain outstanding.
- PR #1 remains Open/Draft and is not merged.

### INIT-024 final-head CI observation — 9ce97427827a0f79055b7c2fcf0d85c4b1bd7a44
- Web Admin CI, Dependency Audit, Edge API CI and Android CI were all triggered for this PR head.
- All four returned failure before any job steps were reported (steps=null); downloading their job logs returns a missing-log/404 response. No package installation, audit, build, tests, Docker/Compose validation or Android assembly result is available for this head.
- The previously green CI baseline remains 4bf9fb410c9bfd7027cc655ad6bd6c5afd33cb25e. It does not validate the INIT-024 dependency upgrades and NAS deployment changes.
- README now accurately states that the lockfile is missing and npm install is temporary. No package-lock.json exists in the branch tree.
- Preflight/acceptance Bash scripts were syntax-checked locally and the Compose YAML was parsed locally; live Docker daemon, Caddy config, DNS/TLS, Edge API credentials and NAS deployment have not been validated.


### INIT-024 deployment review follow-up
- Corrected the Compose healthcheck after review: probing the hostname-based HTTPS site through plain HTTP at `127.0.0.1:80` was not a reliable match for the configured Caddy virtual host and could interact with automatic HTTP-to-HTTPS behavior.
- Added an explicit `http://127.0.0.1:8080` health-only listener in Caddy and changed the container healthcheck to use it. The listener is bound to container loopback and port 8080 is not published; the public HTTPS `/healthz` endpoint remains for external checks.
- Runtime validation of this Caddy listener and Compose healthcheck is still pending Docker/Caddy execution on the latest branch head.


### INIT-024 latest verification snapshot — code head `1df43179e93ad4cb1799d8430bfb20f29c8ee51f`
- Full NAS Compose YAML parsed locally with PyYAML. Structural assertions confirmed the healthcheck targets `127.0.0.1:8080/healthz`, port 8080 is not published, and the container remains read-only with all capabilities dropped except `NET_BIND_SERVICE`.
- Local environment does not contain Docker, Caddy or ShellCheck. The updated Caddyfile has not been runtime-validated; Docker Compose normalization, image build, container health, TLS issuance and live NAS acceptance remain unverified.
- Latest pre-documentation-update PR-head Actions runs: Android CI `46250968408`, Web Admin CI `46250968378`, Edge API CI `46250968383`, Dependency Audit `46250968357`. All four ended as failure before runner steps; each job reports `steps=null` and `logs_url=null`, and each run has no artifacts. These are runner-initialization failures, not test results.
- `web-admin/package-lock.json` remains absent. No post-upgrade npm audit result or zero-High/Critical finding has been established.


### INIT-024 Docker build policy follow-up — code head `963d2ef6ac321cf888d594d00c0e6b7be3955cab`
- Updated the Web Admin Docker build stage to copy `.npmrc` before `npm install`, so the declared npm engine/audit/fund policies are active during image dependency resolution.
- The image still uses `npm install` because there is no committed `package-lock.json`; this does not provide a reproducible dependency graph.
- Latest PR-head runs for this code commit: Web Admin CI `46251121960`, Dependency Audit `46251121955`, Android CI `46251121977`, Edge API CI `46251121963`. All four failed before runner steps; job summaries contain `steps=null`, `logs_url=null`, and the runs produced no artifacts. No build, test, audit or Android assembly result is available.


### INIT-024 hosted-runner diagnostic — 2026-11-29
- Added a temporary minimal workflow `.github/workflows/runner-diagnostics.yml` using `ubuntu-22.04`. It performs no checkout and invokes no third-party actions; its steps only print runner metadata and probe npm registry DNS/HTTPS.
- Diagnostic run `46273521203` failed before the first diagnostic step. Job `141379507552` has label `ubuntu-22.04`, but `runner_id=0`, empty `runner_name`, zero steps, and a two-second lifetime. The four existing CI jobs on the same commit show the same pre-runner pattern, including Edge API, Android, Web Admin and Dependency Audit. This is consistent with hosted-runner assignment/startup failure, not a failure inside the project build or test commands; the exact GitHub-side reason is not exposed in the available job payload/logs.
- The official GitHub Status page currently reports Actions operational. It records a separate Actions incident on November 29, 2026, 03:22–03:48 UTC; this repository's diagnostic run began at 14:33:54 UTC, so the public incident does not explain this later run by itself.
- Local npm networking is unavailable in the execution environment: DNS resolution fails for `registry.npmjs.org`, `registry.npmmirror.com`, `github.com`, `api.github.com`, and `example.com`; `npm ping` returns `EAI_AGAIN`; npm cache contains zero entries. A real npm-generated lockfile cannot be produced in this environment. Do not generate a fabricated lockfile.
- Remaining investigation requires checking the repository owner's GitHub Actions billing/usage and repository Actions policy, then reading the exact startup annotation in the GitHub Actions UI. GitHub's billing documentation states private-repository hosted-runner use is subject to account-plan included compute and additional billing/usage limits.


### INIT-024 lockfile and dependency audit closure — 2026-11-30
- Hosted Runner diagnosis now succeeds on public repository runners. Ubuntu 22.04 was assigned a nonzero runner ID; npm registry DNS and HTTPS succeeded, and `npm ping` returned PONG.
- The Web Admin Dependency Audit workflow generated a real npm 10.9.9 lockfile on GitHub Actions, ran `npm ci`, and completed successfully on run `46326293200`. It committed `web-admin/package-lock.json` to this development branch (commit `67f93223ae2985a405f23cb10d1fa6b71219886f`). The file uses lockfileVersion 3 and contains 77 package entries.
- The associated machine-readable audit report records **0 info, 0 low, 0 moderate, 0 high and 0 critical** advisories (76 dependencies in npm audit metadata). This is a point-in-time registry audit; it does not guarantee future advisories will remain zero.
- The audit job successfully installed the committed dependency graph with `npm ci`, exported the lockfile and audit JSON artifact (run `46326293200`, artifact `15335763556`), and committed the generated lockfile.
- Web Admin CI and the Docker build now use `npm ci` against the committed lockfile. The dependency audit workflow no longer regenerates or writes the lockfile; it verifies the committed graph and uploads an audit artifact.
- The first revision of the audit gate had a shell-to-Node variable-scope bug; it was corrected before the successful run. The final audit gate requires vulnerability metadata and fails on any High/Critical finding or an npm audit error.
- Latest code/documentation changes after that successful audit have triggered fresh final-head CI. Those results must be checked before claiming the latest branch head is fully green.
- Live NAS deployment, public DNS/ACME issuance, trusted internal CA validation, live role acceptance, database migration/restore drill, and hardware operation remain outstanding.


### INIT-024 final-head CI validation — commit `f587781946abd9786fcadcf2894edcb7484086aa` — 2026-11-30
- **All five latest-head workflows passed:** Web Admin CI `46326472656`, Web Admin Dependency Audit `46326472664`, Edge API CI `46326472796`, Android CI `46326472641`, and Hosted Runner Diagnostics `46326472764`.
- Web Admin CI passed with committed-lockfile `npm ci`, High/Critical audit gate, NAS Bash syntax checks, Docker Compose configuration validation, Vitest tests, TypeScript/Vite build, Playwright E2E, Docker image build and Caddy validation for both public ACME and `tls internal` configuration.
- Dependency Audit passed `npm ci` and `npm audit --audit-level=high`; artifact `15336396010` contains the committed lockfile and report. Reported counts are 0 info, 0 low, 0 moderate, 0 high, 0 critical.
- Edge API CI passed dependency installation, compileall and pytest. Android CI passed Debug APK assembly. Hosted Runner Diagnostics passed on an assigned Ubuntu 22.04 runner; npm registry DNS, HTTPS and npm ping succeeded.
- These results validate CI and build artifacts only. They do not constitute a live NAS deployment, public DNS/ACME issuance, trusted internal CA client verification, live API role acceptance, PostgreSQL restore drill, 24/7 Android soak test, AI detection accuracy evaluation or physical PTZ/servo validation.
- PR #1 remains Open/Draft and unmerged. Do not promote to production until the site-specific deployment acceptance and operational restore/security checks are completed.


### INIT-025 implementation and validation snapshot — 2026-11-30
- Added a first-time NAS staging Edge/PostgreSQL stack (`deploy/nas/docker-compose.edge.yml`) and non-root Edge API image (`backend/edge/Dockerfile`). PostgreSQL is attached only to an internal DB network; Edge API joins DB + Console proxy networks; Console joins only the proxy network. Neither DB nor Edge API publishes host ports.
- Added two-stage host/runtime preflight, actual recording bind-mount and UID 10001 write checks, PostgreSQL named-volume persistence check, and no-host-port/network-isolation verification.
- Added guarded Alembic database-head verification/upgrade. Upgrade requires staging classification, explicit confirmation and `AEGIS_BACKUP_VERIFIED=true`.
- Added PostgreSQL custom-format backup + isolated restore drill. It supports running pg_dump/pg_restore/psql inside the private Postgres container, avoids exposing a DB port, refuses a non-empty target and compares Alembic revisions and user-relation counts. Archive staging is mode 0600 and removed after restore; backup archives themselves are not encrypted by the script and must be stored on an encrypted, ACL-restricted NAS volume.
- Added public-ACME/internal-CA TLS acceptance, role acceptance CA support, staging runbook, Android field-soak protocol, APK SHA-256 manifest and CI artifact upload.
- **Latest HEAD `984830eb5d9f4b1c4e340ac99a432d40f2eabbc7`: all five workflows passed.** Web Admin CI `46329836740`; Dependency Audit `46329836811`; Edge API CI `46329836802`; Android CI `46329836844`; Hosted Runner Diagnostics `46329836813`.
- Edge CI on the latest head applied all Alembic migrations to PostgreSQL 16 through `0008_site_admin_rbac`, verified repository/database heads, built the non-root Edge image, executed an actual PostgreSQL container-local custom-format dump and restore to a separate empty database, checked revision/object-count parity, and passed pytest.
- Web Admin CI passed npm ci, npm audit gate, all NAS script syntax/compile checks, both Compose config models, unit tests, TypeScript/Vite build, Playwright E2E, Console Docker image build and Caddy ACME/internal TLS configuration validation.
- Dependency audit passed against committed lockfile; artifact `15336983617` contains the lockfile/report. Runner diagnostics passed on hosted Ubuntu 22.04. Android CI assembled Debug APK, generated SHA-256 manifest and uploaded artifact `15336824754` (`aegis-android-debug-apk`, about 11.3 MB, 7-day retention).
- **Not yet a live site acceptance:** no real NAS host/DNS/ACME or internal CA, staging credentials/site IDs, PostgreSQL NAS volume, recording-media snapshot restore, live RBAC execution, or physical Android device was available to this CI run. The Android foreground service is not yet wired end-to-end to CameraX segmented recording and NAS sync; 24-hour monitoring/soak is therefore not claimed. Operator must follow `docs/deployment/init-025-staging-acceptance.md` and `android/docs/INIT-025-physical-device-soak.md` before production promotion.
- PR #1 remains Open/Draft and unmerged.


---

## Current branch status addendum — 2026-12-02

This dated addendum supersedes earlier checklist statements in this historical status log where they conflict with the current branch. See [Project Design Baseline V1.0](../baseline/README.md) for the complete target architecture and acceptance gates.

### Current GitHub snapshot
- Reviewed branch: feat/android-nas-device-enrollment.
- Reviewed branch head at baseline creation: 9580b1915323d2e2a7a0ca56c2eab538dcaa75af.
- PR #2 targets feat/init-011-014-edge-api and remains open/unmerged.
- Android CI run 46784423864 passed and produced Debug APK artifact 15557254378.
- Edge API CI run 46784423797 passed.
- These CI runs validate their configured jobs only; they do not establish live NAS or physical Android acceptance.

### Device enrollment and upload implementation state
- The current branch contains the Android enrollment UI/client and Edge enrollment endpoint.
- The current branch accepts the documented safe short Site ID format for staging.
- The current branch contains the durable Android NAS upload queue/Worker and Edge streaming MP4 ingestion/index path.
- A local Caddy Root CA is present only in Android Debug resource overlays; it must not be included in Release artifacts.
- The latest Debug APK was assembled successfully, but installation and device registration with that exact artifact still require physical-device confirmation.
- Until registration and NAS upload acceptance pass, do not report any pre-existing WAITING_CONFIG recordings as uploaded or synchronized.

### Explicitly not production-accepted
- Android 24/7 continuous operation and OEM-specific lifecycle behavior;
- end-to-end historical recording upload and interruption recovery on the target phone/NAS;
- AI model loading, people/animal/face/fall accuracy and privacy governance;
- WebRTC live preview, TURN fallback and two-way audio;
- ESP32 MQTT transport and physical dual-servo qualification;
- complete Central management implementation;
- live NAS deployment, operational monitoring and independent database/media restore drills.

For current release sequencing, use [08 — Roadmap and Acceptance](../baseline/08-roadmap-and-acceptance.md).


---

## Phase A acceptance — 2026-12-02

Physical-device and live-stack validation performed against a local staging site
(`test-site-01`) on a Xiaomi M2012K10C (Android 13). These are field-verification results for
Phase A only; they do not constitute production acceptance.

### A1 — TLS trust chain (field verified)

- The certificate chain terminates at the CA bundled in the debug resources
  (`CN=Caddy Local Authority - 2026 ECC Root`, `492E82B7…`). The server presents leaf plus
  intermediate only, which is the expected TLS behaviour.
- Device enrollment succeeded on hardware, so the historical
  `CertPathValidatorException: Trust anchor for certification path not found` is resolved. It
  was caused by an APK older than the CA-fix commit, not by an incorrect CA bundle.
- Edge created the device record with the granted `site_id`; the device token is stored under
  Android Keystore protection.
- No enrollment code, device token, or `Bearer` value appeared in `logcat`.
- The release network security config trusts system CAs only and does not reference the debug CA.

### A2 — Single-segment upload closure (field verified)

- CameraX recorded 45-second H.264/MP4 segments; segment file, JSON sidecar and PostgreSQL index
  row agreed on `segment_id`, byte size and SHA-256.
- The Room queue reached `UPLOADED` on the first attempt for every segment (`attemptCount=0`).

### A3 — Resilience (verified)

- **Server unreachable:** uploads were classified as retryable (`nas_upload_retry_scheduled`,
  `SocketTimeoutException`), local files were retained, and queued segments uploaded
  automatically once the endpoint returned.
- **Process restart:** force-stopping the app with a pending queue and relaunching it resumed and
  completed the uploads.
- **Idempotency:** an identical re-upload returned success without creating a second index row or
  file; a mismatched digest was rejected with `409`.

### Defects fixed in this change

- **Orphaned segments were permanently uncollectable.** A job that failed because its local media
  file was missing stayed `FAILED`, and `FAILED` protects its segment from retention, so the
  orphaned row and job outlived their evidence forever. Such jobs are now `MISSING_LOCAL_FILE`
  and their segment is `ERROR`. A present but truncated file stays `FAILED` so its evidence is
  retained.
- **A permanent server rejection looked like a transient network error.** When Edge rejects an
  upload before consuming the body and closes the connection, the client observes a write
  `IOException` rather than a status, and retried up to 12 times. The worker now reconciles
  through the new `GET /api/v1/sites/{site_id}/devices/{device_id}/recordings/{segment_id}` and
  retries only when Edge has no index row for the segment.

### Still open for Phase A

- Live NAS deployment, public DNS/ACME or internal CA issuance, and the restore drill on real
  hardware.
- Real Wi-Fi/data loss on the device itself. The outage above was simulated by stopping the
  reverse proxy so that `adb` connectivity survived.


---

## Device telemetry and event pipeline — 2026-12-02

The device side previously had URL helpers but never called them, so Edge and the console could
only ever show an empty event timeline. This change closes that gap.

### Implemented

- **Heartbeat reporting** (`HeartbeatWorker`, 15-minute periodic plus one-shot on service
  start). Reports battery, temperature, network transport, and the live camera/recording/AI/PTZ
  state. A component reports `ok` only while it is actually running in this process, so an
  unhealthy device reports honestly instead of showing a stale `ok`.
- **Event synchronisation** (`EventSyncWorker`). Pushes locally detected events with
  `Idempotency-Key = event_id`; transient failures stay pending, permanent rejections are
  marked failed so they stop consuming the queue.
- **Local event model** extended with `ended_at`, `confidence`, `model_id` and `model_version`
  so the Edge contract is a direct mapping. Room schema version 4 with a non-destructive
  `3 -> 4` migration.
- **Motion event source** (`MotionAnalyzer`). Downsampled luminance frame differencing over the
  CameraX analysis stream, normalised to a 0..1 score, with a one-event-per-minute cooldown and
  a recording-protection window. Analysis runs on its own executor so it can never delay
  segment hashing, and every analysis failure is swallowed so recording is unaffected.

### Verified on hardware

- `heartbeat_accepted network=wifi camera=ok recording=ok`; Edge recorded
  `device_heartbeats` rows with real battery (92%) and `devices.last_seen_at` advanced.
- An event round-tripped device -> Edge: `events` row carried `confidence=0.42`,
  `model_id=camera-frame-difference`, `model_version=v1` and its metadata.
- The outbox payload contained only allowlisted summary fields; the non-allowlisted
  `source` key was stripped, confirming the privacy filter runs on real traffic.

### Not yet verified

- A **real motion trigger** has not been observed: the test device pointed at a static scene
  stayed below the threshold. The analyser is unit-tested (6 tests) and the analysis stream
  binds without error, but the live trigger belongs to the Phase B soak.
- AI status is reported as `disabled`; no model is loaded yet.


---

## PTZ control channel and console acceptance — 2026-12-02

### Implemented

- **Edge rendezvous API** (`routers/ptz.py`, migration `0009_ptz_control_channel`). The
  controller and the actuator are separate processes, so Edge stores the newest command and
  the executor polls for it:
  - `POST .../ptz/commands` issues a command. A retried `command_id` is idempotent (200,
    `duplicate=true`); a new command supersedes any pending one so the mount never follows an
    abandoned target.
  - `GET .../ptz/commands/next` delivers a command exactly once, or 204.
  - `POST .../ptz/state` and `GET .../ptz/state` carry the applied angles and outcome.
  - Expiry is enforced before delivery, so a device that reconnects late cannot replay a stale
    target (deadman at the rendezvous).
- **Executor simulator** (`deploy/nas/ptz-simulator.py`) stands in for the ESP32: it polls the
  same endpoints over verified TLS and applies the firmware safety rules (travel clamps,
  slew limit, expiry rejection, HOME/STOP).
- **Console live acceptance** (`web-admin/e2e/console-live.mjs`) drives a real browser against
  the live Edge API through the Vite proxy.

### Verified

- 7 new backend tests (48 total): delivery, idempotency, supersession, mode-conditional angles,
  mechanical limits, expiry, device scope.
- Migration `0009_ptz_control_channel` applied; `check_migrations.py` reports the repository
  head.
- End-to-end over HTTPS with the bundled CA: `MANUAL 120/70` was applied and reported
  `applied pan=120.0 tilt=70.0`; `HOME` was applied and reported `applied pan=90.0 tilt=90.0`.
- Web console acceptance passed against live data: recording count, NAS usage, and an event
  timeline containing `motion_detected` with its severity.

### Not verified

- A **physical ESP32** has not been used: no hardware is available here. The firmware now
  implements the network transport and compiles (see below), but the servo loop, HTTPS
  transport, slew behaviour, deadman and Home return are unqualified on a real device.
- MQTT transport for PTZ is still unimplemented; the channel above is HTTPS.

### Firmware network transport — 2026-12-02

- Added `src/ptz_client.h`: HTTPS polling of the Edge command channel with keep-alive, plus
  state reporting. It **fails closed** when the CA or device identity is absent instead of
  falling back to an unverified connection.
- Serial bench and network transports now share one `applyCommand` path, so range checks, TTL
  bounds and mode semantics cannot drift between them.
- Configuration is build-flag only; `config.h` keeps empty defaults so no credential is
  committed, and `firmware-ci.yml` asserts those guards and the TLS fail-closed behaviour.
- Build verified locally with PlatformIO against board `esp32dev`: `firmware.bin` 1,116,288
  bytes, RAM 15.9 %, flash 84.2 %.


---

## Console PTZ panel — 2026-12-02

The console authenticated as a site user, while the PTZ endpoints authenticated as a device,
so an operator could not see or move the mount from the console.

### Implemented

- **Site-administration PTZ routes** (`routers/admin_ptz.py`):
  - `GET /api/v1/admin/sites/{site_id}/ptz` (viewer) lists each device's executor mode,
    angles, status and report time.
  - `POST /api/v1/admin/sites/{site_id}/ptz/commands` (operator) issues MANUAL/HOME/STOP.
  - Both share the device-side `create_command`, so expiry and supersession behave identically,
    and every console-issued command is written to `site_admin_audit_events`.
- **Console panel** (`云台控制`): executor state table plus manual pan/tilt, Home and Stop
  controls, gated on the operator or site-admin role.

### Verified

- 5 new backend tests (53 total): viewer read-only, operator command reaching the device
  channel, executor state visible to the console, console-side validation, cross-site rejection.
- Real-browser acceptance against the live stack: issuing `MANUAL 120/70` from the console was
  consumed by the executor and the table updated to `MANUAL 120.0 70.0 applied`; the audit log
  recorded `ptz_command_issued` with the actor role, mode and targets.


---

## Android PTZ controller — 2026-12-02

The Android app could compute a tracking target but had no way to send it, so only the console
could move the mount.

### Implemented

- **`PtzCommandClient`** (`core:network`) issues MANUAL/HOME/STOP through the device-scoped
  Edge channel using the device bearer token.
- **Target validation** is a pure function: non-finite angles, out-of-range pan (8–172) or
  tilt (35–145), and an out-of-range TTL are rejected before any request is made. These bounds
  fail fast with an actionable message; they are not the safety mechanism — the executor still
  clamps travel, applies slew limits and enforces its deadman.
- **App UI**: Pan and Tilt inputs plus Apply / Home / Stop buttons in the registered section.

### Verified

- 6 new unit tests (17 Android total) cover the endpoint contract, accepted and rejected angle
  ranges, non-finite input and the TTL window.
- On hardware, the app issued `MANUAL` from its own screen and Edge logged
  `POST /api/v1/sites/test-site-01/devices/{device_id}/ptz/commands 201 Created` with the
  command stored as `pending`, `valid_for_ms=800`.

### Not verified

- The physical ESP32 executor is still unqualified; the same command path is exercised by
  `deploy/nas/ptz-simulator.py`.


---

## Firmware safety logic on the host — 2026-12-02

The safety rules were previously only proven by a Python reimplementation in the simulator,
which could drift from the firmware.

### Implemented

- Extracted the state machine into `include/ptz_control.h` with **no Arduino dependency**, so
  the exact code that runs on the device compiles and executes on the host.
  `main.cpp` now delegates to it; both the serial bench and the HTTPS transport share one
  `applyCommand`.
- Added `[env:native]` and a Unity suite under `test/test_ptz_control/`.

### Verified

- `pio test -e native -d firmware/esp32-ptz` → **10 test cases, 10 succeeded**: command
  acceptance, TTL bounds (0 and >1000 ms), out-of-range and non-finite targets, STOP holding
  position, tracker expiry then grace period then Home return, the manual deadman, slew-rate
  capping (0.4° per 20 ms at 20 °/s), no overshoot, and Home completion.
- `pio run -e esp32dev` still succeeds: `firmware.bin` 1,103,799 bytes, RAM 15.9 %,
  flash 84.2 %.
- CI now runs both the target build and the host tests.

### Not verified

- Mechanics and electrical behaviour remain unqualified: no hardware is available. Host tests
  prove the state machine, not the servo, the supply or the mechanical travel.


---

## PTZ executor binding — 2026-12-02

Round 4 left a real defect: both ends built the URL from **their own** device id, so the phone
could only ever address itself. The ESP32 would have received nothing unless it shared the
phone's credential, which breaks per-device revocation.

### Implemented

- `ptz_executors` table (migration `0010_ptz_executor_binding`) binds a controller device to the
  executor that carries out its targets; `ptz_commands.controller_device_id` records who issued
  a command.
- A controller posts to its own path; Edge resolves the binding and delivers to the executor.
  With no binding the request fails with `409 ptz_executor_not_configured` instead of silently
  addressing the controller — a silent success is the worse failure here.
- The console resolves the same binding, so selecting the phone still moves its mount.
- The console device table shows `→ 执行器 …` for bound controllers, and the panel refreshes
  again ~1.5 s after issuing so the applied state appears.
- Android maps Edge error codes to actionable Chinese messages (`friendlyDetail`, unit-tested).

### Verified

- 59 backend tests (5 new): unbound controller rejected, controller command delivered to the
  bound executor and not to the controller, console command to a controller reaching its
  executor, admin-only binding with audit, and rejection of devices outside the site.
- 18 Android unit tests (1 new) for the error mapping.
- On hardware: the phone issued `MANUAL` and the command row carried
  `device_id = <executor>`, `controller_device_id = <phone>`, status `consumed`; the executor
  reported `MANUAL pan=120.0 tilt=70.0 applied`.
- Real-browser acceptance passes all 7 assertions, including the executor round trip through
  the binding.

### Not verified

- No physical ESP32; the executor role was played by `deploy/nas/ptz-simulator.py`.


---

## Android automatic tracking — 2026-12-02

The app could send PTZ targets but nothing produced them, so `TRACK` was never used and the
mount only moved when an operator dragged a slider.

### Implemented

- `MotionAnalyzer.analyzeRegion` now returns a `MotionReading`: the existing score plus the
  motion-weighted centroid, normalised to 0..1 with (0.5, 0.5) at the frame centre. `analyze`
  delegates to it, so existing callers and tests are unchanged.
- `TrackingController` is pure arithmetic: a deadband so a jittery centroid does not make the
  mount hunt, a per-update step cap so a bad centroid cannot command a jump, and hard clamping
  to the calibrated travel range. Direction is configurable (`invertPan`/`invertTilt`) because
  servo orientation differs per build.
- `CameraMonitorService` steers toward the motion centroid, at most every 350 ms with a 700 ms
  TTL. The current angle is dead-reckoned from the last command issued, because the phone
  cannot read the executor's state; short repeated commands let it converge.
- The tracking toggle is **off by default**; an automatically moving mount is a physical action.
- A **debug-only** hook (`ACTION_DEBUG_INJECT_MOTION`) injects a synthetic motion reading so the
  wiring can be exercised on a bench with a static scene. It is guarded by `BuildConfig.DEBUG`
  and the service is exported only by `src/debug/AndroidManifest.xml`; the release merged
  manifest keeps `android:exported="false"`.

### Verified

- 9 new unit tests (27 recording-module tests total) cover centring, deadband, direction,
  per-update cap, travel clamping, the no-op at a limit, and sign inversion.
- On hardware, three injected readings with the centroid at the right edge produced
  `TRACK pan=98`, `106`, `114` — each step exactly the 8° cap — and the executor reported
  `TRACK pan_deg=114 applied`. The first injection also recorded a `motion_detected` event.
- The release merged manifest was inspected: the service stays unexported.

### Limits

- This follows "something moved here", not an identified object. Replacing the centroid with a
  detector means feeding the same `TrackingController`, not rewriting it.
- A static scene produces no motion, so the live camera path itself was not observed to trigger
  tracking; the runtime evidence above came from the debug hook.


---

## PTZ over MQTT — 2026-12-02

The PTZ channel was HTTPS-poll-only, so a consumer could only observe state by polling, and the
topics defined in the baseline existed as helpers with nothing publishing to them.

### Implemented

- `mqtt_topics.py`: the single place that builds `aegis/v1/{site}/{device}/ptz/cmd|state`, so the
  publisher, ACLs and subscribers cannot drift.
- `ptz_transport.py`: publish-only mirror with three properties — disabled unless
  `AEGIS_MQTT_HOST` is set, lazy connect so startup never blocks on a broker, and a
  `publish_safely` wrapper so a broker outage can never fail a request whose command is already
  committed.
- Hooks after commit in `create_command` and `report_state`; duplicate commands are not mirrored
  twice, and the command topic addresses the **executor**, not the controller that issued it.
- Payload builders emit schema-shaped JSON: absent fields stay absent rather than becoming null.

**HTTPS remains authoritative.** MQTT is an additive push mirror; the executor still fetches
commands by polling, so losing the broker loses nothing but the mirror.

### Verified

- 6 new backend tests (65 total): topic layout and custom prefix, command and state mirrored with
  correct addressing, HOME carrying no angles, no double mirror on a duplicate, a raising
  transport not failing the request, and the no-op when unconfigured.
- Against a **real broker** (`amqtt` on 127.0.0.1:18830), `deploy/nas/mqtt-ptz-acceptance.py`
  issued `MANUAL 120/70` and received it on
  `aegis/v1/test-site-01/86c68f4d…/ptz/cmd` with a payload carrying exactly the schema fields.
- A state report arrived on the matching `/ptz/state` topic with `status="applied"`.

### Not implemented

- The ESP32 firmware has no MQTT client; it keeps polling HTTPS. The topics are ready, so moving
  the executor to subscriptions needs no Edge change.
- Broker deployment (TLS, ACLs) is unchanged from the baseline and out of scope here.


---

## On-device object detection — 2026-12-02

`ai_status` was always `disabled` and events could only say "something moved". A person standing
still produces almost no pixel change yet still matters, so frame differencing alone was the
weakest part of the event pipeline.

### Implemented

- **Model**: EfficientDet-Lite0 (TFLite Task Library, COCO classes, 4.5 MB) shipped as an app
  asset with its provenance and licence recorded in `android/app/src/main/assets/README.md`.
  Bundled rather than downloaded so detection works offline and cannot change under a running
  installation.
- **`AegisObjectDetector`**: loads the asset, runs inference, maps boxes to normalised
  coordinates. Returns null (and logs `ai_model_missing`) when the asset is absent, so a missing
  model degrades the product instead of breaking it.
- **`DetectionPolicy`**: pure selection rules — label allow-list (`person`), confidence floor,
  and a minimum box area so a two-pixel false positive cannot steer the mount. Eventing and
  tracking both go through this one definition.
- **Pipeline**: detection runs inside the existing analysis stream, throttled to 500 ms and
  sharing the analysis executor, so a slow pass drops frames instead of delaying recording.
- **Events**: a detection produces `<label>_detected` with `object_class`, `bounding_box`,
  confidence and `model_id=efficientdet-lite0`, on a 60 s cooldown (detection samples
  continuously, so without it one person would become ~2 events per second).
- **Tracking**: when following is enabled, an identified object's box centre feeds the same
  `TrackingController`; an identified target is better than raw motion.
- **Health**: `ai_status` now reports `ok` when the model loaded, and `ptz_status` reports `ok`
  once a command has actually been accepted by Edge.

### Verified

- 7 new unit tests (34 in the recording module) for the selection policy: highest-confidence
  person, ignored labels, confidence floor and its boundary, tiny-box rejection, preference for
  a person over a more confident non-target, centre/area maths, and empty input.
- **On the device**, the debug hook ran the real model on a portrait with a known person:
  `debug_detection count=2 elapsed_ms=55 person:0.969,tie:0.500` — 55 ms per inference, and the
  necktie in the image was detected too, which is a useful sign the boxes are real.
- The resulting event reached Edge:
  `person_detected | medium | confidence 0.96875 | model_id efficientdet-lite0`, with metadata
  carrying `object_class: person` and the bounding box.
- A heartbeat from the same device reported `ai_status = ok` (previously `disabled`).

### Limits

- The detection evidence came from a pushed test image, not from a person walking in front of
  the live camera; the bench scene is static.
- EfficientDet-Lite0 is a general COCO detector, not a purpose-trained surveillance model. It
  will miss small or distant people, and nothing here measures its false-positive rate.
- No NMS or tracking-by-identity: the policy picks the best box per sampled frame, so identity
  can switch between frames.

---

### Critical operational blockers — reviewed 2026-12-02

#### Outbox Publisher runtime is not deployed
- `outbox_worker.py` contains a worker entry point, but the Edge Dockerfile CMD starts only Uvicorn.
- `deploy/nas/docker-compose.edge.yml` currently defines only `postgres` and `edge-api`; it does not define an `outbox-worker` service or inject MQTT connection settings.
- Under the committed Compose deployment, event rows can be committed with `outbox_events.status=pending`, but the Publisher does not run. Without a worker claim, `attempts` remains unchanged and `published_at` remains null.
- There is no dedicated outbox pending-age/dead-row alert in the current deployment definition.
- **Update 2026-12-12:** the missing `outbox-worker` service is now defined in
  `deploy/nas/docker-compose.edge.yml` behind the `mqtt` profile, so the publisher starts
  once `AEGIS_MQTT_HOST` is set. The worker also no longer demands a CA
  (`AEGIS_MQTT_CA_FILE` is optional and the port follows that choice) and retries a failed
  broker connection with capped backoff instead of exiting. A dedicated pending-age and
  dead-row alert is still absent.
- Status: Outbox persistence implemented; Publisher runtime deployment and operational monitoring NOT IMPLEMENTED / NOT VERIFIED. Phase F0 must precede Central event-consumer integration acceptance.

#### Device revoke and token rotation APIs are absent

**Update 2026-12-12 - implemented.** The routes now exist in
`backend/edge/aegis_edge/routers/admin_devices.py`:

- `GET /api/v1/admin/sites/{site_id}/devices` lists site devices with revocation state and
  credential expiry.
- `POST .../devices/{device_id}/revoke` sets `revoked` and writes `DEVICE_REVOKED` to the
  admin audit trail. Revocation withdraws the credential and keeps the device row, its
  recordings and its events: destroying evidence to withdraw a credential would be the
  wrong trade.
- `POST .../devices/{device_id}/rotate-token` issues a fresh credential and returns it once.
  A revoked device is refused with `409 device_revoked`, so rotation cannot be used to
  silently un-revoke one.

Verified end to end: a heartbeat succeeds with the old credential, revocation returns 200,
and the same heartbeat is then refused with `401 invalid_device_credentials`. This also
exposed a latent defect - `authenticate_device` compared a stored expiry directly against an
aware `now`, which raises `TypeError` on any backend that returns naive timestamps - now
normalised through a shared `_as_utc` helper.

Still open: the Android client generates a new `device_code` per enrollment instead of a
stable installation identity, so a reinstall creates a second device row rather than
recovering the first; token rotation is not surfaced in the console UI either.
- `routers/devices.py` currently exposes only enrollment and heartbeat routes.
- The Device model has `revoked` and `token_expires_at` fields, and authentication rejects a revoked/expired credential, but no device revoke route or token rotation route is exposed.
- Site User revoke is not a substitute for Device revoke.
- Android currently calls `UUID.randomUUID()` inside each `NasDeviceEnrollmentClient.enroll()` invocation. This is not a stable installation ID. Repeated enrollment can create multiple device identities; the global unique constraint mainly prevents reusing the exact same device_code, but it does not automatically revoke an older device row or token.
- Status: Device credential enforcement fields exist; device inventory/revocation, stable installation identity, token rotation and re-enrollment recovery NOT IMPLEMENTED. Close Phase B Gate 0 before reinstall/replacement or repeatable long-duration field tests. A same-install smoke test may proceed without reinstalling or resetting app data.

#### Review-head bookkeeping
- The reviewed branch snapshot above is fixed to the remote HEAD observed before these corrections.
- Documentation correction commits advance the branch HEAD. Do not copy the fixed review SHA into a “current HEAD” field; query the branch/PR head for live state.
- Latest CI evidence remains run 46784423864 (Android) and 46784423797 (Edge API) for code commit f70a8f37b2ed3f51801f897996e63a675ef1b881. Those runs do not validate the new documentation or close the operational blockers.

---

## Device identity stability (B1) - 2026-12-12

Reinstalling the app used to create a second device row, stranding the previous row's recordings,
events and PTZ bindings. The cause was `UUID.randomUUID()` per enrollment.

### Implemented

- `DeviceIdentity` derives the enrollment `device_code` by hashing values that survive an
  uninstall (`ANDROID_ID`, manufacturer, model, package name) into a canonical UUID. A reinstall
  reproduces the same value, so Edge recognises the device.
- A blank `ANDROID_ID` is rejected rather than substituted: a constant fallback would collapse
  every affected device into one shared identity, which is worse than failing at enrollment.
- Edge enrollment now treats a known `device_code` as a reinstall, not a conflict: it reissues a
  fresh token on the existing row and answers `200` instead of `201`. New devices still get `201`.
- Two guards: a revoked device cannot re-enroll (`409 device_revoked`), so re-enrolling cannot
  undo an administrative revocation; and a device already enrolled in a different site is refused
  (`409 device_code_enrolled_elsewhere`).
- Added `scripts/create_enrollment.py`, which was previously only describable by hand.

Also fixed: enrollment compared `grant.expires_at` against an aware `now`, the same naive-datetime
defect previously fixed in `authenticate_device`. SQLite raises `TypeError` there; PostgreSQL hid
it. Both now go through `_as_utc`.

### Verified

- 6 backend tests (85 total): first enrollment, reinstall reusing the row, token rotation on
  reinstall, revoked device refused, cross-site refused, single-use grant.
- 7 Android unit tests for the derivation: stable across calls, distinct per device/model/app,
  canonical UUID shape, raw identifiers absent from the output, blank ID rejected.

### On hardware

1. Enrolled on a Xiaomi M2012K10C. Edge stored `Device ID 37033660-1571-444c-a8da-47d9afa8358e`
   with derived `device_code e35d3a54-924e-260b-0bc0-e0c531a20142`.
2. Ran `pm clear` to simulate a reinstall, then enrolled again with a new code.
3. The app showed the **same** Device ID, and the database still held exactly one device row.

### Not done

- The identity is not perfect: a factory reset changes `ANDROID_ID`, producing a new device.
  Recovery from that still needs the admin revoke and re-enroll flow.
- The token rotation route is not surfaced in the console UI yet.
