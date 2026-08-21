"""打一份拎返屋企嘅 Ada 源碼 zip：冇 .env、模型、venv、公司記憶。"""

from __future__ import annotations

import json
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIR = {
    ".venv",
    "models",
    "__pycache__",
    ".git",
    ".pytest_cache",
    ".cursor-compile-cache",
}
EXCLUDE_FILE = {
    ".env",
    "jarvis_crash.log",
    "jarvis-inbox.md",
    "jarvis-evolve.md",
    "MANIFEST.json",
}
EXCLUDE_EXT = {".pyc", ".mp3", ".wav", ".pt", ".bin", ".onnx"}


def _keep(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    for part in rel.parts:
        if part in EXCLUDE_DIR:
            return False
    if path.name in EXCLUDE_FILE:
        return False
    if path.suffix.lower() in EXCLUDE_EXT:
        return False
    return True


def main() -> None:
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    ver = (ROOT / "VERSION").read_text(encoding="utf-8").strip() or "2.3.0"
    folder = f"Ada-2.3-{stamp}"
    name = f"{folder}.zip"
    dests = [
        Path.home() / "Downloads" / name,
        Path.home() / name,
    ]
    files = [p for p in ROOT.rglob("*") if p.is_file() and _keep(p)]
    manifest = {
        "label": "Ada-2.3",
        "version": ver,
        "packed": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": str(ROOT),
        "included_files": len(files),
        "excluded": {"dirs": sorted(EXCLUDE_DIR), "files": sorted(EXCLUDE_FILE)},
        "note": (
            "Home restore: overlay jarvis/, scripts/, .cursor/ onto the home Ada repo. "
            "Do not overwrite home .env (keep JARVIS_PROVIDER=grokcli). "
            "Company project memory is not included."
        ),
    }
    payload = json.dumps(manifest, ensure_ascii=False, indent=2)
    written = 0
    for dest in dests:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for path in files:
                rel = path.relative_to(ROOT).as_posix()
                zf.write(path, f"{folder}/{rel}")
            zf.writestr(f"{folder}/MANIFEST.json", payload + "\n")
        written = dest.stat().st_size
        print(f"wrote {dest} ({written} bytes, {len(files)} files)")
    (ROOT / "MANIFEST.json").write_text(payload + "\n", encoding="utf-8")
    print(f"Ada {ver} packed as {name}")


if __name__ == "__main__":
    main()
