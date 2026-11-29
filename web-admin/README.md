# Aegis Web Management Console

React + TypeScript + Vite console for the INIT-021 Edge Admin API.

## Development

    cd web-admin
    npm install
    npm run dev

Vite proxies /api to http://127.0.0.1:8080 by default. Set AEGIS_EDGE_PROXY to override the proxy target. Set VITE_AEGIS_API_URL at build time for a separately hosted API.

## Build

    npm ci
    npm run build

Serve dist/ through the same HTTPS origin as Edge API where possible. Do not expose API traffic over plaintext HTTP outside trusted development environments.

## Authentication and authorization

- Site ID, Site User ID and bearer token are entered explicitly.
- Credentials remain in React memory; reload/logout clears the session. No localStorage or sessionStorage persistence.
- Requests use Authorization: Bearer and X-Site-User-ID; cookies are omitted.
- UI role only gates controls. Edge API site-scoped RBAC remains authoritative.
- User creation displays the one-time token in the active session; deliver it securely and never log it.
- Prefer same-origin reverse proxy. If CORS is necessary, allow only the exact trusted console origin.

## Pages

- Overview: physical volume, site quota, recording status.
- Recordings: paginated metadata, integrity state, legal hold indicator, read-only retention preview, hold placement for operator/admin.
- Retention: event/severity retention and storage quota policy.
- Legal Holds: active/history list and Site Admin release with mandatory reason.
- Administration: Site Admin user lifecycle and audit log.

No filesystem paths, media downloads, physical deletion, OIDC/SSO, MFA, approval workflow or persistent browser sessions are exposed in this phase.


## INIT-023: timeline, capacity trends, and session controls

- The Overview chart reads `GET /api/v1/admin/sites/{site_id}/capacity-history?limit=96`. It remains empty until the trusted NAS capacity-snapshot collector is scheduled.
- The Event Timeline reads `GET /api/v1/admin/sites/{site_id}/events`, supports severity and event-type filters, and returns linked recording metadata without exposing filesystem paths or media bytes.
- Browser credentials remain memory-only. Any HTTP 401 clears the active console session. A 30-minute inactivity timer also clears the in-memory session; users must reconnect.
- `npm run test` runs role-matrix and capacity-chart unit tests. `npm run test:e2e` runs Playwright browser smoke tests against a mocked API contract; it is not a substitute for live NAS acceptance.
- For an HTTPS same-origin deployment, build the provided Docker image and run Caddy with the Edge API on the same private container network. See `docs/deployment/nas-web-console.md`.
