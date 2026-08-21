#Requires -Version 5.1
<#
.SYNOPSIS
  Run one Jarvis autonomous evolution cycle (Grok + smoke + rollback).
#>
param(
    [switch]$NoCursor,
    [switch]$Status,
    [switch]$Pause,
    [switch]$Resume
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    Write-Host "ERROR: missing $Python"
    exit 2
}
Set-Location -LiteralPath $Root
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUNBUFFERED = "1"

if ($Status) {
    & $Python -m jarvis.evolve --status
    exit $LASTEXITCODE
}
if ($Pause) {
    & $Python -m jarvis.evolve --pause
    exit $LASTEXITCODE
}
if ($Resume) {
    & $Python -m jarvis.evolve --resume
    exit $LASTEXITCODE
}

$args = @("-m", "jarvis.evolve")
if ($NoCursor) { $args += "--no-cursor" }
& $Python @args
exit $LASTEXITCODE
