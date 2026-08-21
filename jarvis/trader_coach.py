"""每個美股交易日香港時間 03:45 復盤 Auto Trader 期權 bot，寫入 D 盤同記憶。"""

from __future__ import annotations

import json
import math
import re
import statistics
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config
from .tools import ToolResult

HK = ZoneInfo("Asia/Hong_Kong")
ET = ZoneInfo("America/New_York")

COACH_RE = re.compile(
    r"("
    r"(分析|復盤|复盘|檢討|检讨).{0,12}(交易|期權|期权|auto\s*trader|當晚|昨晚|今日)|"
    r"(今晚|當晚|昨晚|今日).{0,8}(交易結果|盈虧|赢亏)|"
    r"期權\s*bot.{0,8}(分析|優化|优化)|"
    r"auto\s*trader.{0,10}(分析|優化|optimize|review)"
    r")",
    re.I,
)

US_HOLIDAYS_2026 = {
    date(2026, 1, 1),
    date(2026, 1, 19),
    date(2026, 2, 16),
    date(2026, 4, 3),
    date(2026, 5, 25),
    date(2026, 6, 19),
    date(2026, 7, 3),
    date(2026, 9, 7),
    date(2026, 11, 26),
    date(2026, 12, 25),
}

TARGET_USD = 70.0
MAX_CAPITAL = 2000.0


def wants_coach(text: str) -> bool:
    return bool(COACH_RE.search(text or ""))


def auto_trader_root() -> Path:
    return Path(str(getattr(config, "AUTO_TRADER_DIR", Path.home() / "AI Agentic" / "Auto Trader")))


def vault_dir() -> Path:
    d = Path(str(getattr(config, "TRADER_VAULT_DIR", Path(str(config.MEMORY_DIR)) / "trader")))
    d.mkdir(parents=True, exist_ok=True)
    (d / "reports").mkdir(exist_ok=True)
    (d / "trades").mkdir(exist_ok=True)
    (d / "research").mkdir(exist_ok=True)
    (d / "klines").mkdir(exist_ok=True)
    return d


def state_path() -> Path:
    return auto_trader_root() / "strategies" / "atm_options" / "state" / "sim_atm_options_scoring_state.json"


def cfg_path() -> Path:
    return auto_trader_root() / "strategies" / "atm_options" / "config" / "sim_atm_options_scoring_config.json"


def _load_json(path: Path, default=None):
    if not path.exists():
        return {} if default is None else default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data
    except Exception:
        return {} if default is None else default


def _save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _parse_dt(value: str) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return dt.replace(tzinfo=ET)
        return dt.astimezone(ET)
    except ValueError:
        try:
            return datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=ET)
        except ValueError:
            return None


def is_us_trading_day(day: date) -> bool:
    if day.weekday() >= 5:
        return False
    return day not in US_HOLIDAYS_2026


def session_date(now: datetime | None = None) -> date:
    """香港凌晨復盤對應嘅美股交易日（ET 日期）。"""
    now = now or datetime.now(HK)
    return now.astimezone(ET).date()


def us_session_closed(now: datetime | None = None) -> bool:
    """美股常規時段已收市（16:00 ET）或今日唔開市。"""
    et = (now or datetime.now(HK)).astimezone(ET)
    if et.weekday() >= 5 or not is_us_trading_day(et.date()):
        return True
    return et.hour >= 16


def last_completed_session(now: datetime | None = None) -> date | None:
    """窗口內若美股未收市就等；收市後先復盤該 ET 交易日。"""
    now = now or datetime.now(HK)
    et = now.astimezone(ET)
    d = et.date()
    if is_us_trading_day(d) and et.hour < 16:
        return None
    if not is_us_trading_day(d):
        for _ in range(10):
            d -= timedelta(days=1)
            if is_us_trading_day(d):
                break
    return d if is_us_trading_day(d) else None


def in_schedule_window(now: datetime | None = None) -> bool:
    now = now or datetime.now(HK)
    hour = int(getattr(config, "TRADER_COACH_HOUR", 3))
    minute = int(getattr(config, "TRADER_COACH_MINUTE", 45))
    window = int(getattr(config, "TRADER_COACH_WINDOW_MIN", 160))
    start = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    end = start + timedelta(minutes=window)
    return start <= now <= end


