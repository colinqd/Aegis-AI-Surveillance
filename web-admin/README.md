# Aegis Web Management Console

React + TypeScript + Vite console for the site-scoped Edge Admin API.

## Runtime requirements

- Node.js 22.12 or later within the Node.js 22 line.
- npm 10 or later.
- `package-lock.json` has not yet been committed. Until it is available, use `npm install`; do not use `npm ci` or claim a reproducible dependency graph.

## Development

    cd web-admin
    npm install
    npm run dev

The development and preview servers bind to `127.0.0.1` only. Vite proxies `/api` to `http://127.0.0.1:8080` by default. Set `AEGIS_EDGE_PROXY` to override the proxy target. Do not expose the Vite development server on a LAN or the public Internet.

## Build and test

    npm install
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

- Vite, Vitest and Playwright are pinned to patched current release lines.
- A lockfile must be generated, reviewed and committed before production promotion. CI/Docker currently resolve dependencies without a committed lockfile, so installs are not yet byte-for-byte reproducible.
- `npm audit` is configured in CI to fail on High/Critical advisories. The post-upgrade audit has not completed successfully yet because recent GitHub Actions jobs failed before runner steps.
- Review Moderate advisories as well before promoting a production image.

## Deployment

For same-origin HTTPS hosting, build the provided multi-stage Docker image and run Caddy with the Edge API on the same private container network. See `docs/deployment/nas-web-console.md`.
