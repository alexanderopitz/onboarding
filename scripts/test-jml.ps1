# Runs a complete joiner -> mover -> leaver cycle with the sample payloads.
# Usage: powershell -ExecutionPolicy Bypass -File scripts/test-jml.ps1 [-Step joiner|mover|leaver|all]
param([ValidateSet('joiner', 'mover', 'leaver', 'all')][string]$Step = 'all')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$envVars = @{}
Get-Content (Join-Path $root '.env') | Where-Object { $_ -match '^([A-Z0-9_]+)=(.*)$' } | ForEach-Object { $envVars[$Matches[1]] = $Matches[2] }
$port = if ($envVars['N8N_HOST_PORT']) { $envVars['N8N_HOST_PORT'] } else { '5678' }

function Invoke-JmlStep([string]$name) {
    Write-Host "== $name" -ForegroundColor Cyan
    $body = [System.IO.File]::ReadAllBytes((Join-Path $root "samples\$name.json"))
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Method Post -Uri "http://localhost:$port/webhook/jml/$name" `
            -Headers @{ 'X-JML-Token' = $envVars['JML_WEBHOOK_TOKEN'] } `
            -ContentType 'application/json; charset=utf-8' -Body $body
        Write-Host "HTTP $($r.StatusCode)"; Write-Host ([System.Text.Encoding]::UTF8.GetString($r.RawContentStream.ToArray()))
    } catch {
        $resp = $_.Exception.Response
        if ($resp) {
            Write-Host "HTTP $([int]$resp.StatusCode)"; Write-Host $_.ErrorDetails.Message
        } else { throw }
    }
}

if ($Step -eq 'all') { 'joiner', 'mover', 'leaver' | ForEach-Object { Invoke-JmlStep $_; Start-Sleep 2 } }
else { Invoke-JmlStep $Step }