def _flag(day: date) -> Path:
    return vault_dir() / f"ran-{day.isoformat()}.flag"


def _import_pairer():
    import sys

    strat = auto_trader_root() / "strategies" / "atm_options"
    s = str(strat)
    if s not in sys.path:
        sys.path.insert(0, s)
    from pnl_stats import pair_round_trips  # type: ignore

    return pair_round_trips


def _sharpe(pnls: list[float]) -> float | None:
    if len(pnls) < 2:
        return None
    s = statistics.pstdev(pnls)
    if s <= 1e-12:
        return 0.0
    return round(statistics.mean(pnls) / s * math.sqrt(len(pnls)), 3)


def _daily_sharpe(daily: list[float]) -> float | None:
    if len(daily) < 3:
        return None
    s = statistics.pstdev(daily)
    if s <= 1e-12:
        return 0.0
    return round(statistics.mean(daily) / s * math.sqrt(252), 3)


def analyze_session(day: date) -> dict:
    state = _load_json(state_path(), {})
    log = state.get("trade_log") or []
    try:
        pair_round_trips = _import_pairer()
        rounds = pair_round_trips(log, apply_fees=True)
    except Exception as exc:
        print(f"[trader-coach] pair rounds：{exc}")
        rounds = []

    session = []
    for r in rounds:
        t = _parse_dt(str(r.get("close_time") or r.get("open_time") or ""))
        if t and t.date() == day:
            session.append(r)

    pnls = [float(r.get("pnl") or r.get("pnl_net") or 0) for r in session]
    fees = [float(r.get("fee") or 0) for r in session]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    net = round(sum(pnls), 2)
    fee_sum = round(sum(fees), 2)
    wr = round(len(wins) / len(pnls) * 100, 2) if pnls else 0.0
    qty = [int(r.get("qty") or 0) for r in session]
    symbols = sorted({str(r.get("symbol") or "") for r in session if r.get("symbol")})

    trades = []
    for r in session:
        trades.append(
            {
                "symbol": r.get("symbol"),
                "code": r.get("code"),
                "qty": r.get("qty"),
                "open_time": r.get("open_time"),
                "close_time": r.get("close_time"),
                "entry": r.get("entry_premium"),
                "exit": r.get("exit_premium"),
                "pnl_net": round(float(r.get("pnl") or 0), 4),
                "fee": r.get("fee"),
                "reason": r.get("reason"),
            }
        )

    # 近 10 個美股交易日淨利（真實成交，唔做網格擬合）
    by_day: dict[str, float] = {}
    for r in rounds:
        t = _parse_dt(str(r.get("close_time") or ""))
        if not t:
            continue
        key = t.date().isoformat()
        by_day[key] = by_day.get(key, 0.0) + float(r.get("pnl") or 0)
    recent_days = sorted(by_day.keys())[-10:]
    recent_pnls = [by_day[k] for k in recent_days]
    zero_days = sum(1 for k in recent_days if abs(by_day[k]) < 1e-9)
    miss_volume = 0
    # 冇成交嘅交易日唔喺 by_day；用最近交易日之間嘅空隙好難計。改用 session n==0。
    if not session:
        miss_volume = 1

    hit = net >= TARGET_USD and len(session) >= 1
    return {
        "session_date": day.isoformat(),
        "ran_at": datetime.now(HK).isoformat(timespec="seconds"),
        "target_usd": TARGET_USD,
        "max_capital_usd": MAX_CAPITAL,
        "n": len(session),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": wr,
        "pnl_net_usd": net,
        "fees_usd": fee_sum,
        "avg_pnl": round(net / len(session), 2) if session else 0.0,
        "sharpe_session": _sharpe(pnls),
        "sharpe_10d_ann": _daily_sharpe(recent_pnls),
        "qty_avg": round(sum(qty) / len(qty), 2) if qty else 0,
        "qty_min": min(qty) if qty else 0,
        "symbols": symbols,
        "trades": trades,
        "hit_target": hit,
        "zero_volume": len(session) == 0,
        "recent_daily_pnl": {k: round(by_day[k], 2) for k in recent_days},
        "open_positions": len(state.get("positions") or {}),
        "principles": {
            "must_trade_daily": True,
            "capital_cap_usd": MAX_CAPITAL,
            "fee_sweet_spot_contracts": "2-3",
            "allow_1_lot_if_needed_for_70": True,
            "avoid_overfit": True,
        },
        "miss_volume": miss_volume,
        "zero_pnl_days_in_sample": zero_days,
    }


