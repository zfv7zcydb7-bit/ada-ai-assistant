#Requires -Version 5.1
<#
.SYNOPSIS
  Remove Jarvis logon autostart (task and/or Startup shortcut).
#>
param(
    [string]$TaskName = "AdaAIAssistant"
)

$ErrorActionPreference = "Continue"
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName "JarvisAssistant" -Confirm:$false -ErrorAction SilentlyContinue

$startup = [Environment]::GetFolderPath("Startup")
foreach ($name in @("Ada AI Assistant.lnk", "JarvisAssistant.lnk")) {
    $lnkPath = Join-Path $startup $name
    if (Test-Path -LiteralPath $lnkPath) {
        Remove-Item -LiteralPath $lnkPath -Force
        Write-Host "Removed Startup shortcut: $lnkPath"
    }
}

if (-not (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue)) {
    Write-Host "Autostart cleared (task '$TaskName' absent)."
    exit 0
}
Write-Host "Warning: task '$TaskName' may still exist."
exit 1
