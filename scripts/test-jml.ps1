# Runs a complete joiner -> mover -> leaver cycle with the sample payloads.
# Requests are signed like a real HR system would sign them (HMAC-SHA256 over
# "<timestamp>.<path>.<body>") and sent over TLS to the webhook gateway. The
# gateway certificate is pinned (copied from the container), not ignored.
# Usage: powershell -ExecutionPolicy Bypass -File scripts/test-jml.ps1 [-Step joiner|mover|leaver|all] [-Payload file.json]
param(
    [ValidateSet('joiner', 'mover', 'leaver', 'all')][string]$Step = 'all',
    [string]$Payload
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$envVars = @{}
Get-Content (Join-Path $root '.env') | Where-Object { $_ -match '^([A-Z0-9_]+)=(.*)$' } | ForEach-Object { $envVars[$Matches[1]] = $Matches[2] }
$port = if ($envVars['WEBHOOK_HOST_PORT']) { $envVars['WEBHOOK_HOST_PORT'] } else { '8443' }
$secret = $envVars['JML_HMAC_SECRET']
if (-not $secret) { throw 'JML_HMAC_SECRET missing in .env' }

# Pin the lab certificate: curl only trusts exactly this certificate
$certDir = Join-Path $root 'certs'
New-Item -ItemType Directory -Force $certDir | Out-Null
$cert = Join-Path $certDir 'webhook-gateway.crt'
Push-Location $root
try { docker compose exec -T webhook-gateway cat /etc/nginx/certs/lab.crt | Set-Content -Encoding ascii $cert }
finally { Pop-Location }

function Invoke-JmlStep([string]$name, [string]$file) {
    if (-not $file) { $file = Join-Path $root "samples\$name.json" }
    $path = "/webhook/jml/$name"
    $body = [System.IO.File]::ReadAllBytes((Resolve-Path $file))
    $ts = [string][DateTimeOffset]::UtcNow.ToUnixTimeSeconds()

    # HMAC-SHA256 over the exact bytes that are sent
    $hmac = New-Object System.Security.Cryptography.HMACSHA256 (, [System.Text.Encoding]::UTF8.GetBytes($secret))
    $prefix = [System.Text.Encoding]::UTF8.GetBytes("$ts.$path.")
    $hash = $hmac.ComputeHash([byte[]]($prefix + $body))
    $sig = -join ($hash | ForEach-Object { $_.ToString('x2') })

    Write-Host "== $name" -ForegroundColor Cyan
    # curl.exe ships with Windows 10/11; --cacert = trust only the pinned lab certificate
    & curl.exe -sS --cacert $cert -w "`nHTTP %{http_code}`n`n" -X POST "https://localhost:$port$path" `
        -H 'Content-Type: application/json; charset=utf-8' `
        -H "X-JML-Timestamp: $ts" -H "X-JML-Signature: v1=$sig" `
        --data-binary "@$((Resolve-Path $file).Path)"
}

if ($Step -eq 'all') { 'joiner', 'mover', 'leaver' | ForEach-Object { Invoke-JmlStep $_; Start-Sleep 2 } }
else { Invoke-JmlStep $Step $Payload }
