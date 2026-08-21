#Requires -Version 5.1
<#
.SYNOPSIS
  Start Jarvis (single-instance). Use -Restart to replace a running instance.
#>
param(
    [switch]$Restart,
    [switch]$NoOrb,
    [switch]$Mute
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    $Python = Join-Path $env:USERPROFILE "Ada AI Assistant\.venv\Scripts\python.exe"
}
$Port = 47291
$StateDir = Join-Path $env:LOCALAPPDATA "Jarvis"
$PidFile = Join-Path $StateDir "jarvis.pid"
$LogFile = Join-Path $StateDir "startup.log"

function Write-Log([string]$Message) {
    $line = "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8
    Write-Host $line
}

function Test-JarvisRunning {
    $conns = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    if ($conns.Count -gt 0) { return $true }
    if (Test-Path -LiteralPath $PidFile) {
        $raw = (Get-Content -LiteralPath $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
        $procId = 0
        [void][int]::TryParse("$raw", [ref]$procId)
        if ($procId -gt 0 -and (Get-Process -Id $procId -ErrorAction SilentlyContinue)) {
            return $true
        }
    }
    return $false
}

function Stop-JarvisInstance {
    $ids = New-Object System.Collections.Generic.HashSet[int]
    foreach ($c in @(Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue)) {
        if ($c.OwningProcess -gt 0) { [void]$ids.Add([int]$c.OwningProcess) }
    }
    if (Test-Path -LiteralPath $PidFile) {
        $raw = (Get-Content -LiteralPath $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
        $procId = 0
        if ([int]::TryParse("$raw", [ref]$procId) -and $procId -gt 0) {
            [void]$ids.Add($procId)
        }
    }
    # Also catch leftover jarvis.main processes
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match 'jarvis\.main' } |
        ForEach-Object { [void]$ids.Add([int]$_.ProcessId) }

    # Headless grok / copilot leftover from a stuck think
    Get-CimInstance Win32_Process -Filter "Name='grok.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match 'output-format' } |
        ForEach-Object { [void]$ids.Add([int]$_.ProcessId) }
    Get-CimInstance Win32_Process -Filter "Name='node.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match '@github[\\/]copilot' -and $_.CommandLine -match ' --prompt | -p ' } |
        ForEach-Object { [void]$ids.Add([int]$_.ProcessId) }

    foreach ($procId in $ids) {
        Write-Log "Stopping PID $procId"
        Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 1.2
    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
}

New-Item -ItemType Directory -Force -Path $StateDir | Out-Null

if (-not (Test-Path -LiteralPath $Python)) {
    Write-Log "ERROR: venv python missing: $Python"
    exit 2
}

Remove-Item Env:JARVIS_MODEL -ErrorAction SilentlyContinue
Remove-Item Env:JARVIS_PROVIDER -ErrorAction SilentlyContinue
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUNBUFFERED = "1"

# pip CUDA 12 wheels（cublas／cudnn）要喺 PATH 先畀 Whisper GPU 用到
$nvidiaRoot = Join-Path $Root ".venv\Lib\site-packages\nvidia"
if (Test-Path -LiteralPath $nvidiaRoot) {
    $cudaBins = @(
        Get-ChildItem -LiteralPath $nvidiaRoot -Directory -ErrorAction SilentlyContinue |
            ForEach-Object { Join-Path $_.FullName "bin" } |
            Where-Object { Test-Path -LiteralPath $_ }
    )
    if ($cudaBins.Count -gt 0) {
        $env:PATH = ($cudaBins -join ";") + ";" + $env:PATH
        Write-Log ("CUDA DLL path: " + ($cudaBins -join "; "))
    }
}

if (Test-JarvisRunning) {
    if (-not $Restart) {
        Write-Log "Ada already running on port $Port — skip start"
        exit 0
    }
    Stop-JarvisInstance
}

$argList = @("-m", "jarvis.main")
if ($NoOrb) { $argList += "--no-orb" }
if ($Mute) { $argList += "--mute" }

Write-Log "Starting: $Python $($argList -join ' ')"
Set-Location -LiteralPath $Root
$proc = Start-Process -FilePath $Python -ArgumentList $argList -WorkingDirectory $Root -WindowStyle Normal -PassThru
Write-Log "Started PID $($proc.Id)"
exit 0
