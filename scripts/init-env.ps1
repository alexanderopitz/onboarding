# Creates .env from .env.example and replaces every CHANGE_ME with a random secret.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root '.env'
if (Test-Path $envFile) { Write-Host ".env already exists - nothing changed."; exit 0 }

function New-Secret([int]$len = 32) {
    # Alphanumeric pool that is shell- and YAML-safe
    $chars = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'.ToCharArray()
    $bytes = New-Object byte[] $len
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $s = -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
    return "Aa1-$s"   # guarantees upper/lower/digit/special (Samba complexity rules)
}

$lines = Get-Content (Join-Path $root '.env.example') | ForEach-Object {
    if ($_ -match '^([A-Z0-9_]+)=CHANGE_ME$') { "$($Matches[1])=$(New-Secret)" } else { $_ }
}
# UTF-8 without BOM, LF line endings - so Docker Compose reads it cleanly
[System.IO.File]::WriteAllText($envFile, (($lines -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding $false))
Write-Host ".env created. Credentials are in $envFile (never commit it!)."
