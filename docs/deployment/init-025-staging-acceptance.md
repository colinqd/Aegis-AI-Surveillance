# INIT-025 — NAS Staging Deployment and Operational Acceptance

## Goal and scope

INIT-025 moves Aegis from CI-validated code to a controlled, site-local staging deployment. It does not make the product production-ready by itself. Staging must use a dedicated site, dedicated site users/device, isolated PostgreSQL restore target and disposable recording test volume. Do not use a production database or recording volume for destructive tests.

## 0. Required deployment facts

Record, in the operator's private change ticket (not in Git):

- NAS model / OS / Docker version / storage filesystem
- Staging hostname and DNS A/AAAA results
- Edge API container name, PostgreSQL container name and shared private Docker network
- Host recording volume path and container mount path
- Site UUID, test device ID and three staging site-user IDs/roles
- TLS mode: public ACME or approved internal CA
- Encrypted backup destination and retention owner
- Rollback image digest and previous known-good config

Do not place passwords, bearer tokens, private keys, DB URLs or local network diagrams in this repository.

## 1. Deploy prerequisites

1. Create the dedicated NAS recordings directory on the intended storage volume and grant the Edge container UID 10001 write access (for a simple POSIX-permission volume, for example: sudo chown 10001:10001 /volume1/aegis-recordings). Do not use a general shared folder or the container writable layer.
2. Copy deploy/nas/.env.example to deploy/nas/.env, then run chmod 600 deploy/nas/.env. Generate two independent secrets locally with openssl rand -hex 32: use one for AEGIS_POSTGRES_PASSWORD and the other for AEGIS_TOKEN_PEPPER. Never commit or paste the resulting .env values into this public repository.
3. Confirm AEGIS_DEPLOYMENT_ENV=staging, AEGIS_SOURCE_DATABASE_CLASS=staging and replace the sample AEGIS_RECORDINGS_HOST_PATH with the actual mounted NAS path.
4. From deploy/nas run ./preflight.sh. It validates both Compose models and confirms the private network will be created by the Edge stack if it does not exist.
5. Start the private DB and API stack: docker compose --env-file .env -f docker-compose.edge.yml up -d --build postgres edge-api. PostgreSQL and Edge API publish no host ports. PostgreSQL is attached only to the isolated internal database network; Edge API joins that network and the separate Edge/Console proxy network.
6. Create an empty restore-drill database and export the private environment in a trusted operator shell:
   
       set -a
       source .env
       set +a
       docker exec "$AEGIS_POSTGRES_CONTAINER" createdb -U "$AEGIS_POSTGRES_USER" "${AEGIS_POSTGRES_DB}_restore_drill"
       export AEGIS_DATABASE_URL="postgresql://${AEGIS_POSTGRES_USER}:${AEGIS_POSTGRES_PASSWORD}@postgres:5432/${AEGIS_POSTGRES_DB}"
       export AEGIS_RESTORE_DATABASE_URL="postgresql://${AEGIS_POSTGRES_USER}:${AEGIS_POSTGRES_PASSWORD}@postgres:5432/${AEGIS_POSTGRES_DB}_restore_drill"
       export AEGIS_RESTORE_TARGET_CLASS=isolated-staging
       export AEGIS_RESTORE_CONFIRM=RESTORE_TO_EMPTY_STAGING_DATABASE
       export AEGIS_BACKUP_DIR=/volume1/aegis-backups/restore-drill
   
   Run python3 backup-restore-drill.py from deploy/nas. The first-boot drill verifies an empty database can be backed up/restored before initial migrations; on later upgrades it verifies the current schema/data. The tool runs PostgreSQL utilities inside the private Postgres container and does not publish a DB port. Store the dump only on an encrypted NAS volume; the script sets restrictive file permissions but does not encrypt the archive.
7. Only after the drill exits PASS and its dump/checksum are recorded, export AEGIS_BACKUP_VERIFIED=true and run ./db-migrations.sh upgrade from deploy/nas. Do not run it against production. Then run ./db-migrations.sh check and ./staging-preflight.sh again.
8. Start the web console using the separate docker-compose.yml: docker compose --env-file .env -f docker-compose.yml up -d --build. It joins only the Edge/Console proxy network and publishes Caddy ports 80/443. PostgreSQL remains isolated on the DB-only network.

