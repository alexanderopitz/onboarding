#!/usr/bin/env bash
# Exports the JML workflows from the running n8n into ./workflows (sanitized).
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose exec -T n8n node - < scripts/n8n-export-clean.js
docker compose cp n8n:/tmp/jml-export/. workflows/
echo "Done. Review the changes with: git diff workflows/"
