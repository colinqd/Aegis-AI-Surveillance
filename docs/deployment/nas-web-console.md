# Aegis NAS Web Console Deployment Runbook

For a complete first-time NAS staging deployment (Edge API, PostgreSQL, network isolation, migrations, backup/restore and RBAC acceptance), follow [INIT-025 staging acceptance](init-025-staging-acceptance.md) before using this Console-specific guide.

This deploys the React console and Caddy reverse proxy. It assumes the Edge API and PostgreSQL are already deployed on the NAS.

## 1. Network and DNS

1. Put the Caddy container on the same private Docker network as the Edge API. The upstream default is `edge-api:8080`; set `AEGIS_EDGE_UPSTREAM` to the actual Docker DNS name and port if different.
2. Point the chosen DNS name at the NAS. For public ACME issuance, allow inbound TCP 80 and 443 from the certificate authority. For LAN-only deployments, use an approved internal CA and install its root certificate on every client; do not disable TLS verification.
3. Do not publish PostgreSQL or the Edge API directly to the public Internet. Only Caddy should publish 80/443.

## 2. Build and start

From `deploy/nas`:

```sh
cp .env.example .env
# Edit .env: hostname, ACME email, Edge API upstream, Docker network and TLS mode.
./preflight.sh
docker compose --env-file .env build
docker compose --env-file .env up -d
docker compose --env-file .env ps
```

The Compose definition publishes only Caddy on ports 80/443, uses an external private Docker network for the Edge API, keeps Caddy certificate/config state in named volumes, mounts the container root read-only, drops all capabilities except `NET_BIND_SERVICE`, and configures log rotation and a healthcheck. The container healthcheck probes a dedicated HTTP listener bound only to loopback at `127.0.0.1:8080`; this port is not published. The public hostname's `/healthz` endpoint remains available over HTTPS for external acceptance checks. The Edge API and PostgreSQL are not published by this Compose project.

Replace the sample hostname, email, network and upstream with deployment values. The API and Caddy must share a Docker network. Keep `/data` and `/config` persistent for certificate state. The console uses a same-origin `/api` path, so no browser CORS allowlist or build-time API URL is required.

## 3. Edge API prerequisites

- Apply all Alembic migrations to head (`0010_ptz_executor_binding`) before enabling the console.
  The PTZ panel reads `ptz_states` and `ptz_executors`, which later revisions create; against an
  older database those panels fail rather than showing nothing.
- Confirm the applied revision with `psql -c 'SELECT version_num FROM alembic_version'` instead of
  trusting this document; the chain head moves.
- Verify `AEGIS_TOKEN_PEPPER` is a strong secret (at least 32 random characters) and is stored outside the image and source control.
- Verify `AEGIS_RECORDINGS_MOUNT_PATH` is the actual mounted NAS volume and `AEGIS_REQUIRE_RECORDINGS_MOUNT=true`.
- Bootstrap the first Site Admin from a trusted shell. Capture the one-time bearer token into an approved secret manager; never place it in compose files, logs, browser storage or shell history.
- Restrict access with the site's network firewall/VPN and an account provisioning procedure. Caddy HTTPS does not replace Edge API RBAC.

## 4. Enable capacity history

The chart reads saved snapshots; it does not calculate or fake historical values. Schedule the collector on the NAS for each site, for example every 15 minutes:

With the Compose deployment described in INIT-025, Edge runs in a container, so run the
collector inside it rather than from a host virtualenv:

```cron
*/15 * * * * docker exec edge-api python -m aegis_edge.capacity_snapshot --site-id <SITE_UUID> --minimum-interval-minutes 15
```

If your deployment instead installs Edge directly on the host, substitute that interpreter and
working directory; the module and arguments are the same.

Run it under a dedicated service account with database access and read access to the mounted volume. Confirm that the capacity-history endpoint returns snapshots. Account for the snapshot interval and NAS I/O before increasing sampling frequency.

## 5. TLS and reverse-proxy checks

```sh
curl -fsSI https://console.example.net/
curl -fsS https://console.example.net/api/v1/admin/sites/<SITE_UUID>/me \
  -H 'Authorization: Bearer <TOKEN>' \
  -H 'X-Site-User-ID: <SITE_USER_UUID>'
```

The second command should return the server-authoritative role for that identity. Verify unauthenticated requests fail, a wrong-site ID returns 403, and an expired/revoked token returns 401. Browser devtools should show same-origin requests; the token must not appear in localStorage, sessionStorage, cookies, URL query strings or application logs.

## 6. Role acceptance matrix

| Capability | Viewer | Operator | Site Admin |
|---|---:|---:|---:|
| Overview, event timeline, recording metadata, capacity history | Yes | Yes | Yes |
| Place Legal Hold | No | Yes | Yes |
| Change storage quota or retention policy | No | No | Yes |
| Release Legal Hold with reason | No | No | Yes |
| Create/revoke site users and inspect admin audit | No | No | Yes |

The UI hides unavailable controls, but the Edge API is the authorization boundary. Repeat the negative authorization checks directly against the API for every deployed release.

## 7. Evidence retention and recovery safeguards

- Keep the retention executor disabled until the site's retention schedule, backups and legal-hold procedure are approved.
- Never enable `AEGIS_RECORDING_DELETION_ENABLED` merely to validate the console.
- Before a physical restore drill, generate an integrity manifest and restore a small sample into an isolated staging directory or test volume. Verify exact size and SHA-256, then record the outcome. Do not overwrite live indexed files during a drill.
- Keep filesystem snapshots/backups independent of the application trash grace period. Verify backup retention and encryption separately.

## 8. Rollback

Stop and remove the web-console container while retaining its named Caddy volumes. This does not modify recording data or Edge database state. Revert to the previous image tag if the UI build is faulty. Do not downgrade database migrations as part of a UI rollback.


## 9. Automated deployment acceptance

- Pre-deployment checks: `cd deploy/nas && ./preflight.sh`. It validates the Docker daemon, Compose, required environment variables, the pre-existing private Edge network and the resolved Compose model. It does not claim that the Edge API or database is healthy.
- Post-deployment checks: set `AEGIS_SITE_ID`, `AEGIS_SITE_USER_ID`, `AEGIS_SITE_USER_TOKEN` and `AEGIS_EXPECTED_ROLE` in the operator shell, then run `./deploy/nas/acceptance.sh` from the repository root.
- Run the acceptance script once for each Viewer, Operator and Site Admin identity. It verifies TLS, security headers, health, 401 for unauthenticated requests, server-derived identity, 403 for cross-site requests, no-store API responses, metadata minimization and role-specific deny rules.
- The script does not place/release Legal Holds, modify quotas/retention, or delete recordings. Run it against a staging site first. The bearer token is written to a short-lived mode-0600 curl config file and removed on exit; use an isolated trusted operator shell.
- For a LAN-only deployment, set `AEGIS_TLS_DIRECTIVE=tls internal`. Install Caddy's local root certificate from its persistent `/data/caddy/pki/authorities/local/root.crt` into every trusted browser/client or configure the verifier with that CA. Never use `curl -k` or disable certificate validation.
