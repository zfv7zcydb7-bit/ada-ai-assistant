#Requires -Version 5.1
<#
.SYNOPSIS
  公司機（Zscaler）準備 Ada：檢查 Copilot CLI、提示 Zscaler 憑證、寫入 company.env 範本。
#>
$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot

Write-Host "=== Ada 2.2 公司機檢查 ==="

$copilot = Get-Command copilot -ErrorAction SilentlyContinue
if ($copilot) {
    Write-Host "Copilot CLI: $($copilot.Source)"
} else {
    Write-Host "未找到 copilot。請用已批准嘅 Node 安裝："
    Write-Host "  npm install -g @github/copilot"
    Write-Host "然後執行: copilot login"
}

$ca = $env:JARVIS_ZSCALER_CA
if (-not $ca) { $ca = $env:SSL_CERT_FILE }
if (-not $ca) { $ca = $env:NODE_EXTRA_CA_CERTS }
if ($ca -and (Test-Path -LiteralPath $ca)) {
    Write-Host "Zscaler CA: $ca"
} else {
    Write-Host "未設 Zscaler 根憑證。"
    Write-Host "1. 由公司憑證庫匯出 Zscaler Root CA 做 PEM（例如 D:\Ada AI Assistant\certs\zscaler-root.pem）"
    Write-Host "2. 設環境變數 JARVIS_ZSCALER_CA 同 NODE_EXTRA_CA_CERTS 指去嗰個檔"
}

$envOut = Join-Path $Root "company.env.example"
@(
    "# 公司機用 Copilot CLI 做大腦（xAI / Grok 多數被 Zscaler 擋）",
    "JARVIS_PROVIDER=copilot",
    "JARVIS_COPILOT_MODEL=auto",
    "# 匯出 Zscaler Root CA 之後填呢度",
    "# JARVIS_ZSCALER_CA=D:\\Ada AI Assistant\\certs\\zscaler-root.pem",
    "# NODE_EXTRA_CA_CERTS=D:\\Ada AI Assistant\\certs\\zscaler-root.pem",
    "# SSL_CERT_FILE=D:\\Ada AI Assistant\\certs\\zscaler-root.pem",
    "# REQUESTS_CA_BUNDLE=D:\\Ada AI Assistant\\certs\\zscaler-root.pem",
    "# 若公司用明確代理先填",
    "# HTTPS_PROXY=http://127.0.0.1:9000",
    "# Copilot 登入：copilot login   或設 COPILOT_GITHUB_TOKEN",
    "# COPILOT_GITHUB_TOKEN=",
    "JARVIS_MEMORY_DIR=D:\\Ada AI Assistant"
) | Set-Content -LiteralPath $envOut -Encoding UTF8

Write-Host "已寫 $envOut"
Write-Host "家用繼續 JARVIS_PROVIDER=grokcli；公司機複製上面變數入 .env，再 .\scripts\start_jarvis.ps1"
Write-Host "語音可講：換腦 copilot / 公司電腦"