def _nudge_config(report: dict) -> list[str]:
    """只用當日／近況做細幅調參，避免歷史網格過擬合。"""
    notes: list[str] = []
    path = cfg_path()
    cfg = _load_json(path, {})
    if not cfg:
        return ["搵唔到 Auto Trader 配置，未改參數。"]

    mandate = {
        "daily_net_target_usd": TARGET_USD,
        "max_capital_usd": MAX_CAPITAL,
        "min_trades_per_us_session": 1,
        "prefer_contracts_min": 2,
        "prefer_contracts_max": 3,
        "allow_one_contract_for_target": True,
        "max_contracts_per_trade": 3,
        "avoid_overfit": True,
        "htf_assist_klines": [
            "K_1M",
            "K_3M",
            "K_15M",
            "K_30M",
            "K_60M",
            "K_4H",
            "K_DAY",
            "K_WEEK",
            "K_MON",
        ],
        "updated": datetime.now(HK).strftime("%Y-%m-%d %H:%M"),
    }
    cfg["ada_mandate"] = mandate
    cfg["max_trading_capital_usd"] = MAX_CAPITAL
    old_order = float(cfg.get("max_order_premium_usd") or 0)
    if old_order <= 0 or old_order > MAX_CAPITAL:
        cfg["max_order_premium_usd"] = MAX_CAPITAL
        notes.append(f"單票權利金上限改為 {MAX_CAPITAL:.0f} USD（原則2）。")
    chop_cap = float(cfg.get("chop_max_order_premium_usd") or 0)
    if chop_cap <= 0 or chop_cap > MAX_CAPITAL:
        cfg["chop_max_order_premium_usd"] = MAX_CAPITAL
        notes.append("Chop 單票上限亦封頂 2000 USD。")

    max_c = int(cfg.get("max_contracts_per_trade") or 3)
    if max_c > 3:
        cfg["max_contracts_per_trade"] = 3
        notes.append("單筆最多 3 張（手續費甜蜜點）。")

    min_c = int(cfg.get("min_contracts_per_trade") or 2)
    score = int(cfg.get("entry_score_min") or 8)
    n = int(report.get("n") or 0)
    net = float(report.get("pnl_net_usd") or 0)
    qty_avg = float(report.get("qty_avg") or 0)

    if n == 0:
        if score > 6:
            cfg["entry_score_min"] = score - 1
            notes.append(f"當日 0 成交（違反原則1）→ entry_score_min {score}→{score - 1}。")
        cfg["min_contracts_per_trade"] = max(1, min(min_c, 2))
        notes.append("保持最少嘗試日內成交；唔會為咗成交而亂開倉。")
    elif net < TARGET_USD:
        if qty_avg >= 1.5 and qty_avg < 2.2 and n >= 1:
            notes.append("已用 2 張附近，未達 $70：下個交易日用 5m 主圖 + 15m/1h 輔助過濾假突破。")
        if qty_avg <= 1.05 and min_c > 1 and net < 20:
            cfg["min_contracts_per_trade"] = 1
            cfg["ada_mandate"]["allow_one_contract_for_target"] = True
            notes.append("1 張成交費偏高，但若能穩 $70 可暫時接受；優先試返 2 張。")
        elif min_c < 2 and net >= 0:
            cfg["min_contracts_per_trade"] = 2
            notes.append("淨利未達標但有正期望：優先 2 張以攤薄最低佣金 1.99。")
    else:
        if min_c < 2:
            cfg["min_contracts_per_trade"] = 2
            notes.append("已達標，min contracts 拉返 2 張甜蜜點。")

    _save_json(path, cfg)
    return notes or ["配置已對齊 Ada 原則（本金 2000、目標 70、必須日內有成交）。"]


