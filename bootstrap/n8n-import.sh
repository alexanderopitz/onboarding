#!/bin/sh
# Einmaliger Import von Credentials + Workflows in n8n.
# Laeuft im Container "n8n-import" VOR dem eigentlichen n8n-Start.
# Ein Marker im n8n-Volume verhindert, dass spaetere Aenderungen in der UI
# bei jedem Neustart ueberschrieben werden. Erneut importieren:
#   N8N_FORCE_REIMPORT=true docker compose up -d n8n-import
set -eu

MARKER=/home/node/.n8n/.jml-imported
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

if [ -f "$MARKER" ] && [ "${N8N_FORCE_REIMPORT:-false}" != "true" ]; then
  echo "[n8n-import] Bereits importiert ($(cat "$MARKER")) - nichts zu tun."
  exit 0
fi

# n8n >= 3 legt den Datenschluessel (Key-Rotation) erst beim ersten "n8n start"
# in der DB an. Darum n8n einmal kurz starten, bis /healthz antwortet.
echo "[n8n-import] Initialisiere n8n (einmaliger Kurzstart) ..."
N8N_PORT=5690 n8n start > "$TMP/start.log" 2>&1 &
PID=$!
i=0
until node -e "fetch('http://127.0.0.1:5690/healthz/readiness').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"; do
  i=$((i+1))
  if [ $i -gt 90 ] || ! kill -0 $PID 2>/dev/null; then
    echo "[n8n-import] n8n startete nicht:"; tail -30 "$TMP/start.log"; exit 1
  fi
  sleep 2
done
kill $PID; wait $PID 2>/dev/null || true

echo "[n8n-import] Erzeuge Credentials aus Umgebungsvariablen ..."
node /bootstrap/n8n-credentials.js > "$TMP/credentials.json"
n8n import:credentials --input="$TMP/credentials.json"

echo "[n8n-import] Importiere Workflows ..."
n8n import:workflow --separate --input=/workflows

# Workflows veroeffentlichen (= aktivieren). n8n >= 3 ruft auch den Error
# Workflow nur auf, wenn er veroeffentlicht ist.
for id in jmlErrorHandler1 jmlJoinerFlow001 jmlMoverFlow0001 jmlLeaverFlow001; do
  n8n publish:workflow --id="$id"
done

date -u +%Y-%m-%dT%H:%M:%SZ > "$MARKER"
echo "[n8n-import] Fertig."
