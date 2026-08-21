#Requires -Version 5.1
<#
.SYNOPSIS
  把而家呢個 Ada 版本備份去 D:\Ada AI Assistant\backups\
#>
param(
    [string]$Label = "Ada-2.3"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Stamp = Get-Date -Format "yyyyMMdd-HHmm"
$DestRoot = "D:\Ada AI Assistant\backups"
$Dest = Join-Path $DestRoot ("{0}-{1}" -f $Label, $Stamp)

New-Item -ItemType Directory -Force -Path $Dest | Out-Null

$excludeDir = @(".venv", "models", "__pycache__", ".git", ".pytest_cache")
$excludeFile = @(".env", "jarvis_crash.log")
$nativeSkills = @("template", "jarvis-invoice")

function Copy-Tree([string]$From, [string]$To) {
    New-Item -ItemType Directory -Force -Path $To | Out-Null
    Get-ChildItem -LiteralPath $From -Force | ForEach-Object {
        if ($_.PSIsContainer) {
            if ($excludeDir -contains $_.Name) { return }
            $parentLeaf = Split-Path -Leaf $_.Parent.FullName
            if ($_.Name -eq "skills" -and $parentLeaf -eq ".cursor") {
                $skillDest = Join-Path $To $_.Name
                New-Item -ItemType Directory -Force -Path $skillDest | Out-Null
                foreach ($keep in $nativeSkills) {
                    $src = Join-Path $_.FullName $keep
                    if (Test-Path -LiteralPath $src) {
                        Copy-Tree $src (Join-Path $skillDest $keep)
                    }
                }
                return
            }
            Copy-Tree $_.FullName (Join-Path $To $_.Name)
            return
        }
        if ($excludeFile -contains $_.Name) { return }
        if ($_.Extension -in @(".pyc", ".mp3", ".wav")) { return }
        Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $To $_.Name) -Force
    }
}

Copy-Tree $Root $Dest

$ver = "2.3.0"
$verFile = Join-Path $Root "VERSION"
if (Test-Path -LiteralPath $verFile) {
    $ver = (Get-Content -LiteralPath $verFile -Raw).Trim()
}

$manifest = [ordered]@{
    label       = $Label
    version     = $ver
    backed_up   = (Get-Date -Format "yyyy-MM-dd HH:mm:ss")
    source      = $Root
    destination = $Dest
    excluded    = @{ dirs = $excludeDir; files = $excludeFile; cursor_skills_keep = $nativeSkills }
    note        = "Restore: copy back over the Jarvis repo. Do not copy .env from backup (none included). AAS bulk skills not in this body pack (keep template + jarvis-invoice). On company PC use Copilot CLI — see scripts/setup_company_pc.ps1"
}
$manifestPath = Join-Path $Dest "MANIFEST.json"
$manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $manifestPath -Encoding UTF8
Copy-Item -LiteralPath $manifestPath -Destination (Join-Path $DestRoot "Ada-2.3-latest.json") -Force
Set-Content -LiteralPath (Join-Path $DestRoot "Ada-2.3-LATEST.txt") -Value $Dest -Encoding UTF8
Copy-Item -LiteralPath $manifestPath -Destination (Join-Path $DestRoot "Ada-latest.json") -Force
Set-Content -LiteralPath (Join-Path $DestRoot "Ada-LATEST.txt") -Value $Dest -Encoding UTF8

Write-Host "Ada $ver 已備份去 $Dest"
