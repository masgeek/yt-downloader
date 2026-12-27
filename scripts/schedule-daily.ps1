# Registers (or updates) a daily Windows task that downloads the newest videos of the allowed channels.
param(
    [datetime]$At = '19:00',
    [string]$TaskName = 'ytd-latest',
    [string]$Arguments = '--latest 5 -j 1 --pause 120'
)
$ErrorActionPreference = 'Stop'

$project = Split-Path $PSScriptRoot
# pythonw.exe opens no console window.
$python = Join-Path $project '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $python)) { throw "Run 'poetry install' first: $python is missing" }

$action = New-ScheduledTaskAction -Execute $python -Argument "-m yt_downloader $Arguments" -WorkingDirectory $project
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 8)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description 'Downloads the newest videos of the allowed channels' -Force | Out-Null
Get-ScheduledTaskInfo $TaskName | Select-Object TaskName, NextRunTime