def _write_reports(report: dict, nudges: list[str]) -> Path:
    day = report["session_date"]
    vault = vault_dir()
    json_path = vault / "reports" / f"{day}.json"
    md_path = vault / "reports" / f"{day}.md"
    trades_path = vault / "trades" / f"{day}.jsonl"
    latest = vault / "latest.md"
    payload = dict(report)
    payload["config_nudges"] = nudges
    _save_json(json_path, payload)
    lines = [
        f"# Auto Trader 美股期權復盤 {day}",
        "",
        f"- 時間：{report.get('ran_at')}",
        f"- 成交：{report['n']} 筆（原則1：日內必須有成交）",
        f"- 淨利（扣 Futu 費）：**${report['pnl_net_usd']}**　目標 ${TARGET_USD}　{'達標' if report['hit_target'] else '未達標'}",
        f"- 手續費：${report['fees_usd']}",
        f"- Win rate：{report['win_rate_pct']}%（{report['wins']}W / {report['losses']}L）",
        f"- Sharpe（當日）：{report.get('sharpe_session')}",
        f"- Sharpe（近10日年化粗估）：{report.get('sharpe_10d_ann')}",
        f"- 平均張數：{report.get('qty_avg')}（甜蜜點 2–3 張）",
        f"- 標的：{', '.join(report.get('symbols') or []) or '—'}",
        f"- 未平倉：{report.get('open_positions')}",
        f"- 本金上限：${MAX_CAPITAL}",
        "",
        "## 原則",
        "1. 日內期權 bot 唔可以全日 0 成交。",
        "2. 倉位總本金 ≤ 2000 USD。",
        "3. 手續費甜蜜點 2–3 張；1 張只喺能穩 $70 淨利先接受。",
        "4. 本報告獨立存 D:\\Ada AI Assistant\\trader 同記憶。",
        "5. 回測／調參避免 overfit，以當日同近 10 個交易日真實成交為準。",
        "6. 主圖 5 分鐘；可用 OpenD 1m/3m/15m/30m/1h/4h/日/周/月輔助。",
        "7. 若策略明顯冇可能達標，上網學第二套思路，唔好硬拗同一套過擬合。",
        "",
        "## 調參",
    ]
    lines.extend(f"- {n}" for n in nudges)
    lines += ["", "## 成交明細"]
    for t in report.get("trades") or []:
        lines.append(
            f"- {t.get('open_time')} → {t.get('close_time')} {t.get('symbol')} `{t.get('code')}` "
            f"x{t.get('qty')} entry={t.get('entry')} exit={t.get('exit')} "
            f"淨利={t.get('pnl_net')} 費={t.get('fee')} 原因={t.get('reason')}"
        )
    if not report.get("trades"):
        lines.append("- （當日冇配對完成嘅 round-trip）")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    latest.write_text(md_path.read_text(encoding="utf-8"), encoding="utf-8")
    with trades_path.open("w", encoding="utf-8") as f:
        for t in report.get("trades") or []:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    at_copy = auto_trader_root() / "orchestrator" / "reports" / f"ada_session_{day}.json"
    try:
        _save_json(at_copy, payload)
    except Exception as exc:
        print(f"[trader-coach] 複製去 Auto Trader reports：{exc}")
    return md_path


