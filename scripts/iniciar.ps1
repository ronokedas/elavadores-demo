param([string]$Endereco = "")
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
function New-LocalSecret {
    $data = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($data)
    $rng.Dispose()
    return [Convert]::ToBase64String($data).TrimEnd('=').Replace('+','-').Replace('/','_')
}
if (-not (Test-Path .env)) {
    if (!$Endereco) {
        $Endereco = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq "Up" } | ForEach-Object { $_.IPv4Address.IPAddress } | Where-Object { $_ -match '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)' } | Select-Object -First 1
        if (!$Endereco) { $Endereco = '127.0.0.1' }
    }
    if ($Endereco -notmatch '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.|127\.0\.0\.)' -or ![Net.IPAddress]::TryParse($Endereco,[ref]$null)) { throw 'Use um IP de rede privada.' }
    $occupied = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port
    $ports = 8190..8290 | Where-Object { $_ -notin $occupied } | Select-Object -First 2
    if ($ports.Count -lt 2) { throw "Faltam duas portas livres" }
    @"
POSTGRES_USER=elevadores
POSTGRES_DB=elevadores
POSTGRES_PASSWORD=$(New-LocalSecret)
SECRET_KEY=$(New-LocalSecret)
APP_PORT=$($ports[0])
LAN_IP=$Endereco
LAN_PORT=$($ports[1])
PRESENTER_EMAIL=apresentador@4dtech.local
PRESENTER_PASSWORD=$(New-LocalSecret)
"@ | Set-Content .env -Encoding ascii
}
if (!$env:PREPARAR) { docker compose up -d --build --wait }
