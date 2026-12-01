# Aegis Edge API

Site-local API for device enrollment, heartbeats, event ingestion, the transactional outbox, and device-to-NAS recording ingestion.

## Runtime

- Python 3.11+
- PostgreSQL 15+
- Install: `python -m pip install -e '.[dev]'`
- Configure `AEGIS_DATABASE_URL` and `AEGIS_TOKEN_PEPPER` (at least 32 random characters).
- Configure `AEGIS_RECORDINGS_MOUNT_PATH` (default `/var/lib/aegis`) as a dedicated mounted NAS volume, `AEGIS_RECORDINGS_DIR` (default `/var/lib/aegis/recordings`), `AEGIS_MAX_RECORDING_BYTES` (default 512 MiB), and `AEGIS_MIN_RECORDINGS_FREE_BYTES` (default 5 GiB). `AEGIS_REQUIRE_RECORDINGS_MOUNT` defaults to `true`; uploads fail closed with HTTP 503 if the configured mount is absent, preventing accidental writes to the container/root filesystem.
- Run migrations before starting the API.
- Start: `uvicorn aegis_edge.main:app --host 0.0.0.0 --port 8080`

Never commit the pepper, database password, enrollment codes, or issued device tokens. The raw device token is returned once at enrollment; only its HMAC-SHA-256 digest is stored.

## Provisioning an enrollment grant

Create a one-time code with the operator CLI: `python -m aegis_edge.create_enrollment --site-id <SITE_UUID> --ttl-hours 24`. The CLI prints the high-entropy code once and stores only its HMAC-SHA-256 digest. Deliver the code to the target device through a secure channel. A grant is consumed atomically during enrollment. The CLI is an interim trusted-operator workflow; production provisioning still needs an authenticated administrator API and audit logging.

## API

- `POST /api/v1/devices/enroll`: one-time enrollment code exchanged for a site-scoped device token.
- `POST /api/v1/devices/{device_id}/heartbeat`: bearer-authenticated heartbeat; device ID must match the authenticated token.
- `POST /api/v1/events`: bearer-authenticated event ingestion requiring `Idempotency-Key`.
- `GET /api/v1/storage`: bearer-authenticated NAS volume capacity and upload-readiness status.
- `PUT /api/v1/sites/{site_id}/devices/{device_id}/recordings/{segment_id}`: bearer-authenticated streaming MP4 ingestion. It returns HTTP 507 when free space is below the configured reserve; an already-stored matching segment remains idempotently acknowledged even when the volume later becomes full. Requires `X-Device-ID`, `Idempotency-Key`, `X-Content-SHA256`, `X-Recording-Started-At`, `X-Recording-Ended-At`, and `X-Recording-Codec`. The receiver verifies device/site scope, H.264 MIME, size limit, and SHA-256 before placing the MP4 in the site/device/date directory. Repeated uploads with the same segment ID and digest are idempotent.

The recording endpoint is intended to be exposed only over HTTPS. The Android client uses the device token obtained during enrollment; store that credential using Android Keystore-backed encryption. The server stores the raw recording and a metadata sidecar on the site-local volume; neither is forwarded to Central.

## Important limitations

This phase provides a first API implementation, not a complete production security boundary. Add rate limiting, enrollment administration and audit, token rotation/revocation endpoints, TLS termination, request-size limits at the reverse proxy, database migrations, structured audit events, and integration tests before exposing the service beyond a trusted site network. Enrollment codes must be generated and delivered securely. Database schema must be applied using Alembic; the API does not auto-create tables.


## NAS recording index and event protection

- Alembic revision `0002_recording_index` adds `recording_segments` and `event_recording_segments`; apply it after `0001_edge_core` before running this version.
- Successful uploads and idempotent retries upsert a database index containing site/device scope, time range, relative path, byte size, SHA-256, codec, status, protection flag, and retention deadline. The JSON sidecar remains a recovery/debug artifact; PostgreSQL is the query index.
- `GET /api/v1/sites/{site_id}/devices/{device_id}/recordings?limit=100&offset=0` lists only the authenticated device's indexed recordings.
- `POST /api/v1/events/{event_id}/recordings` accepts `{"segment_ids":["<UUID>"]}`; it verifies event and segment ownership and creates idempotent evidence links. INIT-020 applies a site event-retention deadline; the link itself is not an indefinite legal hold.
- `GET /api/v1/events/{event_id}/recordings` returns the linked segments for an event.
- `GET /api/v1/storage/retention/preview` lists expired candidates not protected by a manual protection flag or active legal hold. Event-linked recordings become eligible after their policy deadline unless a legal hold is active. It is preview-only: no endpoint deletes recording files.
- `AEGIS_RECORDING_RETENTION_DAYS` defaults to 30 days. This creates a retention deadline; it does not itself authorize deletion. Automatic deletion remains disabled pending a separately reviewed retention policy, audit trail, and recovery strategy.