def _remember(report: dict) -> None:
    try:
        from .memory import forget, remember

        day = report["session_date"]
        tag = "達標" if report.get("hit_target") else "未達標"
        fact = (
            f"Auto Trader {day}：成交{report['n']}筆 WinRate {report['win_rate_pct']}% "
            f"扣費淨利 ${report['pnl_net_usd']}（目標70）{tag}；本金上限2000USD"
        )
        remember(fact, silent=True)
        forget("最近期權交易日：")
        remember(
            f"最近期權交易日：{day} 成交{report['n']}筆 勝率{report['win_rate_pct']}% "
            f"扣費淨利${report['pnl_net_usd']} 目標70 {tag}",
            silent=True,
        )
        remember(
            "Auto Trader 期權原則：每個交易日必須有日內成交；倉位總本金≤2000USD；"
            "扣 Futu 費後目標淨利≥70USD；優先2-3張；調參避免過擬合。",
            silent=True,
        )
    except Exception as exc:
        print(f"[trader-coach] memory：{exc}")
    try:
        from .brain_vault import BRAIN_DIR, ensure_brain

        ensure_brain()
        path = BRAIN_DIR / "projects" / "Auto Trader.md"
        stamp = datetime.now(HK).strftime("%Y-%m-%d %H:%M")
        block = (
            f"\n- {stamp} 復盤 {report['session_date']}："
            f"n={report['n']} WR={report['win_rate_pct']}% 淨利=${report['pnl_net_usd']} "
            f"{'達標' if report.get('hit_target') else '未達標'}\n"
        )
        if path.exists():
            prev = path.read_text(encoding="utf-8")
            if report["session_date"] in prev[-800:]:
                return
            path.write_text(prev.rstrip() + block, encoding="utf-8")
        else:
            path.write_text("# Auto Trader\n\n- 美股期權日內 bot\n" + block, encoding="utf-8")
    except Exception as exc:
        print(f"[trader-coach] brain：{exc}")


def _maybe_klines(report: dict) -> None:
    symbols = [s for s in (report.get("symbols") or []) if s.startswith("US.")]
    if not symbols:
        symbols = ["US.QQQ"]
    try:
        from futu import AuType, KLType, OpenQuoteContext, RET_OK
    except Exception:
        return
    out_dir = vault_dir() / "klines" / str(report["session_date"])
    out_dir.mkdir(parents=True, exist_ok=True)
    ktypes = [
        ("K_1M", KLType.K_1M, 80),
        ("K_15M", KLType.K_15M, 80),
        ("K_60M", KLType.K_60M, 80),
        ("K_DAY", KLType.K_DAY, 60),
    ]
    ctx = None
    try:
        ctx = OpenQuoteContext(host="127.0.0.1", port=11111)
        for code in symbols[:6]:
            snap: dict = {}
            for name, kt, n in ktypes:
                try:
                    ret, data, _ = ctx.request_history_kline(
                        code, ktype=kt, autype=AuType.QFQ, max_count=n
                    )
                    if ret != RET_OK or data is None:
                        continue
                    tail = data.tail(min(n, 12))
                    snap[name] = tail.to_dict(orient="records")
                except Exception:
                    continue
            if snap:
                _save_json(out_dir / f"{code.replace('.', '_')}.json", snap)
    except Exception as exc:
        print(f"[trader-coach] kline：{exc}")
    finally:
        if ctx is not None:
            try:
                ctx.close()
            except Exception:
                pass


def _research_async(report: dict) -> None:
    if report.get("hit_target") and not report.get("zero_volume"):
        return
    if int(report.get("n") or 0) >= 1 and float(report.get("pnl_net_usd") or 0) >= TARGET_USD * 0.7:
        return

    def _run() -> None:
        day = report["session_date"]
        prompt = (
            "你係 Ada，幫用戶研究美股日內期權策略。用香港粵語寫。\n"
            f"現況：{day} 成交{report.get('n')}筆，扣 Futu 香港美股期權費後淨利 "
            f"${report.get('pnl_net_usd')}，WinRate {report.get('win_rate_pct')}%。\n"
            "硬約束：每個交易日必須有成交；倉位總本金≤2000 USD；目標每日淨利≥70 USD；"
            "手續費甜蜜點 2-3 張，1 張只在能達標時可接受；主圖 5 分鐘 K，可輔 1/3/15/30/60 分同日周月；"
            "禁止過擬合（唔好只優化歷史曲線）。\n"
            "上網查近年真實可執行嘅日內／0DTE／weekly ATM 思路（VWAP、opening range、trend pullback），"
            "列出 3 個可喺 Futu OpenD 落地嘅改進，同點解而家可能達唔到 $70。"
            "唔好聲稱保證賺錢。最後用條目列出下一步實驗（小樣本 walk-forward）。"
        )
        try:
            from .grok_cli import ask

            text = ask(prompt, timeout=180)
        except Exception as exc:
            text = f"研究失敗：{exc}"
        path = vault_dir() / "research" / f"{day}.md"
        path.write_text(
            f"# 策略研究 {day}\n\n現況淨利 ${report.get('pnl_net_usd')} / 目標 70\n\n{text}\n",
            encoding="utf-8",
        )
        print(f"[trader-coach] 研究已寫 {path}")

    threading.Thread(target=_run, name="trader-research", daemon=True).start()


