#!/usr/bin/env bash
# Waits until the lab is ready to take webhooks (used by CI, handy locally).
# Usage: ./scripts/wait-ready.sh [timeout-seconds]   (default 900)
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
export MSYS_NO_PATHCONV=1

TIMEOUT=${1:-900}
env_value() { grep "^$1=" .env | cut -d= -f2- || true; }
PROFILES=",${COMPOSE_PROFILES:-$(env_value COMPOSE_PROFILES)},"   # env var wins, like in docker compose
port() { env_value "$1" | grep . || echo "$2"; }

checks=(
  "webhook gateway|curl -skf https://localhost:$(port WEBHOOK_HOST_PORT 8443)/health"
  "n8n|curl -sf http://localhost:$(port N8N_HOST_PORT 5678)/healthz/readiness"
  "AD API|docker compose exec -T samba-dc python3 -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')\""
  "Password Pusher|curl -sf http://localhost:$(port PWPUSH_HOST_PORT 5100)/up"
)
if [[ "$PROFILES" == *",full,"* ]]; then
  checks+=("Zammad API|curl -sf -H 'Authorization: Token token=$(env_value ZAMMAD_API_TOKEN)' http://localhost:$(port ZAMMAD_HOST_PORT 8080)/api/v1/users/me")
fi
if [[ "$PROFILES" == *",lite,"* ]]; then
  checks+=("Zammad lite|curl -sf http://localhost:$(port ZAMMAD_HOST_PORT 8080)/health")
fi
if [[ "$PROFILES" == *",siem,"* ]]; then
  checks+=("Grafana|curl -sf http://localhost:$(port GRAFANA_HOST_PORT 3000)/api/health")
  checks+=("Loki|docker compose exec -T loki wget -qO- http://127.0.0.1:3100/ready")
fi

start=$(date +%s)
for entry in "${checks[@]}"; do
  name=${entry%%|*}; cmd=${entry#*|}
  printf '%-18s' "$name"
  until eval "$cmd" >/dev/null 2>&1; do
    if [ $(( $(date +%s) - start )) -gt "$TIMEOUT" ]; then
      echo " TIMEOUT"; docker compose ps -a; exit 1
    fi
    sleep 5
  done
  echo " ready ($(( $(date +%s) - start ))s)"
done
# n8n registers the production webhooks a moment after /healthz is up
sleep 5
