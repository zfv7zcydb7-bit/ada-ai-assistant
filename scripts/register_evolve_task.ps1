#Requires -Version 5.1
<#
.SYNOPSIS
  Register a daily Windows Scheduled Task for Jarvis autonomous evolution (03:30).
#>
param(
    [string]$TaskName = "JarvisEvolve",
    [string]$Time = "03:30",
    [switch]$Unregister
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Script = Join-Path $Root "scripts\evolve_once.ps1"

if ($Unregister) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed task $TaskName"
    exit 0
}

if (-not (Test-Path -LiteralPath $Script)) {
    throw "Missing $Script"
}

$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$Script`" -NoCursor" -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Write-Host "Registered daily task '$TaskName' at $Time"
Write-Host "Manual run: powershell -File `"$Script`""
