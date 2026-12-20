#!/usr/bin/env bash
# Runs a complete joiner -> mover -> leaver cycle with the sample payloads.
# Requests are signed like a real HR system would sign them (HMAC-SHA256 over
# "<timestamp>.<path>.<body>") and sent over TLS to the webhook gateway. The
# gateway certificate is pinned (copied from the container), not ignored.
# Usage: ./scripts/test-jml.sh [joiner|mover|leaver|all] [payload.json]
set -euo pipefail
cd "$(dirname "$0")/.."

env_value() { grep "^$1=" .env | cut -d= -f2- || true; }
SECRET=$(env_value JML_HMAC_SECRET)
PORT=$(env_value WEBHOOK_HOST_PORT); PORT=${PORT:-8443}
[ -n "$SECRET" ] || { echo "JML_HMAC_SECRET missing in .env"; exit 1; }

CERT=certs/webhook-gateway.crt
mkdir -p certs
MSYS_NO_PATHCONV=1 docker compose exec -T webhook-gateway cat /etc/nginx/certs/lab.crt > "$CERT"  # (MSYS_*: Git Bash on Windows)

# sign_and_send <step> [file]
call() {
  local path="/webhook/jml/$1" file="${2:-samples/$1.json}" ts sig
  ts=$(date +%s)
  sig=$({ printf '%s.%s.' "$ts" "$path"; cat "$file"; } | openssl dgst -sha256 -hmac "$SECRET" | sed 's/^.*= //')
  echo "== $1"
  curl -sS --cacert "$CERT" -w "\nHTTP %{http_code}\n\n" -X POST "https://localhost:${PORT}${path}" \
    -H "Content-Type: application/json; charset=utf-8" \
    -H "X-JML-Timestamp: ${ts}" -H "X-JML-Signature: v1=${sig}" \
    --data-binary "@${file}"
}

case "${1:-all}" in
  joiner|mover|leaver) call "$1" "${2:-}" ;;
  all) call joiner; sleep 2; call mover; sleep 2; call leaver ;;
  *) echo "Unknown step: $1"; exit 1 ;;
esac
