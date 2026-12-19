#!/usr/bin/env bash
# Exportiert die JML-Workflows aus dem laufenden n8n nach ./workflows (bereinigt).
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose exec -T n8n node - < scripts/n8n-export-clean.js
docker compose cp n8n:/tmp/jml-export/. workflows/
echo "Fertig. Aenderungen pruefen mit: git diff workflows/"
