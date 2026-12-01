# Aegis Web Management Console

React + TypeScript + Vite console for the site-scoped Edge Admin API.

## Runtime requirements

- Node.js 22.12 or later within the Node.js 22 line.
- npm 10.9.9 (pinned by the `packageManager` field).
- A committed npm v3 `package-lock.json` is the source of truth for the Web Console dependency graph.

## Development

    cd web-admin
    npm ci
    npm run dev

The development and preview servers bind to `127.0.0.1` only. Vite proxies `/api` to `http://127.0.0.1:8080` by default. Set `AEGIS_EDGE_PROXY` to override the proxy target. Do not expose the Vite development server on a LAN or the public Internet.

## Build and test

    npm ci
    npm run test
    npm run build
    npx playwright install --with-deps chromium
    npm run test:e2e

Playwright browser tests use a mocked Edge API. They verify UI behavior and role gating, not a live NAS deployment.

## Authentication and authorization

- Site ID, Site User ID and bearer token are entered explicitly.
- Credentials remain in React memory; reload/logout clears the session. No localStorage or sessionStorage persistence.
- Requests use Authorization: Bearer and X-Site-User-ID; cookies are omitted.
- UI role only gates controls. Edge API site-scoped RBAC remains authoritative.
- User creation displays the one-time token in the active session; deliver it securely and never log it.
- Prefer same-origin HTTPS reverse proxy. If CORS is necessary, allow only the exact trusted console origin.

## Pages

- Overview: physical volume, site quota, recording status and capacity trend.
- Events: site-scoped event timeline and associated recording metadata.
- Recordings: paginated metadata, integrity state, legal hold indicator, read-only retention preview, hold placement for operator/admin.
- Retention: event/severity policy and storage quota policy.
- Legal Holds: active/history list; Site Admin release requires a reason.
- Administration: Site Admin user lifecycle and audit log.

The console does not expose filesystem paths, raw media download, physical deletion, OIDC/SSO, MFA, or persistent browser sessions.

## Dependency security

- The committed `package-lock.json` (lockfile version 3) pins the complete dependency graph.
- CI and the Docker build use `npm ci`; do not regenerate or hand-edit the lockfile for ordinary builds.
- The dependency audit workflow runs `npm ci` followed by `npm audit --audit-level=high` and uploads the machine-readable inventory.
- Audit on 2026-11-30 reported zero info, low, moderate, high or critical advisories for the committed graph. Re-run the audit for every dependency update; this result is a point-in-time snapshot, not a guarantee about future advisories.
- Review any new advisory and regenerate the lockfile with npm 10.9.9 in a trusted environment before merging dependency changes.

## Deployment

The multi-stage Dockerfile installs from the committed lockfile using `npm ci`. See `docs/deployment/nas-web-console.md`.
