# Exportiert die JML-Workflows aus dem laufenden n8n nach .\workflows (bereinigt).
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
Get-Content -Raw scripts/n8n-export-clean.js | docker compose exec -T n8n node -
docker compose cp n8n:/tmp/jml-export/. workflows/
Write-Host "Fertig. Aenderungen pruefen mit: git diff workflows/"