For multi-device site administration, add a site-admin role and scoped authorization before allowing cross-device listing or retention operations. Device tokens can currently query only their own device's recordings.


## NAS retention operator workflow

Revision `0003_safe_recording_retention` adds the two-phase retention lifecycle and append-only action records in `recording_retention_audit`.

- Default retention deadline is 30 days. Event-linked or explicitly protected recordings are excluded; event association is conservative and protects the entire linked segment until an operator explicitly releases it.
- Preview only: `python -m aegis_edge.retention`. This is the default and performs no filesystem mutation.
- Execute: set `AEGIS_RECORDING_DELETION_ENABLED=true` in the trusted Edge operator environment, then run `python -m aegis_edge.retention --execute`.
- Eligible files are first marked `DELETE_PENDING` in PostgreSQL, then atomically renamed into the same-volume `.trash/` directory and marked `TRASHED`. The database retains the index and event foreign keys.
- Files remain recoverable in `.trash/` for `AEGIS_RECORDING_TRASH_GRACE_DAYS` (default 7 days), after which a subsequent execution purges them and records `DELETED`.
- Interrupted `DELETE_PENDING` operations are reconciled on the next execution. Missing files are marked `MISSING`; unsafe paths outside the configured recording root are rejected.
- Run only one retention operator process at a time. The command is intentionally not exposed as a device-authenticated HTTP endpoint. Keep the NAS filesystem snapshot/backup policy independent of this application-level grace period.

Deletion is disabled by default. Do not enable it until the retention policy, event protection semantics, backups, and restore procedure have been reviewed for the deployment.


## NAS recording integrity and recovery

Revision `0004_recording_integrity` adds a per-segment integrity state and a durable scan ledger.

- Preview scan (read-only): `python -m aegis_edge.integrity`.
- Persist verification outcomes without modifying media files: `python -m aegis_edge.integrity --apply`.
- Export a JSON recovery manifest: `python -m aegis_edge.integrity --manifest /secure/operator-path/aegis-integrity.json`.
- Combine options to persist and export: `python -m aegis_edge.integrity --apply --manifest /secure/operator-path/aegis-integrity.json`.
- The scanner verifies indexed READY, PROTECTED, and TRASHED segments using stored byte size and SHA-256; it reports MISSING, SIZE_MISMATCH, HASH_MISMATCH, PATH_UNSAFE, and READ_ERROR.
- It also reports unindexed MP4 files, including orphan files in `.trash/`. These are never automatically adopted or deleted.
- `--apply` updates `recording_segments.integrity_status` and `last_integrity_check_at`, and appends records to `recording_integrity_checks`. It does not repair, move, overwrite, or delete recording files.
- Recovery procedure: inspect the manifest, restore the original bytes from a trusted NAS snapshot/backup to the exact indexed relative path, then rerun the scanner. A segment is healthy only when both byte size and SHA-256 match the original index.
- Orphan files require provenance review before a separate, explicit re-indexing workflow. Never overwrite a known indexed file with an orphan candidate.
- Run against a mounted, stable NAS volume and avoid concurrent retention moves. Use filesystem snapshots/backups independently of the application.

The integrity scanner is deliberately conservative: it produces evidence and a recovery plan, not an automatic data-repair decision.


## Per-site NAS capacity policy (INIT-018)

Apply Alembic revision `0005_site_storage_policy` before configuring quotas. A site has no hard quota until an operator explicitly provisions one; this avoids silently imposing an arbitrary limit on existing deployments.

- Configure a quota (example: 2 TiB, warning at 80%, critical at 90%):
  `python -m aegis_edge.storage_policy --site-id <SITE_UUID> --quota-gib 2048 --warning-percent 80 --critical-percent 90 --actor <OPERATOR_ID>`