def _spoken(report: dict) -> str:
    day = report["session_date"]
    n = report["n"]
    net = report["pnl_net_usd"]
    wr = report["win_rate_pct"]
    if n == 0:
        return (
            f"{day} 美股期權當日 0 成交，違反日內必須交易原則。"
            f"我已略為放寬入場門檻，報告喺 D 盤 trader 資料夾。目標仍然係扣費後賺 70 美金，本金上限 2000。"
        )
    tag = "達標" if report.get("hit_target") else "未達標"
    extra = ""
    if not report.get("hit_target"):
        extra = "每日 70 美金係目標不是保證，我會用真實成交繼續調，唔會硬拗過擬合。"
    return (
        f"{day} 期權復盤：{n} 筆，勝率 {wr}%，扣費淨利 {net} 美金，{tag}。"
        f"詳細報告已寫入 D 盤同記憶。本金上限 2000。{extra}"
    )


def run(*, force: bool = False, day: date | None = None) -> dict:
    now = datetime.now(HK)
    sess = day
    if sess is None:
        sess = last_completed_session(now)
        if sess is None:
            if not force:
                return {"skipped": True, "reason": "美股未收市，等 16:00 ET 再復盤"}
            d = now.astimezone(ET).date() - timedelta(days=1)
            for _ in range(10):
                if is_us_trading_day(d):
                    break
                d -= timedelta(days=1)
            sess = d
    if not is_us_trading_day(sess) and not force:
        return {"skipped": True, "reason": f"{sess} 唔係美股交易日"}
    flag = _flag(sess)
    if flag.exists() and not force:
        return {"skipped": True, "reason": f"{sess} 已復盤"}
    print(f"[trader-coach] 復盤美股交易日 {sess}")
    report = analyze_session(sess)
    nudges = _nudge_config(report)
    path = _write_reports(report, nudges)
    _remember(report)
    try:
        _maybe_klines(report)
    except Exception as exc:
        print(f"[trader-coach] kline skip：{exc}")
    try:
        from .graph_bridge import push_brief, request_focus

        request_focus("總結", meta="brief")
        body = (vault_dir() / "latest.md").read_text(encoding="utf-8")
        push_brief(f"期權復盤 {sess}", body[:8000], user="Auto Trader 3:45 復盤")
    except Exception as exc:
        print(f"[trader-coach] HUD：{exc}")
    _research_async(report)
    try:
        flag.write_text(datetime.now(HK).isoformat(), encoding="utf-8")
    except OSError:
        pass
    report["report_path"] = str(path)
    report["spoken"] = _spoken(report)
    report["config_nudges"] = nudges
    print(f"[trader-coach] {report['spoken']}")
    return report


def maybe_run() -> str:
    """管家循環：交易日香港 03:45 起守候，美股收市後跑一次。"""
    now = datetime.now(HK)
    if not in_schedule_window(now):
        return ""
    sess = last_completed_session(now)
    if sess is None:
        return ""
    if not is_us_trading_day(sess):
        return ""
    out = run(force=False, day=sess)
    if out.get("skipped"):
        return ""
    return str(out.get("spoken") or "")


def try_coach(text: str) -> ToolResult | None:
    if not wants_coach(text):
        return None
    out = run(force=True)
    if out.get("skipped"):
        return ToolResult(str(out.get("reason") or "今次唔使復盤。"))
    return ToolResult(str(out.get("spoken") or "復盤完成，報告喺 D 盤 trader。"))
