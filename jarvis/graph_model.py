"""由 D:\\Jarvis vault + 本機硬體組知識圖譜（給 Ada HUD）。"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

from . import config

WIKI_RE = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
KIND_BY_DIR = {
    "people": "wiki",
    "projects": "suites",
    "prefs": "notes",
    "hardware": "hardware",
    "crm": "concepts",
    "topics": "cosmos",
}
SKIP_MD_FOLDERS = {"hardware", "topics"}
SKIP_MD_STEMS = {
    "readme",
    "index",
    "cpu",
    "ram",
    "gpu",
    "ada",
    "grok cli",
    "grok",
    "copilot",
    "copilot cli",
}
SKIP_WIKI = {
    "ada",
    "memory",
    "vault",
    "brain vault",
    "工作",
    "技術",
    "其他",
    "家庭",
    "生活",
    "交易",
    "安全",
    "偏好",
    "專案",
    "宇宙",
}
MAX_GRAPH_TOPICS = 18
MAX_FACT_NODES = 6
MAX_PATH_NODES = 8


def _id(prefix: str, name: str) -> str:
    raw = re.sub(r"\s+", "", (name or "").strip())[:48] or "node"
    return f"{prefix}:{raw}"


def _hw_snapshot() -> dict:
    cpu = platform.processor() or platform.machine() or "CPU"
    ram_pct = 0.0
    ram_used = ram_total = 0.0
    try:
        import psutil

        vm = psutil.virtual_memory()
        ram_pct = float(vm.percent)
        ram_used = (vm.total - vm.available) / (1024**3)
        ram_total = vm.total / (1024**3)
        cpu_pct = float(psutil.cpu_percent(interval=0.15))
        cpu_n = psutil.cpu_count() or 0
    except Exception:
        cpu_pct = 0.0
        cpu_n = 0
    disks = []
    for letter in "CD":
        root = Path(f"{letter}:\\")
        if root.exists():
            du = shutil.disk_usage(root)
            disks.append(
                {
                    "id": letter,
                    "used_gb": du.used / (1024**3),
                    "total_gb": du.total / (1024**3),
                    "pct": 100.0 * du.used / max(1, du.total),
                }
            )
    gpu = {"name": "GPU", "util": None, "mem": ""}
    try:
        raw = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            timeout=4,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).decode("utf-8", errors="replace")
        line = raw.strip().splitlines()[0]
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 4:
            gpu = {
                "name": parts[0],
                "util": float(parts[1]),
                "mem": f"{parts[2]} / {parts[3]} MB",
            }
    except Exception:
        pass
    return {
        "cpu": cpu,
        "cpu_n": cpu_n,
        "cpu_pct": cpu_pct,
        "ram_pct": ram_pct,
        "ram_used": ram_used,
        "ram_total": ram_total,
        "disks": disks,
        "gpu": gpu,
    }


def _add(nodes: dict, nid: str, **kw) -> None:
    if nid not in nodes:
        nodes[nid] = {"id": nid, **kw}
    else:
        for k, v in kw.items():
            if k == "val":
                nodes[nid]["val"] = max(int(nodes[nid].get("val") or 1), int(v or 1))
            elif v and not nodes[nid].get(k):
                nodes[nid][k] = v


def build_graph() -> dict:
    from .brain_vault import BRAIN_DIR, ensure_brain

    ensure_brain()
    nodes: dict[str, dict] = {}
    links: list[dict] = []

    name = getattr(config, "ASSISTANT_STYLIZED", "A.D.A.")
    core = "super:ada"
    from .brain_switch import provider_label

    _add(
        nodes,
        core,
        label=name,
        type="super",
        group="router",
        val=28,
        meta=f"本機核心 · {provider_label()}",
    )

    brains = {
        "super:grok": (provider_label(), "router", f"底層大腦 · {provider_label()}"),
        "super:memory": ("Memory", "notes", str(config.MEMORY_DIR / "memory.md")),
        "super:cookie": ("Cookie／快取", "notes", str(Path(str(config.MEMORY_DIR)) / "cookies.json")),
        "super:vault": ("Brain vault", "wiki", str(BRAIN_DIR)),
        "super:google": ("Google", "tools", "Calendar + Gmail"),
        "super:tools": ("Local tools", "tools", "WhatsApp / 電話 / 發票"),
        "super:norton": ("Norton", "tools", "下載檔用 Norton 識別庫掃描"),
        "super:auto": ("自動化", "tools", "Gmail Check 等管家任務"),
        "super:cosmos": ("宇宙", "cosmos", "話題按分類合併，唔再一問一節點"),
    }
    for nid, (label, group, meta) in brains.items():
        _add(nodes, nid, label=label, type="super", group=group, val=16, meta=meta)
        links.append({"source": core, "target": nid, "kind": "core"})
    links.append({"source": "super:memory", "target": "super:cookie", "kind": "cache"})

    hw = _hw_snapshot()
    cpu_id = "hw:cpu"
    _add(
        nodes,
        cpu_id,
        label="CPU",
        type="super",
        group="hardware",
        val=20,
        meta=f"{hw['cpu'][:48]} · {hw['cpu_n']} 核 · {hw['cpu_pct']:.0f}%",
    )
    links.append({"source": core, "target": cpu_id, "kind": "hw"})
    ram_id = "hw:ram"
    _add(
        nodes,
        ram_id,
        label="RAM",
        type="super",
        group="hardware",
        val=18,
        meta=f"{hw['ram_used']:.1f} / {hw['ram_total']:.0f} GB · {hw['ram_pct']:.0f}%",
    )
    links.append({"source": core, "target": ram_id, "kind": "hw"})
    gpu_id = "hw:gpu"
    g = hw["gpu"]
    extra = f" · {g['util']:.0f}%" if g.get("util") is not None else ""
    mem = f" · {g['mem']}" if g.get("mem") else ""
    _add(
        nodes,
        gpu_id,
        label="GPU",
        type="super",
        group="hardware",
        val=20,
        meta=f"{g['name']}{extra}{mem}",
    )
    links.append({"source": core, "target": gpu_id, "kind": "hw"})
    for d in hw["disks"]:
        did = f"hw:disk-{d['id']}"
        _add(
            nodes,
            did,
            label=f"{d['id']}:",
            type="super",
            group="hardware",
            val=14 if d["id"] == "D" else 12,
            meta=f"{d['used_gb']:.0f} / {d['total_gb']:.0f} GB",
        )
        links.append({"source": core, "target": did, "kind": "hw"})
        if d["id"] == "D":
            links.append({"source": did, "target": "super:vault", "kind": "store"})
            links.append({"source": did, "target": "super:memory", "kind": "store"})
            links.append({"source": did, "target": "super:cookie", "kind": "store"})

    seen_titles: dict[str, str] = {}
    family_ids: list[str] = []
    for md in BRAIN_DIR.rglob("*.md"):
        if md.name.lower() in {"readme.md"}:
            continue
        rel = md.relative_to(BRAIN_DIR)
        folder = rel.parts[0] if len(rel.parts) > 1 else "notes"
        title = md.stem
        if folder in SKIP_MD_FOLDERS or title.lower() in SKIP_MD_STEMS:
            continue
        if folder == "people":
            try:
                from .brain_vault import canon_person

                title = canon_person(title)
            except Exception:
                pass
            if title != md.stem and _id("kg", title) in nodes:
                seen_titles[md.stem.lower()] = _id("kg", title)
                seen_titles[title.lower()] = _id("kg", title)
                continue
        nid = _id("kg", title)
        group = KIND_BY_DIR.get(folder, "files")
        try:
            body = md.read_text(encoding="utf-8")
        except OSError:
            body = ""
        preview = " ".join(
            ln.strip()
            for ln in body.splitlines()
            if ln.strip() and not ln.startswith("#")
        )[:160]
        _add(
            nodes,
            nid,
            label=title,
            type="wiki",
            group=group,
            val=8,
            meta=preview or str(rel),
            path=str(md),
        )
        seen_titles[title.lower()] = nid
        seen_titles[md.stem.lower()] = nid
        links.append({"source": "super:vault", "target": nid, "kind": "vault"})
        if folder == "people" and title in {"阿B", "我媽", "我爸"}:
            family_ids.append(nid)
        for m in WIKI_RE.finditer(body):
            target = m.group(1).strip()
            if not target or target.lower() in SKIP_WIKI:
                continue
            try:
                from .brain_vault import canon_person

                target = canon_person(target)
            except Exception:
                pass
            tid = seen_titles.get(target.lower()) or _id("kg", target)
            if tid not in nodes:
                continue
            if tid != nid:
                links.append({"source": nid, "target": tid, "kind": "wiki"})

    try:
        from .cosmos import catalog as cosmos_catalog

        cosmos_items = cosmos_catalog()[:MAX_GRAPH_TOPICS]
    except Exception:
        cosmos_items = []
    if cosmos_items:
        links.append({"source": "super:vault", "target": "super:cosmos", "kind": "vault"})
    for it in cosmos_items:
        title = str(it.get("label") or "").strip()
        if not title:
            continue
        cat = str(it.get("category") or "其他")
        hits = 1
        try:
            hits = max(1, int(it.get("hits") or 1))
        except (TypeError, ValueError):
            hits = 1
        nid = _id("kg", title)
        snippet = str(it.get("snippet") or "")[:160]
        _add(
            nodes,
            nid,
            label=title,
            type="wiki",
            group="cosmos",
            val=6 + min(22, hits * 2),
            meta=snippet or f"宇宙 · {cat}",
        )
        hub_id = _id("kg", f"宇宙{cat}")
        _add(
            nodes,
            hub_id,
            label=cat,
            type="wiki",
            group="cosmos",
            val=14,
            meta=f"宇宙分類 · {cat}",
        )
        links.append({"source": "super:cosmos", "target": hub_id, "kind": "cosmos"})
        links.append({"source": hub_id, "target": nid, "kind": "topic"})

    family_hub = _id("kg", "宇宙家庭")
    if family_ids:
        if family_hub not in nodes:
            _add(
                nodes,
                family_hub,
                label="家庭",
                type="wiki",
                group="cosmos",
                val=14,
                meta="宇宙分類 · 家庭",
            )
            links.append({"source": "super:cosmos", "target": family_hub, "kind": "cosmos"})
        for pid in family_ids:
            links.append({"source": family_hub, "target": pid, "kind": "family"})

    mem_file = Path(str(config.MEMORY_DIR)) / "memory.md"
    if mem_file.exists():
        try:
            facts = [
                ln[2:].strip()
                for ln in mem_file.read_text(encoding="utf-8").splitlines()
                if ln.startswith("- ")
            ]
        except OSError:
            facts = []
        if facts:
            _add(
                nodes,
                "note:memory-pack",
                label=f"冷記憶 {len(facts)} 條",
                type="note",
                group="notes",
                val=8,
                meta="；".join(facts[:4])[:160],
            )
            links.append({"source": "super:memory", "target": "note:memory-pack", "kind": "fact"})
        try:
            from .cookie import snapshot as cookie_snap

            jar = cookie_snap()
            n_ck = int(jar.get("count") or 0)
            if n_ck:
                _add(
                    nodes,
                    "note:cookie-pack",
                    label=f"Cookie {n_ck} 條",
                    type="note",
                    group="notes",
                    val=8,
                    meta="處理過嘅問題快取，同類走捷徑",
                )
                links.append({"source": "super:cookie", "target": "note:cookie-pack", "kind": "cache"})
                for i, it in enumerate((jar.get("items") or [])[:4]):
                    nid = f"note:ck-{i}"
                    q = str(it.get("q") or "")[:28]
                    _add(
                        nodes,
                        nid,
                        label=q or "cookie",
                        type="note",
                        group="notes",
                        val=4,
                        meta=str(it.get("recipe") or it.get("q") or "")[:160],
                    )
                    links.append({"source": "note:cookie-pack", "target": nid, "kind": "cache"})
        except Exception:
            pass
        for i, fact in enumerate(facts[:MAX_FACT_NODES]):
            nid = f"note:{i}"
            _add(nodes, nid, label=fact[:28], type="note", group="notes", val=4, meta=fact[:160])
            links.append({"source": "note:memory-pack", "target": nid, "kind": "fact"})

    try:
        from .memory import load_paths

        for i, item in enumerate(load_paths()[:MAX_PATH_NODES]):
            loc = str(item.get("path") or "")
            if not loc:
                continue
            nid = f"path:{i}"
            name = Path(loc).name or loc[:28]
            note = str(item.get("note") or "")
            _add(
                nodes,
                nid,
                label=name[:28],
                type="file",
                group="files",
                val=7,
                meta=(note + " · " if note else "") + loc,
                path=loc,
            )
            links.append({"source": "super:memory", "target": nid, "kind": "path"})
    except Exception:
        pass

    wa = Path(str(config.MEMORY_DIR)) / "whatsapp.md"
    if wa.exists():
        _add(
            nodes,
            "kg:whatsapp",
            label="WhatsApp",
            type="wiki",
            group="tools",
            val=8,
            meta="通訊渠道（聯絡人喺人物節點，唔掛 Local tools）",
        )
        links.append({"source": "super:tools", "target": "kg:whatsapp", "kind": "channel"})
        try:
            from .brain_vault import canon_person
        except Exception:
            canon_person = lambda n: n  # noqa: E731
        try:
            for ln in wa.read_text(encoding="utf-8").splitlines():
                ln = ln.strip()
                if not ln or ln.startswith("#"):
                    continue
                name = re.split(r"[\s,，]", ln.lstrip("-* ").strip())[0]
                if len(name) < 1:
                    continue
                person = canon_person(name)
                nid = seen_titles.get(person.lower()) or seen_titles.get(name.lower())
                if nid and nid in nodes:
                    family_hub = _id("kg", "宇宙家庭")
                    if family_hub in nodes:
                        links.append({"source": family_hub, "target": nid, "kind": "family"})
                    continue
        except OSError:
            pass

    try:
        from .skill_catalog import load as load_skills, workbook_path

        xlsx = workbook_path()
        if xlsx.exists():
            _add(
                nodes,
                "kg:pending-skills",
                label="待批准技能",
                type="wiki",
                group="files",
                val=10,
                meta=str(xlsx),
                path=str(xlsx),
            )
            links.append({"source": "super:auto", "target": "kg:pending-skills", "kind": "skills"})
        n_sk = 0
        for it in (load_skills().get("items") or []):
            if str(it.get("status") or "") != "installed":
                continue
            if n_sk >= 8:
                break
            name = str(it.get("name") or it.get("id") or "skill")
            nid = _id("kg", name)
            _add(
                nodes,
                nid,
                label=name[:24],
                type="wiki",
                group="skills",
                val=8,
                meta=str(it.get("purpose") or it.get("install_path") or "已安裝技能"),
                path=str(it.get("install_path") or ""),
            )
            links.append({"source": "super:auto", "target": nid, "kind": "skills"})
            n_sk += 1
    except Exception:
        pass

    wb_dir = Path(str(config.MEMORY_DIR)) / "workbooks"
    if wb_dir.exists():
        for xlsx in wb_dir.glob("*.xlsx"):
            nid = _id("kg", xlsx.stem.replace("Ada AI Assistant - ", ""))
            _add(
                nodes,
                nid,
                label=xlsx.stem.replace("Ada AI Assistant - ", "")[:24] or "Excel",
                type="wiki",
                group="files",
                val=10,
                meta=str(xlsx),
            )
            links.append({"source": "super:tools", "target": nid, "kind": "excel"})

    # 去重 links
    uniq = []
    seen = set()
    for lk in links:
        key = (lk["source"], lk["target"], lk.get("kind"))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(lk)

    return {
        "nodes": list(nodes.values()),
        "links": uniq,
        "stats": {"nodes": len(nodes), "links": len(uniq)},
        "hardware": hw,
        "vault": str(BRAIN_DIR),
        "name": name,
    }


def status_payload() -> dict:
    from .brain_switch import current_provider, provider_label
    from .heartbeat import HEARTBEAT_PATH
    from .voice_prefs import is_muted

    hb = {}
    if HEARTBEAT_PATH.exists():
        try:
            hb = json.loads(HEARTBEAT_PATH.read_text(encoding="utf-8"))
        except Exception:
            hb = {}
    last = ""
    try:
        from .chat_log import last_preview

        last = last_preview(220)
    except Exception:
        last = ""
    hw = _hw_snapshot()
    provider = current_provider()
    return {
        "name": getattr(config, "ASSISTANT_STYLIZED", "A.D.A."),
        "spoken_name": getattr(config, "ASSISTANT_NAME", "Ada"),
        "online": True,
        "state": hb.get("state") or "idle",
        "provider": provider,
        "brain_label": provider_label(provider),
        "mute": is_muted(),
        "version": str(getattr(config, "ADA_VERSION", "2.3")),
        "model": hb.get("model") or getattr(config, "GROK_CLI_MODEL", "grok-4.6"),
        "hardware": hw,
        "last": last,
        "pid": os.getpid(),
    }
