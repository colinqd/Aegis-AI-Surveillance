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
: "${AEGIS_HOSTNAME:?Set AEGIS_HOSTNAME to the deployed console hostname}"
command -v curl >/dev/null 2>&1 || { echo "curl is required." >&2; exit 2; }
command -v openssl >/dev/null 2>&1 || { echo "openssl is required." >&2; exit 2; }
command -v getent >/dev/null 2>&1 || { echo "getent is required." >&2; exit 2; }

HOST="$AEGIS_HOSTNAME"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
CURL_CA_ARGS=()
OPENSSL_CA_ARGS=()
if [[ -n "${AEGIS_TLS_CA_FILE:-}" ]]; then
  [[ -r "$AEGIS_TLS_CA_FILE" ]] || { echo "AEGIS_TLS_CA_FILE is not readable." >&2; exit 2; }
  CURL_CA_ARGS=(--cacert "$AEGIS_TLS_CA_FILE")
  OPENSSL_CA_ARGS=(-CAfile "$AEGIS_TLS_CA_FILE")
fi

getent ahosts "$HOST" > "$TMP_DIR/dns.txt" || {
  echo "FAIL: hostname does not resolve: $HOST" >&2
  exit 1
}
echo "PASS: DNS resolves $HOST"

HTTP_CODE="$(curl --silent --show-error --max-time 15 -o /dev/null -D "$TMP_DIR/http.headers" -w '%{http_code}' "http://$HOST/")"
if [[ "$HTTP_CODE" != "301" && "$HTTP_CODE" != "302" && "$HTTP_CODE" != "307" && "$HTTP_CODE" != "308" ]]; then
  echo "FAIL: HTTP endpoint should redirect to HTTPS; got $HTTP_CODE" >&2
  exit 1
fi
grep -Eiq '^location:[[:space:]]*https://' "$TMP_DIR/http.headers" || {
  echo "FAIL: HTTP response did not redirect to an HTTPS location." >&2
  exit 1
}
echo "PASS: HTTP redirects to HTTPS"

HTTPS_CODE="$(curl --silent --show-error --fail --max-time 20 "${CURL_CA_ARGS[@]}" -o "$TMP_DIR/health.body" -w '%{http_code}' "https://$HOST/healthz")"
[[ "$HTTPS_CODE" == "200" ]] || {
  echo "FAIL: HTTPS /healthz returned $HTTPS_CODE" >&2
  exit 1
}
grep -Eq '("status"[[:space:]]*:[[:space:]]*"ok"|^ok$)' "$TMP_DIR/health.body" || {
  echo "FAIL: HTTPS health response body is not the expected JSON status." >&2
  exit 1
}
echo "PASS: HTTPS health endpoint and certificate chain validation"

openssl s_client -connect "$HOST:443" -servername "$HOST" -showcerts "${OPENSSL_CA_ARGS[@]}" </dev/null 2>"$TMP_DIR/tls.stderr" |
  openssl x509 -out "$TMP_DIR/leaf.pem" 2>/dev/null
openssl x509 -in "$TMP_DIR/leaf.pem" -noout -checkhost "$HOST"
openssl x509 -in "$TMP_DIR/leaf.pem" -noout -checkend 2592000 >/dev/null || {
  echo "FAIL: TLS certificate expires within 30 days." >&2
  exit 1
}
echo "PASS: certificate SAN matches hostname and has more than 30 days remaining"

curl --silent --show-error --head --max-time 15 "${CURL_CA_ARGS[@]}" "https://$HOST/" -D "$TMP_DIR/https.headers" -o /dev/null
for HEADER in strict-transport-security x-content-type-options x-frame-options content-security-policy referrer-policy permissions-policy; do
  grep -Eiq "^$HEADER:" "$TMP_DIR/https.headers" || {
    echo "FAIL: missing security response header: $HEADER" >&2
    exit 1
  }
done
echo "PASS: expected security response headers are present"