## 2. Verify runtime and migrations

From repository root, set these operator environment variables in a trusted shell:

- AEGIS_EDGE_CONTAINER — Edge API container name
- AEGIS_POSTGRES_CONTAINER — PostgreSQL container name
- AEGIS_RECORDINGS_HOST_PATH — actual host bind-mount source
- AEGIS_RECORDINGS_CONTAINER_PATH=/var/lib/aegis
- AEGIS_DOCKER_NETWORK — Edge/Console proxy network
- AEGIS_DB_DOCKER_NETWORK — internal database-only network

Then run:

    cd deploy/nas
    cp .env.example .env
    # Edit .env with staging hostname, email, upstream and network.
    ./preflight.sh
    ./staging-preflight.sh

The staging preflight checks that Edge API joins both the database and proxy networks, PostgreSQL joins only the isolated DB network, neither publishes a host port, PostgreSQL is ready, Edge API is healthy, the configured secret/disable-delete guards are present, and the recordings mount source/destination is exact and writable by container UID 10001. It prints no DB URL or token.

Check Alembic drift from repository root:

    ./deploy/nas/db-migrations.sh check

When the backup is verified and the operator has approved the staging migration:

    AEGIS_DEPLOYMENT_ENV=staging \
    AEGIS_CONFIRM_MIGRATION_UPGRADE=UPGRADE_STAGING_DATABASE \
    AEGIS_BACKUP_VERIFIED=true \
      ./deploy/nas/db-migrations.sh upgrade

The upgrade command refuses to run unless the staging environment, explicit confirmation string and verified-backup flag are all set. It applies all repository heads and verifies the live DB head set matches the migration graph.

## 3. PostgreSQL backup and isolated restore drill

Use deploy/nas/backup-restore-drill.py only with a staging source database and an explicitly separate, already-created empty restore database. The restore DB name must end with _restore_drill. When AEGIS_POSTGRES_CONTAINER is set, PostgreSQL client utilities run inside that container; they are not required on the NAS host.

Required operator environment:

- AEGIS_DEPLOYMENT_ENV=staging
- AEGIS_SOURCE_DATABASE_CLASS=staging
- AEGIS_POSTGRES_CONTAINER (for container-local pg_dump/pg_restore, avoiding a published database port)
- AEGIS_DATABASE_URL — staging source DSN
- AEGIS_RESTORE_DATABASE_URL — empty restore target DSN
- AEGIS_RESTORE_TARGET_CLASS=isolated-staging
- AEGIS_RESTORE_CONFIRM=RESTORE_TO_EMPTY_STAGING_DATABASE
- AEGIS_BACKUP_DIR — private directory on an encrypted NAS volume with restrictive ACLs (the script enforces mode 0600 but does not encrypt the dump itself)

From deploy/nas, load the private .env values and provide the two database DSNs. Do not paste the resulting values into logs or tickets:

    set -a
    source .env
    set +a
    export AEGIS_DATABASE_URL="postgresql://${AEGIS_POSTGRES_USER}:${AEGIS_POSTGRES_PASSWORD}@postgres:5432/${AEGIS_POSTGRES_DB}"
    export AEGIS_RESTORE_DATABASE_URL="postgresql://${AEGIS_POSTGRES_USER}:${AEGIS_POSTGRES_PASSWORD}@postgres:5432/${AEGIS_POSTGRES_DB}_restore_drill"
    export AEGIS_RESTORE_TARGET_CLASS=isolated-staging
    export AEGIS_RESTORE_CONFIRM=RESTORE_TO_EMPTY_STAGING_DATABASE
    export AEGIS_BACKUP_DIR=/volume1/aegis-backups/restore-drill

Run:

    python3 backup-restore-drill.py

The tool uses docker exec to run pg_dump, pg_restore and psql inside the private PostgreSQL container when AEGIS_POSTGRES_CONTAINER is set; no DB port is published. It creates a mode-0600 custom-format dump, refuses a non-empty target, does not drop/create/clean a database, restores to the target and compares Alembic revision sets and user-relation counts. The dump is not encrypted by the script; store it only on an encrypted NAS volume with restrictive ACLs. The dump contains site metadata and must be protected. It does not back up MP4 recordings or replace a separate recordings-volume backup.

