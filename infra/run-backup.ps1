param(
    [Parameter(Mandatory=$true)][string]$Python,
    [ValidateSet('dev','demo')][string]$Environment = 'dev'
)
$ErrorActionPreference = 'Stop'
$stateDirectory = Join-Path $env:LOCALAPPDATA "SmartGED\infrastructure-v1\$Environment"
$stateFile = Join-Path $stateDirectory 'last-scheduled-backup.json'
$started = [DateTime]::UtcNow.ToString('o')
try {
    $output = & $Python -B (Join-Path $PSScriptRoot 'infrastructure.py') backup --environment $Environment 2>&1
    $code = $LASTEXITCODE
    [ordered]@{ started_utc=$started; finished_utc=[DateTime]::UtcNow.ToString('o');
        exit_code=$code; success=($code -eq 0); result=($output -join [Environment]::NewLine) } |
        ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $stateFile -Encoding UTF8
    if ($code -ne 0) { Write-Error "SmartGED backup failed. Review private backup status: $stateFile" }
    exit $code
} catch {
    [ordered]@{ started_utc=$started; finished_utc=[DateTime]::UtcNow.ToString('o');
        exit_code=1; success=$false; error='Backup invocation failed; inspect tooling and Docker availability' } |
        ConvertTo-Json | Set-Content -LiteralPath $stateFile -Encoding UTF8
    Write-Error 'SmartGED scheduled backup failed'
    exit 1
}
