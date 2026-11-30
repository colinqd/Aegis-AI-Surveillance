#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "$SCRIPT_DIR/.env" ]]; then
  chmod 600 "$SCRIPT_DIR/.env"
  set -a
  # shellcheck disable=SC1091
  source "$SCRIPT_DIR/.env"
  set +a
fi

: "${AEGIS_HOSTNAME:?Set AEGIS_HOSTNAME}"
: "${AEGIS_SITE_ID:?Set AEGIS_SITE_ID}"
: "${AEGIS_SITE_USER_ID:?Set AEGIS_SITE_USER_ID}"
: "${AEGIS_SITE_USER_TOKEN:?Set AEGIS_SITE_USER_TOKEN}"
: "${AEGIS_EXPECTED_ROLE:?Set AEGIS_EXPECTED_ROLE to viewer, operator, or site_admin}"

umask 077
BASE_URL="https://${AEGIS_HOSTNAME}"
CURL_TLS_ARGS=()
if [[ -n "${AEGIS_TLS_CA_FILE:-}" ]]; then
  [[ -r "$AEGIS_TLS_CA_FILE" ]] || { echo "AEGIS_TLS_CA_FILE is not readable." >&2; exit 2; }
  CURL_TLS_ARGS=(--cacert "$AEGIS_TLS_CA_FILE")
fi
AUTH_FILE="$(mktemp)"
HEADERS_FILE="$(mktemp)"
BODY_FILE="$(mktemp)"
cleanup() { rm -f "$AUTH_FILE" "$HEADERS_FILE" "$BODY_FILE"; }
trap cleanup EXIT

# Do not echo bearer credentials or put them in this script's argument list.
printf 'header = "Authorization: Bearer %s"\nheader = "X-Site-User-ID: %s"\n' \
  "$AEGIS_SITE_USER_TOKEN" "$AEGIS_SITE_USER_ID" > "$AUTH_FILE"
chmod 600 "$AUTH_FILE"

fail() { echo "FAIL: $*" >&2; exit 1; }
pass() { echo "PASS: $*"; }

request_code() {
  local url="$1"
  shift
  curl --silent --show-error --max-time 15 "${CURL_TLS_ARGS[@]}" "$@" \
    --dump-header "$HEADERS_FILE" --output "$BODY_FILE" \
    --write-out '%{http_code}' "$url"
}

expect_code() {
  local expected="$1" actual="$2" label="$3"
  [[ "$actual" == "$expected" ]] || {
    echo "Response body for $label:" >&2
    sed -n '1,20p' "$BODY_FILE" >&2
    fail "$label expected HTTP $expected, got $actual"
  }
  pass "$label returned HTTP $expected"
}

# HTTPS and proxy health.
code="$(request_code "$BASE_URL/healthz")"
expect_code 200 "$code" "HTTPS health endpoint"
for h in strict-transport-security x-content-type-options x-frame-options content-security-policy referrer-policy permissions-policy; do
  grep -Eiq "^$h:" "$HEADERS_FILE" || fail "Missing security response header: $h"
done
pass "HTTPS security response headers present"

# Unauthenticated management requests must fail closed.
code="$(request_code "$BASE_URL/api/v1/admin/sites/$AEGIS_SITE_ID/me")"
expect_code 401 "$code" "Unauthenticated identity request"

# Authenticate with the site-scoped identity.
code="$(request_code "$BASE_URL/api/v1/admin/sites/$AEGIS_SITE_ID/me" --config "$AUTH_FILE")"
expect_code 200 "$code" "Authenticated identity request"
python - "$BODY_FILE" "$AEGIS_SITE_ID" "$AEGIS_SITE_USER_ID" "$AEGIS_EXPECTED_ROLE" <<'PY'
import json, sys
path, site_id, user_id, role = sys.argv[1:]
with open(path, encoding="utf-8") as f:
    body = json.load(f)
assert body.get("site_id") == site_id, "identity site_id mismatch"
assert body.get("user_id") == user_id, "identity user_id mismatch"
assert body.get("role") == role, "server role mismatch"
PY
pass "Server-authoritative identity matches expected site, user and role"
grep -Eiq '^cache-control:.*no-store' "$HEADERS_FILE" || fail "Management API response missing Cache-Control: no-store"
pass "Management API responses are marked no-store"

# A valid site token must not cross the site boundary.
OTHER_SITE_ID="$(python -c 'import uuid; print(uuid.uuid4())')"
code="$(request_code "$BASE_URL/api/v1/admin/sites/$OTHER_SITE_ID/me" --config "$AUTH_FILE")"
expect_code 403 "$code" "Cross-site identity request"

# Read-only management endpoints must return only metadata, never raw paths.
for path in \
  "/api/v1/admin/sites/$AEGIS_SITE_ID/recordings?limit=1&offset=0" \
  "/api/v1/admin/sites/$AEGIS_SITE_ID/events?limit=1" \
  "/api/v1/admin/sites/$AEGIS_SITE_ID/capacity-history?limit=1"; do
  code="$(request_code "$BASE_URL$path" --config "$AUTH_FILE")"
  expect_code 200 "$code" "Read-only endpoint $path"
  if grep -Eiq '"(relative_path|trashed_path|embedding|face_template|raw_metadata)"[[:space:]]*:' "$BODY_FILE"; then
    fail "Sensitive filesystem/biometric/raw metadata field leaked by $path"
  fi
done
pass "Recording, event and capacity endpoints expose no raw path or biometric fields"

# Verify the role-specific deny boundary without changing any stored record.
if [[ "$AEGIS_EXPECTED_ROLE" == "viewer" ]]; then
  code="$(curl --silent --show-error --max-time 15 "${CURL_TLS_ARGS[@]}" --config "$AUTH_FILE" \
    -H 'Content-Type: application/json' \
    -o "$BODY_FILE" -w '%{http_code}' \
    -X POST "$BASE_URL/api/v1/admin/sites/$AEGIS_SITE_ID/legal-holds" \
    --data '{"segment_id":"00000000-0000-4000-8000-000000000001","reason":"INIT-025 permission probe"}')"
  expect_code 403 "$code" "Viewer Legal Hold placement denial"
elif [[ "$AEGIS_EXPECTED_ROLE" == "operator" ]]; then
  HOLD_ID="$(python -c 'import uuid; print(uuid.uuid4())')"
  code="$(curl --silent --show-error --max-time 15 "${CURL_TLS_ARGS[@]}" --config "$AUTH_FILE" \
    -H 'Content-Type: application/json' \
    -o "$BODY_FILE" -w '%{http_code}' \
    -X POST "$BASE_URL/api/v1/admin/sites/$AEGIS_SITE_ID/legal-holds/$HOLD_ID/release" \
    --data '{"reason":"INIT-025 permission probe"}')"
  expect_code 403 "$code" "Operator Legal Hold release denial"
elif [[ "$AEGIS_EXPECTED_ROLE" == "site_admin" ]]; then
  code="$(request_code "$BASE_URL/api/v1/admin/sites/$AEGIS_SITE_ID/audit?limit=1" --config "$AUTH_FILE")"
  expect_code 200 "$code" "Site Admin audit access"
else
  fail "Unknown AEGIS_EXPECTED_ROLE: $AEGIS_EXPECTED_ROLE"
fi

echo
echo "Acceptance checks passed for role: $AEGIS_EXPECTED_ROLE"
echo "This script does not execute write operations, create or release legal holds, change policies, or delete recordings."
