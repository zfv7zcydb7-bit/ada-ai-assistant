#Requires -Version 5.1
<#
.SYNOPSIS
  One-time Gmail / Calendar OAuth for Jarvis. Always uses the project venv.
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    Write-Host "ERROR: missing $Python"
    exit 2
}
Set-Location -LiteralPath $Root
& $Python -m jarvis.google_brief --login
exit $LASTEXITCODE