- Disable enforcement without deleting its policy: add `--disable`. Re-enable by running the command without that flag.
- Every create/update is recorded in `site_storage_policy_audit`; device bearer tokens cannot change site-wide policy.
- `GET /api/v1/storage` now reports site-indexed usage, quota remaining, percentage, warning/critical/exhausted state, and volume-level free-space readiness separately.
- Uploads fail with HTTP 507 before accepting bytes when the configured site quota would be exceeded. Existing idempotent uploads remain acknowledged.
- Quota accounting includes READY, PROTECTED, DELETE_PENDING, TRASHED, and MISSING index entries. Counting missing files conservatively avoids silently freeing quota while storage integrity is unresolved. DELETED entries are excluded.
- Quota checks serialize on the site policy row where the database supports row locks. Deployments should still monitor upload concurrency and reconcile indexed usage against actual filesystem usage; quota enforcement is based on indexed metadata, not a filesystem scan.

Thresholds are alerts only; this change does not automatically delete or shorten retention. Keep event-tiered retention, explicit legal holds, manual protection, and the NAS free-space reserve as independent safeguards.


## Upload quota reservations (INIT-019)

Apply Alembic revision `0006_storage_quota_reservations` after INIT-018. Uploads create a durable, segment-idempotent reservation before reading the body. PostgreSQL serializes admission decisions on the site's policy row and counts indexed bytes plus unexpired ACTIVE reservations. Reservations use a two-hour lease renewed every 60 seconds while streaming. Actual bytes are reconciled before file promotion; recording-index upsert and reservation COMMITTED state share one database transaction. Failed requests release ACTIVE reservations; process crashes are recovered by lease expiry. `GET /api/v1/storage` reports active reserved bytes and effective quota usage. Missing Content-Length conservatively reserves the configured maximum; clients should send Content-Length. SQLite does not provide PostgreSQL row-lock semantics, so production concurrency tests must run against PostgreSQL.


## Event-aware retention and legal holds (INIT-020)

Apply Alembic revision `0007_event_retention_legal_holds` after INIT-019.

- Configure a site rule with `python -m aegis_edge.retention_policy --site-id <SITE_UUID> --event-type <EVENT_TYPE_OR_*> --severity <info|low|medium|high|critical> --retention-days <DAYS> --actor <OPERATOR_ID>`. Exact event type + severity wins; `*` + severity is the fallback; otherwise the existing `AEGIS_RECORDING_RETENTION_DAYS` setting applies. Range: 1–3650 days. Every change is audited.
- Linking an event to a recording extends `retention_until` to at least event start + the resolved policy. An event association is not an indefinite legal hold.
- Place a legal hold: `python -m aegis_edge.legal_hold place --segment-id <SEGMENT_UUID> --actor <OPERATOR_ID> --reason "<REASON>"`.
- Release a legal hold: `python -m aegis_edge.legal_hold release --hold-id <HOLD_UUID> --actor <OPERATOR_ID> --reason "<RELEASE_REASON>"`. Release reason is mandatory. Both actions append retention audit records. One active hold per segment is enforced idempotently; a released hold remains in the audit history.
- Active legal holds are excluded from retention preview, READY-to-trash transition, and TRASHED purge. Existing manual `protected=true` records remain protected independently.
- Legacy event-linked segments created before INIT-020 remain protected if they were previously marked `protected=true`; this is intentionally conservative and requires an explicit reviewed migration/release process. No existing hold is silently removed.
- Policy changes affect future event-to-recording associations; they do not shorten deadlines already assigned to existing recordings. Automatic deletion remains disabled unless the existing two-key operator gate is explicitly enabled.


## Site administration and storage governance (INIT-021)

Apply Alembic revision `0008_site_admin_rbac` after INIT-020. This creates site-scoped management identities, role constraints, and an administrative audit ledger.

### Bootstrap and identity lifecycle

- Bootstrap the first site administrator from a trusted Edge operator shell:
  `python -m aegis_edge.create_site_user --site-id <SITE_UUID> --email admin@example.com --display-name "Site Admin" --role site_admin --ttl-days 90`.
