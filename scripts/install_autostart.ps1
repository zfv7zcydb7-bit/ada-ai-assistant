#Requires -Version 5.1
<#
.SYNOPSIS
  Register Ada AI Assistant to start at user logon.
#>
param(
    [string]$TaskName = "AdaAIAssistant",
    [switch]$StartupFolderOnly
)

$ErrorActionPreference = "Stop"
$StartScript = Join-Path $PSScriptRoot "start_jarvis.ps1"

if (-not (Test-Path -LiteralPath $StartScript)) {
    Write-Error "Missing $StartScript"
    exit 2
}

$ps = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$arg = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$StartScript`""

function Install-StartupShortcut {
    $startup = [Environment]::GetFolderPath("Startup")
    $old = Join-Path $startup "JarvisAssistant.lnk"
    if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Force }
    $lnkPath = Join-Path $startup "Ada AI Assistant.lnk"
    $w = New-Object -ComObject WScript.Shell
    $sc = $w.CreateShortcut($lnkPath)
    $sc.TargetPath = $ps
    $sc.Arguments = $arg
    $sc.WorkingDirectory = Split-Path -Parent $PSScriptRoot
    $sc.WindowStyle = 7
    $sc.Description = "Ada AI Assistant"
    $sc.Save()
    Write-Host "Installed Startup shortcut: $lnkPath"
    return $lnkPath
}

if (-not $StartupFolderOnly) {
    try {
        $action = New-ScheduledTaskAction -Execute $ps -Argument $arg
        $trigger = New-ScheduledTaskTrigger -AtLogOn
        $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero)

        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
        Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings | Out-Null
        Write-Host "Registered scheduled task '$TaskName' (At log on, current user, interactive)."
        Write-Host "Test now: Start-ScheduledTask -TaskName $TaskName"
        exit 0
    } catch {
        Write-Host "Task Scheduler denied ($($_.Exception.Message)); falling back to Startup folder."
    }
}

Install-StartupShortcut | Out-Null
Write-Host "Or run now: powershell -File `"$StartScript`""
exit 0
