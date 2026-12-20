#!/bin/sh
# One-time import of credentials + workflows into n8n.
# Runs in the "n8n-import" container BEFORE n8n itself starts.
# A marker in the n8n volume prevents later changes made in the UI from being
# overwritten on every restart. To import again:
#   N8N_FORCE_REIMPORT=true docker compose up -d --force-recreate n8n-import
set -eu

MARKER=/home/node/.n8n/.jml-imported
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

if [ -f "$MARKER" ] && [ "${N8N_FORCE_REIMPORT:-false}" != "true" ]; then
  echo "[n8n-import] Already imported ($(cat "$MARKER")) - nothing to do."
  exit 0
fi

# n8n >= 3 only creates its data encryption key (key rotation) in the DB on the
# first "n8n start". So start n8n briefly until /healthz responds.
echo "[n8n-import] Initializing n8n (one-time short start) ..."
N8N_PORT=5690 n8n start > "$TMP/start.log" 2>&1 &
PID=$!
i=0
until node -e "fetch('http://127.0.0.1:5690/healthz/readiness').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"; do
  i=$((i+1))
  if [ $i -gt 90 ] || ! kill -0 $PID 2>/dev/null; then
    echo "[n8n-import] n8n did not start:"; tail -30 "$TMP/start.log"; exit 1
  fi
  sleep 2
done
kill $PID; wait $PID 2>/dev/null || true

echo "[n8n-import] Generating credentials from environment variables ..."
node /bootstrap/n8n-credentials.js > "$TMP/credentials.json"
n8n import:credentials --input="$TMP/credentials.json"

echo "[n8n-import] Importing workflows ..."
n8n import:workflow --separate --input=/workflows

# Publish (= activate) the workflows. n8n >= 3 only calls the error
# workflow if it is published as well.
for id in jmlErrorHandler1 jmlJoinerFlow001 jmlMoverFlow0001 jmlLeaverFlow001 jmlApprovalFlow01 jmlSecAlertFlow1; do
  n8n publish:workflow --id="$id"
done

date -u +%Y-%m-%dT%H:%M:%SZ > "$MARKER"
echo "[n8n-import] Done."