- The CLI prints the high-entropy bearer token once. Store it in a secret manager; the database stores only its HMAC-SHA-256 digest using `AEGIS_TOKEN_PEPPER`.
- Subsequent identities can be created by a site administrator through `POST /api/v1/admin/sites/{site_id}/users`; the token is returned once. Users can be revoked through `POST /api/v1/admin/sites/{site_id}/users/{user_id}/revoke`.
- Management requests use `Authorization: Bearer <SITE_USER_TOKEN>` and `X-Site-User-ID: <SITE_USER_UUID>`. Device tokens and management tokens are separate credential classes.
- Roles: `viewer` can read site dashboards, recording metadata, retention policies, holds and previews; `operator` can additionally place legal holds; `site_admin` can change storage/retention policies, release holds, manage users and read administrative audit trails.
- Every request is scoped to the identity's site. Cross-site path parameters are rejected. Tokens expire (default 90 days) and can be revoked. Expose these APIs only behind HTTPS and a trusted identity/network boundary; MFA, SSO/OIDC federation, rate limiting, token rotation, and account recovery are production hardening work.

### Management endpoints

- `GET /api/v1/admin/sites/{site_id}/storage`: physical NAS capacity, site quota/reservations and recording counts by lifecycle status.
- `PUT /api/v1/admin/sites/{site_id}/storage-policy`: site-admin-only quota and warning/critical thresholds; writes both policy-specific and admin audit entries.
- `GET|PUT /api/v1/admin/sites/{site_id}/retention-policies`: view and configure site event/severity retention tiers.
- `GET /api/v1/admin/sites/{site_id}/recordings`: paginated site-wide recording metadata, integrity status and active-hold indicator; no filesystem path or media bytes are exposed.
- `GET /api/v1/admin/sites/{site_id}/retention/preview`: site-wide, read-only eligible recording preview. Event links do not become indefinite holds; active Legal Holds and manual protection remain excluded. No delete/execute HTTP endpoint is exposed.
- `GET|POST /api/v1/admin/sites/{site_id}/legal-holds`: inspect holds and place a hold (site admin or operator).
- `POST /api/v1/admin/sites/{site_id}/legal-holds/{hold_id}/release`: site-admin-only release; a reason is mandatory.
- `GET /api/v1/admin/sites/{site_id}/users`, `POST /api/v1/admin/sites/{site_id}/users`, and `POST /api/v1/admin/sites/{site_id}/users/{user_id}/revoke`: site-admin-only user lifecycle.
- `GET /api/v1/admin/sites/{site_id}/audit` and `GET /api/v1/admin/sites/{site_id}/recording-audit`: administrative and recording-retention audit trails.
- `GET /api/v1/admin/sites/{site_id}/capacity-history`: recorded capacity samples.

### Capacity trend collection

The dashboard's historical trend is populated by a scheduled collector. Run it every 15 minutes (or choose an interval appropriate for the NAS load):
`python -m aegis_edge.capacity_snapshot --site-id <SITE_UUID> --minimum-interval-minutes 15`.
The collector writes physical volume usage, indexed recording bytes, active reservations and quota state to `site_capacity_snapshots`. It does not scan or hash media. The dashboard reports an empty history until the collector has been scheduled. Use a trusted scheduler (systemd timer, cron or container scheduler); do not expose snapshot collection as a device endpoint.

### Safety boundaries

- No browser/API operation physically deletes recordings. The existing operator CLI remains the only retention executor and retains its preview-first plus explicit configuration gate.
- Site Admin may release Legal Holds; Operator may place but not release them. Release reason and actor are retained in the existing recording-retention audit table.
- Capacity metrics distinguish physical volume usage from indexed recording bytes and active quota reservations; they are not interchangeable.
- This phase provides authenticated APIs and the data contract for a management UI. A polished React/Tauri admin UI, OIDC/MFA, approval workflows, immutable external audit export, and PostgreSQL concurrency/security review remain follow-up work.


## INIT-025 staging migration verification

In a trusted operator environment with the staging database URL and token pepper available:

- Apply migrations only after a verified staging backup: run the guarded command in deploy/nas/db-migrations.sh with AEGIS_DEPLOYMENT_ENV=staging, AEGIS_BACKUP_VERIFIED=true and the explicit AEGIS_CONFIRM_MIGRATION_UPGRADE=UPGRADE_STAGING_DATABASE confirmation.
- Check drift without changing the schema: run deploy/nas/db-migrations.sh check.
- The verifier compares the database's applied Alembic revision set to every repository head. A mismatch blocks staging acceptance.
- Edge CI now applies every migration to an ephemeral PostgreSQL 16 service and runs this verifier before tests; SQLite unit tests alone are not treated as database migration verification.

Do not run the staging upgrade command against production. Production migrations require a separately reviewed change and a verified production backup/restore procedure.
