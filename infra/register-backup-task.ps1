param(
    [Parameter(Mandatory=$true)][string]$Python,
    [ValidateSet('dev','demo')][string]$Environment = 'dev',
    [ValidatePattern('^\d{2}:\d{2}$')][string]$At = '02:00'
)
$ErrorActionPreference = 'Stop'
$resolvedPython = (Resolve-Path -LiteralPath $Python).Path
$runner = Join-Path $PSScriptRoot 'run-backup.ps1'
$taskName = "SmartGED-$Environment-verified-backup"
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    throw 'Task already exists. Review it manually; this script never replaces an existing task.'
}
$stateDirectory = Join-Path $env:LOCALAPPDATA "SmartGED\infrastructure-v1\$Environment"
if (-not (Test-Path -LiteralPath (Join-Path $stateDirectory 'config.json'))) { throw 'Prepare the environment first' }
$arguments = '-NoProfile -NonInteractive -File "{0}" -Python "{1}" -Environment {2}' -f $runner,$resolvedPython,$Environment
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Daily -At ([DateTime]::ParseExact($At,'HH:mm',$null))
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 4)
$identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal | Out-Null
[ordered]@{task=$taskName; local_time=$At; timezone=(Get-TimeZone).Id;
    identity=$identity; requires_logged_on_user=$true; overlapping_runs='IgnoreNew'} |
    ConvertTo-Json | Set-Content -LiteralPath (Join-Path $stateDirectory 'schedule.json') -Encoding UTF8
Write-Output "Registered $taskName; runs in the current user's logged-on session. Monitor last-scheduled-backup.json."
