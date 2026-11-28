# Aegis Edge API

Site-local API for device enrollment, heartbeats, event ingestion, and the transactional outbox.

## Runtime

- Python 3.11+
- PostgreSQL 15+
- Install: `python -m pip install -e '.[dev]'`
- Configure `AEGIS_DATABASE_URL` and `AEGIS_TOKEN_PEPPER` (at least 32 random characters).
- Run migrations before starting the API.
- Start: `uvicorn aegis_edge.main:app --host 0.0.0.0 --port 8080`

Never commit the pepper, database password, enrollment codes, or issued device tokens. The raw device token is returned once at enrollment; only its peppered SHA-256 digest is stored.

## Provisioning an enrollment grant

Create a high-entropy one-time code (at least 20 random characters) out-of-band. Compute its digest using the same pepper scheme as `routers/devices.py` and insert a row into `enrollment_grants` with a valid site UUID and expiry. A grant is consumed atomically during enrollment. Production provisioning should be an authenticated administrator workflow with audit logging; direct SQL insertion is an interim operator procedure only.

## API

- `POST /api/v1/devices/enroll`: one-time enrollment code exchanged for a site-scoped device token.
- `POST /api/v1/devices/{device_id}/heartbeat`: bearer-authenticated heartbeat; device ID must match the authenticated token.
- `POST /api/v1/events`: bearer-authenticated event ingestion requiring `Idempotency-Key`.

## Important limitations

This phase provides a first API implementation, not a complete production security boundary. Add rate limiting, enrollment administration and audit, token rotation/revocation endpoints, TLS termination, request-size limits at the reverse proxy, database migrations, structured audit events, and integration tests before exposing the service beyond a trusted site network. Enrollment codes must be generated and delivered securely. Database schema must be applied using Alembic; the API does not auto-create tables.