For recording media, take a NAS-native snapshot/backup of the staging volume into a separate test target; restore a small approved sample to an isolated directory, then run the existing read-only integrity scanner against the restored sample/index. Never overwrite live indexed paths during a drill.

## 4. Console TLS and site RBAC

After starting web-console, run:

    cd deploy/nas
    ./tls-check.sh

The script checks DNS, HTTP-to-HTTPS redirect, TLS chain validation, hostname SAN, more than 30 days certificate validity, HTTPS health and required security headers. For internal Caddy TLS, export AEGIS_TLS_CA_FILE pointing to the trusted root certificate. Never use curl -k.

Then run acceptance.sh separately for each of the three staging identities, setting AEGIS_SITE_ID, AEGIS_SITE_USER_ID, AEGIS_SITE_USER_TOKEN and AEGIS_EXPECTED_ROLE=viewer|operator|site_admin in a trusted shell. If internal CA is used, also set AEGIS_TLS_CA_FILE; the acceptance script validates TLS using that CA.

Expected negative checks:
- Unauthenticated: 401
- Wrong-site identity: 403
- Viewer Legal Hold placement: 403
- Operator Legal Hold release: 403
- Site Admin audit access: 200

The script uses short-lived mode-0600 curl config and does not store tokens in the repository. It does not intentionally create/release a hold or modify storage/retention policy.

## 5. Data protection checks

- Confirm Edge API AEGIS_RECORDING_DELETION_ENABLED=false.
- Confirm backup/snapshot retention is independent of the app's 7-day trash grace period.
- Inspect GET /api/v1/admin/sites/{site_id}/retention/preview; verify preview_only, no automatic deletion and all Legal Hold/manual-protection exclusions.
- Run an integrity scan in read-only mode before and after restoring the media sample. Record counts for OK, MISSING, SIZE_MISMATCH, HASH_MISMATCH, PATH_UNSAFE and ORPHAN_FILE. Do not use persist/apply or delete/adopt modes during the initial drill.
- Verify upload quota and free-space reserve using a disposable test segment; do not fill the NAS volume to test error handling.
- Schedule aegis_edge.capacity_snapshot every 15 minutes and verify the capacity history endpoint returns actual saved points.

## 6. Android device gate

The current Android code does not yet wire the foreground service to CameraX recording or the NAS sync worker end to end. Therefore INIT-025 cannot claim a 24-hour phone-to-NAS soak. Follow android/docs/INIT-025-physical-device-soak.md; complete the 30-minute lifecycle smoke test now, and only schedule the 24-hour recording soak after the integration gate is implemented and independently tested.

## 7. Acceptance decision

Staging is accepted only when all applicable checks are evidenced:

- [ ] PostgreSQL is ready and all Alembic heads are applied
- [ ] Edge API is healthy and recording mount is exact/read-write
- [ ] DB/API have no host-published ports
- [ ] Backup dump exists, checksum recorded, and isolated restore passes
- [ ] Separate NAS recording snapshot/sample restore passes integrity verification
- [ ] HTTP redirects to HTTPS; hostname, trust chain and certificate expiry pass
- [ ] Viewer, Operator and Site Admin negative/positive RBAC checks pass
- [ ] Legal Hold / retention preview / no-delete gates pass
- [ ] Capacity history contains real scheduled samples
- [ ] Android smoke/soak result is accurately recorded; no 24/7 claim before end-to-end integration

A failed critical item blocks promotion. Attach sanitized command output, report files, image digests and operator sign-off to the private change ticket, not this public repository.

## 8. Rollback

1. Stop the web console and revert to the previous immutable image digest, retaining Caddy /data and /config.
2. Do not downgrade Alembic migrations automatically. Restore PostgreSQL only to a separate database and follow the site's reviewed recovery procedure.
3. Never roll back by deleting or overwriting recording media. Keep NAS snapshots intact until data integrity and legal-hold status are reconciled.
4. Record incident timeline, exact commit/image digest, migration head, backup checksum and recovery operator.
