# Erzeugt .env aus .env.example und ersetzt alle CHANGE_ME durch zufaellige Secrets.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root '.env'
if (Test-Path $envFile) { Write-Host ".env existiert bereits - nichts geaendert."; exit 0 }

function New-Secret([int]$len = 32) {
    # Alphanumerisch + Sonderzeichen-Pool, der Samba-Komplexitaet erfuellt und shell-/yaml-sicher ist
    $chars = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'.ToCharArray()
    $bytes = New-Object byte[] $len
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $s = -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
    return "Aa1-$s"   # garantiert Gross/Klein/Ziffer/Sonderzeichen
}

$lines = Get-Content (Join-Path $root '.env.example') | ForEach-Object {
    if ($_ -match '^([A-Z0-9_]+)=CHANGE_ME$') { "$($Matches[1])=$(New-Secret)" } else { $_ }
}
# UTF-8 ohne BOM, LF - damit Docker Compose die Datei sauber liest
[System.IO.File]::WriteAllText($envFile, (($lines -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding $false))
Write-Host ".env erzeugt. Zugangsdaten stehen in $envFile (nicht committen!)."
