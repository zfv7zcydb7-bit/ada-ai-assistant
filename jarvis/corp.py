"""公司電腦／Zscaler 環境：TLS 憑證、代理、Copilot 診斷。"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from . import config


def zscaler_ca_path() -> Path | None:
    raw = (
        os.environ.get("JARVIS_ZSCALER_CA")
        or os.environ.get("SSL_CERT_FILE")
        or os.environ.get("NODE_EXTRA_CA_CERTS")
        or os.environ.get("REQUESTS_CA_BUNDLE")
        or ""
    ).strip()
    if not raw:
        return None
    p = Path(raw)
    return p if p.exists() else None


def apply_corp_tls() -> None:
    """Node（Copilot CLI）同 Python HTTPS 都要睇到 Zscaler 根憑證。"""
    ca = zscaler_ca_path()
    if ca is None:
        return
    path = str(ca)
    os.environ.setdefault("SSL_CERT_FILE", path)
    os.environ.setdefault("REQUESTS_CA_BUNDLE", path)
    os.environ.setdefault("CURL_CA_BUNDLE", path)
    os.environ.setdefault("NODE_EXTRA_CA_CERTS", path)
    os.environ.setdefault("NODE_OPTIONS", os.environ.get("NODE_OPTIONS", "") or "")


def copilot_ready() -> tuple[bool, str]:
    from .copilot_cli import copilot_bin

    exe = copilot_bin()
    if not exe:
        return False, "未安裝 GitHub Copilot CLI"
    token = (
        os.environ.get("COPILOT_GITHUB_TOKEN")
        or os.environ.get("GH_TOKEN")
        or os.environ.get("GITHUB_TOKEN")
        or ""
    ).strip()
    gh = shutil.which("gh")
    if token or gh:
        return True, exe
    return True, exe + "（未見到 token；第一次要 copilot login）"


def cursor_ready() -> tuple[bool, str]:
    from .cursor_cli import cursor_argv, logged_in

    argv = cursor_argv()
    if not argv:
        return False, "未安裝 Cursor Agent CLI（PATH 上嘅 agent.exe 係 Grok，唔好用）"
    if logged_in():
        return True, argv[-1]
    return True, argv[-1] + "（未登入；要行 Cursor Agent login 或設 CURSOR_API_KEY）"


def diagnose() -> str:
    """粵語講公司機搬遷檢查結果。"""
    apply_corp_tls()
    bits: list[str] = []
    ca = zscaler_ca_path()
    bits.append("Zscaler 憑證已設。" if ca else "未設 Zscaler 根憑證。公司機請匯出 Zscaler Root CA，設 JARVIS_ZSCALER_CA。")
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or os.environ.get("HTTP_PROXY") or ""
    bits.append("已有 HTTPS 代理。" if proxy else "未設 HTTPS_PROXY。多數 Zscaler 透明攔截唔使代理。")
    ok_c, detail_c = cursor_ready()
    bits.append(f"Cursor CLI：{detail_c}。" if ok_c else "未裝 Cursor Agent CLI。")
    ok, detail = copilot_ready()
    bits.append(f"Copilot CLI：{detail}。" if ok else "未裝 Copilot CLI。")
    grok = shutil.which("grok")
    bits.append("本機仲有 Grok CLI。" if grok else "呢部機冇 Grok CLI，公司網通常亦會擋 xAI。")
    provider = str(getattr(config, "BRAIN_PROVIDER", "") or "")
    bits.append(f"而家大腦係 {provider or '未設'}。公司機建議換腦 cursor 或 copilot。")
    return " ".join(bits)
