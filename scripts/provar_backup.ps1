param(
    [ValidatePattern('^[0-9]{8}T[0-9]{12}Z$')]
    [string]$IdBackup
)

$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    if (-not $IdBackup) {
        $output = docker compose exec -T app python manage.py backup
        if ($LASTEXITCODE -ne 0) { throw 'Falha ao gerar a copia.' }
        $IdBackup = ($output | Select-Object -Last 1)
        if ($IdBackup -cnotmatch '^[0-9]{8}T[0-9]{12}Z$') { throw 'ID de copia ausente ou invalido.' }
    }
    $result = docker compose exec -T app python manage.py restaurar $IdBackup --prova
    if ($LASTEXITCODE -ne 0) { throw 'Falha na restauracao isolada.' }
    $time = [DateTimeOffset]::UtcNow
    $report = "docs/prova-backup-$IdBackup-$($time.ToString('yyyyMMddTHHmmssfffZ')).txt"
    @("Prova de restauracao em banco e pasta novos em $($time.ToString('o'))", $result) |
        Out-File -FilePath $report -Encoding utf8 -NoClobber
    Write-Output $result
    Write-Output "Registro salvo em $report"
} finally {
    Pop-Location
}
