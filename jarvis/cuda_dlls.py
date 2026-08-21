"""讓 pip 裝嘅 CUDA 12 DLL 對 CTranslate2 / faster-whisper 可見（Windows）。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_APPLIED = False


def nvidia_bin_dirs() -> list[Path]:
    roots: list[Path] = []
    try:
        import site

        for p in site.getsitepackages():
            roots.append(Path(p) / "nvidia")
    except Exception:
        pass
    roots.append(Path(sys.prefix) / "Lib" / "site-packages" / "nvidia")
    dirs: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for bin_dir in sorted(root.glob("*/bin")):
            if not bin_dir.is_dir():
                continue
            key = str(bin_dir.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            dirs.append(bin_dir)
    return dirs


def ensure_cuda_dlls() -> list[Path]:
    """前置 PATH、add_dll_directory，並預載入 cuBLAS／cuDNN。"""
    global _APPLIED
    dirs = nvidia_bin_dirs()
    if not dirs:
        return dirs
    extra = os.pathsep.join(str(d) for d in dirs)
    path = os.environ.get("PATH", "")
    if extra and extra not in path:
        os.environ["PATH"] = extra + os.pathsep + path
    if os.name == "nt" and hasattr(os, "add_dll_directory"):
        for d in dirs:
            try:
                os.add_dll_directory(str(d))
            except OSError:
                pass
    if os.name == "nt":
        import ctypes

        by_name: dict[str, Path] = {}
        for d in dirs:
            for dll in d.glob("*.dll"):
                by_name.setdefault(dll.name.lower(), dll)
        for name in (
            "cudart64_12.dll",
            "cublasLt64_12.dll",
            "cublas64_12.dll",
            "nvrtc64_120_0.dll",
            "cudnn64_9.dll",
            "cudnn_ops64_9.dll",
            "cudnn_cnn64_9.dll",
        ):
            p = by_name.get(name.lower())
            if not p:
                continue
            try:
                ctypes.WinDLL(str(p))
            except OSError:
                pass
    _APPLIED = True
    return dirs


def cublas_available() -> bool:
    ensure_cuda_dlls()
    if os.name != "nt":
        return True
    import ctypes

    for name in ("cublas64_12.dll", "cublas64_11.dll"):
        try:
            ctypes.WinDLL(name)
            return True
        except OSError:
            continue
    for d in nvidia_bin_dirs():
        for name in ("cublas64_12.dll", "cublas64_11.dll"):
            p = d / name
            if not p.exists():
                continue
            try:
                ctypes.WinDLL(str(p))
                return True
            except OSError:
                continue
    return False
