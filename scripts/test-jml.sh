#!/usr/bin/env bash
# Spielt einen kompletten Joiner -> Mover -> Leaver-Durchlauf mit den Beispieldaten ab.
# Aufruf: ./scripts/test-jml.sh [joiner|mover|leaver|all]
set -euo pipefail
cd "$(dirname "$0")/.."
TOKEN=$(grep '^JML_WEBHOOK_TOKEN=' .env | cut -d= -f2-)
PORT=$(grep '^N8N_HOST_PORT=' .env | cut -d= -f2- || true); PORT=${PORT:-5678}

call() {
  echo "== $1"
  curl -s -w "\nHTTP %{http_code}\n\n" -X POST "http://localhost:${PORT}/webhook/jml/$1" \
    -H "Content-Type: application/json; charset=utf-8" -H "X-JML-Token: ${TOKEN}" \
    --data-binary "@samples/$1.json"
}

case "${1:-all}" in
  joiner|mover|leaver) call "$1" ;;
  all) call joiner; sleep 2; call mover; sleep 2; call leaver ;;
  *) echo "Unbekannt: $1"; exit 1 ;;
esac
