# Exports the JML workflows from the running n8n into .\workflows (sanitized).
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
Get-Content -Raw scripts/n8n-export-clean.js | docker compose exec -T n8n node -
docker compose cp n8n:/tmp/jml-export/. workflows/
Write-Host "Done. Review the changes with: git diff workflows/"
