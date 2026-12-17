#!/usr/bin/env python3
"""Daily self-check of the learning system (Owner 2026-12-17: improve every day, don't wait for January/March).

Views mature after 20/60 sessions and the pass gate is read on 2027-03-31, so this check gives *leading* signals every
session, computed from data the system already holds (no network needed, no Gemini call):

  1. open views   — how each not-yet-matured system view is doing so far (interim only, never a score), and an early
                    warning when it is already clearly against its direction;
  2. diversity    — whether recent views all point the same way (trend-following only);
  3. forward      — 20-session hit rate of the main forward buckets over the last 20 sessions vs all matured, so a
                    deterioration shows up weeks before a review;
  4. understanding— the latest daily understanding run: coverage, quota stop, fallback, agreement with the old method;
  5. issues       — a short list of what looks wrong today, read by Claude every morning and fixed in the back end.

Writes research/learning_loop/daily_check.json and appends one row per session to daily_check_log.jsonl.
Interim numbers are descriptive only: scoring stays with config/system_view_contract.json and pass_gate_v1.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "research" / "archive"
OUT_DIR = ROOT / "research" / "learning_loop"
VERSION = "dc-0.1"
MIN_N = 20
EARLY_WARN_PP = 3.0          # an open view already this far against its direction gets an early warning (descriptive)
TREND_DROP_PP = 10.0         # recent 20-session hit rate this much below the all-time rate -> issue
ROLL = 20                    # sessions in the "recent" window
BUCKETS = ("等待修复", "修复候选", "高位观察")
WEAK_RATE = 0.40             # a forward bucket right less than this often (n >= 20, upper CI < 0.5) is flagged for review
TOPIC_ZH = {"nasdaq": "纳指", "ai_semis": "AI 半导体", "rates_tech": "利率与科技股", "gold": "黄金"}
DIR_ZH = {"underperform": "跑输", "outperform": "跑赢"}


def view_zh(v: dict) -> str:
    bench = "现金（看跌）" if v["benchmark"] == "CASH" else v["benchmark"]
    return f"{TOPIC_ZH.get(v['topic'], v['topic'])}（{v['session']} 写的「{DIR_ZH.get(v['direction'], v['direction'])} {bench}」）"


def read_jsonl(p: Path) -> list:
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def wilson(k: int, n: int, z: float = 1.96) -> list:
    p, d = k / n, 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(c - h, 3), round(c + h, 3)]


def rate(k: int, n: int) -> dict:
    return {"n": n, "hits": k, "rate": round(k / n, 3), "ci95": wilson(k, n)} if n >= MIN_N else {"n": n, "note_zh": "样本不足 20"}


# ------------------------------------------------------------------------------------------------ 1. open views

def open_views(views: list, outcomes: list, closes: dict, session: str) -> list:
    scored = {o.get("view_id") for o in outcomes}
    out = []
    for v in views:
        if v.get("decision") != "view" or v.get("view_id") in scored or v.get("session", "9") >= session:
            continue
        sym, bench = v["symbol"], v["benchmark"]
        s0, s1 = v["start_close"].get(sym), (closes.get(sym) or {}).get(session)
        if not s0 or not s1:
            out.append({"view_id": v["view_id"], "topic": v["topic"], "status": "unavailable"})
            continue
        r = 100 * (s1 / s0 - 1)
        if bench != "CASH":
            b0, b1 = v["start_close"].get(bench), (closes.get(bench) or {}).get(session)
            if not b0 or not b1:
                out.append({"view_id": v["view_id"], "topic": v["topic"], "status": "unavailable"})
                continue
            r -= 100 * (b1 / b0 - 1)
        signed = r if v["direction"] == "outperform" else -r          # > 0 means the view is right so far
        days = sum(1 for d in (closes.get(sym) or {}) if v["session"] < d <= session)
        out.append({"view_id": v["view_id"], "topic": v["topic"], "session": v["session"], "direction": v["direction"],
                    "benchmark": bench, "horizon": v.get("horizon"), "sessions_elapsed": days,
                    "interim_pp": round(r, 2), "on_track": signed > 0,
                    "early_warning": signed < -EARLY_WARN_PP})
    return out


# ------------------------------------------------------------------------------------------------ 2. diversity

def diversity(views: list, session: str, sessions: list) -> dict:
    recent_days = set(sessions[-ROLL:])
    vs = [v for v in views if v.get("decision") == "view" and v.get("session") in recent_days and v["session"] <= session]
    ab = [v for v in views if v.get("decision") == "abstain" and v.get("session") in recent_days and v["session"] <= session]
    dirs = {}
    for v in vs:
        dirs[v["direction"]] = dirs.get(v["direction"], 0) + 1
    one_way = len(vs) >= 4 and len(dirs) == 1
    return {"views": len(vs), "abstentions": len(ab), "by_direction": dirs, "one_way": one_way}


# ------------------------------------------------------------------------------------------------ 3. forward trend

def forward_trend(fwd: list, session: str, sessions: list) -> dict:
    recent_from = sessions[-ROLL] if len(sessions) >= ROLL else (sessions[0] if sessions else session)
    out = {}
    for b in BUCKETS:
        rows = [r for r in fwd if r.get("group") == "genuine_forward" and r.get("h") == 20 and r.get("decision") == b
                and r.get("hit") in (True, False) and r.get("matures_on", "9") <= session]
        rec = [r for r in rows if r["matures_on"] >= recent_from]
        today = [r for r in rows if r["matures_on"] == session]
        all_, last = rate(sum(r["hit"] for r in rows), len(rows)), rate(sum(r["hit"] for r in rec), len(rec))
        drop = (all_.get("rate") is not None and last.get("rate") is not None
                and 100 * (all_["rate"] - last["rate"]) >= TREND_DROP_PP)
        out[b] = {"all": all_, "last_20_sessions": last, "matured_today": len(today), "deteriorating": drop}
    return out


# ------------------------------------------------------------------------------------------------ 4. understanding

def understanding(shadow_daily: list) -> dict:
    if not shadow_daily:
        return {"status": "unavailable"}
    d = shadow_daily[-1]
    both, agree = d.get("both_pairs") or 0, d.get("direction_agree") or 0
    return {"run_at": d.get("run_at"), "records": d.get("records"), "coverage": d.get("coverage"),
            "quota_stop": d.get("quota_stop"), "ce4_fallback": d.get("ce4_fallback"), "calls": d.get("calls"),
            "backlog_remaining": (d.get("backfill") or {}).get("remaining"),
            "agree_with_old_method": {"both_pairs": both, "direction_agree": agree,
                                      "rate": round(agree / both, 3) if both else None}}


# ------------------------------------------------------------------------------------------------ 5. issues

def issues(ov: list, dv: dict, ft: dict, un: dict) -> list:
    out = []
    warn = [v for v in ov if v.get("early_warning")]
    if warn:
        out.append({"kind": "view_against_direction", "severity": "watch",
                    "zh": "；".join(f"{view_zh(v)}到今天反方向走了 {abs(v['interim_pp']):.1f} 个百分点，"
                                   f"期限过了 {v['sessions_elapsed']}/{v['horizon']} 个交易日" for v in warn)
                          + "。中间值不算打分，但要查依据是否已经失效。"})
    if dv["one_way"]:
        out.append({"kind": "one_way_views", "severity": "improve",
                    "zh": f"最近 {ROLL} 个交易日的 {dv['views']} 个观点全是「{DIR_ZH.get(next(iter(dv['by_direction'])), '')}」，"
                          "只在顺着趋势判断；行情一反弹就会一起错。"})
    for b, x in ft.items():
        if x["deteriorating"]:
            out.append({"kind": "forward_deteriorating", "severity": "improve",
                        "zh": f"前瞻「{b}」最近 {ROLL} 个交易日到期的命中率 {x['last_20_sessions']['rate']:.0%}"
                              f"（{x['last_20_sessions']['hits']}/{x['last_20_sessions']['n']}），"
                              f"低于累计 {x['all']['rate']:.0%}（{x['all']['hits']}/{x['all']['n']}）。"})
        a = x["all"]
        if a.get("rate") is not None and a["rate"] < WEAK_RATE and a["ci95"][1] < 0.5:
            out.append({"kind": "forward_weak_bucket", "severity": "owner_review",
                        "zh": f"前瞻「{b}」一直不准：20 天到期只对了 {a['hits']}/{a['n']} = {a['rate']:.0%}"
                              f"（95% 区间 {a['ci95'][0]:.0%}–{a['ci95'][1]:.0%}）。这类判断的规则要复查，改规则需 Owner 批准。"})
    if un.get("status") == "unavailable":
        out.append({"kind": "understanding_unavailable", "severity": "fix", "zh": "读不到每日理解的运行记录。"})
    else:
        if (un.get("coverage") or 0) < 0.95 or un.get("quota_stop") or (un.get("ce4_fallback") or 0) > 0:
            out.append({"kind": "understanding_gap", "severity": "fix",
                        "zh": f"每日理解覆盖 {un.get('coverage')}，额度停止 {un.get('quota_stop')}，退回旧方法 {un.get('ce4_fallback')} 条。"})
    return out


# ------------------------------------------------------------------------------------------------ build

def build(session: str, views: list, outcomes: list, closes: dict, fwd: list, shadow_daily: list) -> dict:
    sessions = sorted(d for d in (closes.get("QQQ") or {}) if d <= session)
    ov = open_views(views, outcomes, closes, session)
    dv = diversity(views, session, sessions)
    ft = forward_trend(fwd, session, sessions)
    un = understanding(shadow_daily)
    on = [v for v in ov if "on_track" in v]
    return {"version": VERSION, "session": session, "production_use": False,
            "note_zh": "每日自查：中间值只用来提前发现问题，不算打分；打分仍按观点合同和及格线。",
            "open_views": {"count": len(on), "on_track": sum(v["on_track"] for v in on),
                           "early_warning": sum(v["early_warning"] for v in on), "items": ov},
            "diversity": dv, "forward_20d": ft, "understanding": un, "issues": issues(ov, dv, ft, un)}


def write(check: dict, out_dir: Path = OUT_DIR) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "daily_check.json").write_text(json.dumps(check, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    log = out_dir / "daily_check_log.jsonl"
    if not any(r.get("session") == check["session"] for r in read_jsonl(log)):
        with log.open("a", encoding="utf-8") as f:
            ft = check["forward_20d"]
            f.write(json.dumps({"session": check["session"], "version": VERSION,
                                "open": check["open_views"]["count"], "on_track": check["open_views"]["on_track"],
                                "early_warning": check["open_views"]["early_warning"],
                                "one_way": check["diversity"]["one_way"],
                                "fwd_recent": {b: x["last_20_sessions"].get("rate") for b, x in ft.items()},
                                "understanding_coverage": check["understanding"].get("coverage"),
                                "issues": [i["kind"] for i in check["issues"]]}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    sys.exit(0)
