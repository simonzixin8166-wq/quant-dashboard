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
  1b. falsifiers  — each open view's own invalidation_zh re-checked where it can be computed from closes (a price
                    crossing its 200-session average); conditions that only restate the outcome (relative return > 0)
                    are marked as such, conditions needing other data (real yield) stay manual. Recorded only: a
                    fired falsifier never changes the view or its score;
  6. sample pace  — independent views counted as pass_gate_v1 §2 does (same topic + direction within 10 sessions = 1),
                    and the most that can mature by each evaluation date under the loop's own rules (4 topics, one
                    independent view per topic per 10 sessions, 20-session horizon). W50 guessed 30-45 by 3/31 by
                    extrapolation; the rule-based ceiling was ~20-24 (lessons E-27), so the system now computes it.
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
CONTRACT_V11 = ROOT / "config" / "forward_scoring_contract_v1_1.json"
VERSION = "dc-0.8"   # 0.2 (12/18): benchmark-identical symbols out of forward rates; understanding from the last labelling run
#                      0.3 (12/19): falsifier watch — each open view's stated invalidation re-checked from closes
#                      0.4 (12/20): sample pace — independent 20-session views vs pass_gate_v1 A, computed from the rules
#                      0.5 (12/22): understanding reports real HTTP requests / busy share and labels per model (E-28)
#                      0.6 (12/23): no "falsifier_not_independent" issue. Since #384 (W50) the loop prompt makes
#                                   invalidation_zh restate the scoring rule and forbids other conditions, so the issue
#                                   fired on every view and asked for what the prompt forbids. The early signal is the
#                                   interim early_warning above; outcome-only views are counted, not raised as an issue.
#                      0.7 (12/23): each forward bucket is compared with the naive call (same expected direction for every
#                                   name in the same ledger) and shows non-overlapping windows; a low hit rate that only
#                                   equals the naive one is the market, not evidence against the rule.
#                      0.8 (12/30): a CASH-benchmark view whose invalidation says "相对于现金基准的相对收益率" is the scored
#                                   outcome itself; it was reported as "unparsed" because the text never says "CASH".
MIN_N = 20
EARLY_WARN_PP = 3.0          # an open view already this far against its direction gets an early warning (descriptive)
TREND_DROP_PP = 10.0         # recent 20-session hit rate this much below the all-time rate -> issue
ROLL = 20                    # sessions in the "recent" window
BUCKETS = ("等待修复", "修复候选", "高位观察")
SHADOW_BUCKET, SHADOW_FROM = "修复候选", "2026-12-18"   # fsc-1.2-shadow: ineligible 修复候选 = no prediction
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


# ------------------------------------------------------------------------------------------------ 1b. falsifiers

SMA_N = 200
SMA_PHRASE = "200日均线"
UP_WORDS = ("突破", "站上", "上方", "转正", "> 0", ">0")
NEAR_SMA_PCT = 2.0          # within this many percent below the average -> "near" (descriptive)
REL_WORDS = ("相对", "超越", "超额", "跑赢", "累计收益率")
BENCH_WORDS = {"CASH": ("CASH", "现金")}   # how the loop's Chinese text names a benchmark that is not a ticker
MANUAL_WORDS = {"DFII10": "10 年期实际利率", "实际收益率": "10 年期实际利率", "实际利率": "10 年期实际利率"}


def sma_gaps(series: dict, days: list) -> dict:
    """Close vs its trailing 200-session average (percent) for each requested day; None without 200 closes."""
    ds = sorted(series)
    idx = {d: i for i, d in enumerate(ds)}
    out = {}
    for d in days:
        i = idx.get(d)
        if i is None or i + 1 < SMA_N:
            out[d] = None
            continue
        avg = sum(series[x] for x in ds[i + 1 - SMA_N:i + 1]) / SMA_N
        out[d] = round(100 * (series[d] / avg - 1), 2)
    return out


def _sma_symbol(text: str, pos: int, symbols, default: str) -> str:
    """The ticker named closest before the '200日均线' mention ('SMH 相对 QQQ …或 SMH 站上200日均线' -> SMH)."""
    best, at = default, -1
    for s in symbols:
        k = text.rfind(s, 0, pos)
        if k > at:
            best, at = s, k
    return best


def falsifier_watch(views: list, ov: list, closes: dict, session: str) -> list:
    open_ids = {v["view_id"] for v in ov if "on_track" in v}
    interim = {v["view_id"]: v for v in ov if "on_track" in v}
    out = []
    for v in views:
        if v.get("view_id") not in open_ids:
            continue
        text = v.get("invalidation_zh") or ""
        checks = []
        pos = text.find(SMA_PHRASE)
        if pos >= 0:
            sym = _sma_symbol(text, pos, [s for s in closes if s in text], v["symbol"])
            ser = closes.get(sym) or {}
            days = [d for d in sorted(ser) if v["session"] < d <= session]
            if not any(w in text[pos:pos + 12] or w in text[max(0, pos - 12):pos] for w in UP_WORDS):
                checks.append({"kind": "sma200", "symbol": sym, "status": "manual", "note_zh": "看不出是向上还是向下穿越"})
            elif not days or session not in ser:
                checks.append({"kind": "sma200", "symbol": sym, "status": "unavailable"})
            else:
                g = sma_gaps(ser, days)
                fired_on = next((d for d in days if g[d] is not None and g[d] > 0), None)
                now = g.get(session)
                status = ("unavailable" if now is None else "fired" if fired_on
                          else "near" if now > -NEAR_SMA_PCT else "not_fired")
                checks.append({"kind": "sma200", "symbol": sym, "status": status, "gap_pct": now, "fired_on": fired_on})
        if any(w in text for w in REL_WORDS) and (any(b in text for b in BENCH_WORDS.get(v["benchmark"], (v["benchmark"],)))
                                                 or "累计收益率" in text):
            checks.append({"kind": "same_as_outcome", "status": "at_maturity", "interim_pp": interim[v["view_id"]]["interim_pp"],
                           "note_zh": "失效条件就是到期结果本身（相对收益），只能到期判断，不能提前报警"})
        for w, zh in MANUAL_WORDS.items():
            if w in text and not any(c.get("data_zh") == zh for c in checks):
                checks.append({"kind": "other_data", "status": "manual", "data_zh": zh})
        if not checks:
            checks.append({"kind": "unparsed", "status": "manual"})
        out.append({"view_id": v["view_id"], "topic": v["topic"], "session": v["session"], "checks": checks})
    return out


OUTCOME_ONLY_NOTE_ZH = ("只写了到期打分规则本身、没有可提前核对条件的观点个数。12/13（#384）起学习循环按规则就这样写，"
                        "不是缺陷；到期前的提前信号看上面每个观点的中间值（反方向超过 3 个百分点会提醒）。")


def outcome_only(f: dict) -> bool:
    """A view whose only machine-checkable invalidation is the scored outcome itself (no 200-day-average check)."""
    return (any(c["kind"] == "same_as_outcome" for c in f["checks"])
            and not any(c["kind"] == "sma200" for c in f["checks"]))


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


# ------------------------------------------------------------------------------------------------ 6. sample pace

GATE_N = 30                                  # pass_gate_v1 §3 A: >= 30 independent 20-session views matured
GATE_DATES = ("2027-03-31", "2027-04-30")    # pass_gate_v1 §1: earliest reading, and the one-month postponement
MERGE_SESSIONS = 10                          # pass_gate_v1 §2 (same as learning_loop.RECENT_VIEW_SESSIONS)
PACE_TOPICS = ("nasdaq", "ai_semis", "rates_tech", "gold")


def _tc():
    sys.path.insert(0, str(ROOT / "scripts"))
    import trading_calendar as tc
    return tc


def independent_views(views: list, horizon: int | None = None) -> list:
    """pass_gate_v1 §2: a view merges into the previous one of the same topic and direction when it is fewer than
    10 sessions later. Returns the first view of each independent group (optionally one horizon only)."""
    from datetime import date
    tc = _tc()
    vs = sorted((v for v in views if v.get("decision") == "view" and v.get("session")
                 and (horizon is None or str(v.get("horizon")) == str(horizon))), key=lambda v: v["session"])
    last, out = {}, []
    for v in vs:
        k = (v.get("topic"), v.get("direction"))
        prev = last.get(k)
        if prev is None or len(tc.sessions_between(date.fromisoformat(prev), date.fromisoformat(v["session"]))) >= MERGE_SESSIONS:
            out.append(v)
        last[k] = v["session"]
    return out


def sample_pace(views: list, session: str) -> dict:
    """Independent 20-session views so far, and the rule-based ceiling for each pass-gate date (descriptive)."""
    from datetime import date, timedelta
    tc = _tc()
    today = date.fromisoformat(session)
    ind20 = independent_views(views, 20)
    last_by_topic = {}
    for v in views:
        if v.get("decision") == "view" and v.get("session"):
            last_by_topic[v["topic"]] = max(last_by_topic.get(v["topic"], ""), v["session"])
    out = {"independent_20": len(ind20), "independent_all": len(independent_views(views)),
           "matured_20": sum(1 for v in ind20 if tc.add_sessions(date.fromisoformat(v["session"]), 20) <= today),
           "need": GATE_N, "by_date": {}}
    for d in GATE_DATES:
        end = date.fromisoformat(d)
        last_write = end
        while not tc.is_session(last_write) or tc.add_sessions(last_write, 20) > end:
            last_write -= timedelta(days=1)
        have = sum(1 for v in ind20 if tc.add_sessions(date.fromisoformat(v["session"]), 20) <= end)
        extra = 0
        for t in PACE_TOPICS:
            nxt = tc.add_sessions(today, 1)
            if last_by_topic.get(t):
                nxt = max(nxt, tc.add_sessions(date.fromisoformat(last_by_topic[t]), MERGE_SESSIONS))
            while nxt <= last_write:
                extra += 1
                nxt = tc.add_sessions(nxt, MERGE_SESSIONS)
        out["by_date"][d] = {"last_write_session": last_write.isoformat(), "matured_by_then_so_far": have,
                             "ceiling": have + extra, "reachable": have + extra >= GATE_N}
    return out


# ------------------------------------------------------------------------------------------------ 3. forward trend

def benchmark_identical(path: Path = CONTRACT_V11) -> set:
    """fsc-1.1: symbols whose excess vs the QQQ benchmark is 0 or tracking error by construction (QQQ, QQQM).
    They are never a hit or a miss (dc-0.1 counted QQQ as 6 sure misses in 修复候选 and 20 in 等待修复)."""
    try:
        return set(json.loads(path.read_text(encoding="utf-8"))["rules"]["benchmark_identical_symbols"])
    except (OSError, ValueError, KeyError, TypeError):
        return {"QQQ", "QQQM"}


EXPECT = {"等待修复": "under", "修复候选": "over", "高位观察": "under"}   # fsc-1.1 classes (0 excess: excluded symbols only)


def naive(rows: list, base: list, bucket: str) -> dict:
    """What the bucket's own direction would score without any selection.
    pooled   = share of ALL genuine rows (every decision, every scored name, same maturity window) going that way;
    same_day = for each bucket row, that share among the OTHER decisions' names on the same session, averaged.
    Descriptive: leveraged and broad ETFs are in the ledger, so neither is a clean skill test."""
    ok = [r for r in base if r.get("excess_vs_qqq") is not None]
    if len(ok) < MIN_N or not rows:
        return {"status": "unavailable"}
    way = (lambda r: r["excess_vs_qqq"] < 0) if EXPECT[bucket] == "under" else (lambda r: r["excess_vs_qqq"] > 0)
    by = {}
    for r in ok:
        by.setdefault(r.get("session"), []).append(r)
    peers = [[way(p) for p in by.get(r.get("session"), []) if p.get("decision") != bucket] for r in rows]
    peers = [sum(p) / len(p) for p in peers if p]
    k, last = [], {}
    for r in sorted((r for r in rows if r.get("session")), key=lambda r: r["session"]):
        if r["session"] >= last.get(r["symbol"], ""):
            k.append(r)
            last[r["symbol"]] = r["matures_on"]
    return {"pooled": {"n": len(ok), "hits": sum(map(way, ok)), "rate": round(sum(map(way, ok)) / len(ok), 3)},
            "same_day_peers": {"rows": len(peers), "rate": round(sum(peers) / len(peers), 3) if peers else None},
            "independent_windows": {"n": len(k), "hits": sum(r["hit"] for r in k)},
            "note_zh": "对照：同期不挑选、全部按这个方向猜的命中率。逐日记录互相重叠，上面的 95% 区间偏窄；独立观察期个数见 independent_windows"}


def forward_trend(fwd: list, session: str, sessions: list, excluded: set | None = None) -> dict:
    recent_from = sessions[-ROLL] if len(sessions) >= ROLL else (sessions[0] if sessions else session)
    excluded = benchmark_identical() if excluded is None else excluded
    out = {}
    base = [r for r in fwd if r.get("group") == "genuine_forward" and r.get("h") == 20 and r.get("status", "matured") == "matured"
            and r.get("matures_on", "9") <= session and r.get("symbol") not in excluded]
    for b in BUCKETS:
        rows = [r for r in fwd if r.get("group") == "genuine_forward" and r.get("h") == 20 and r.get("decision") == b
                and r.get("hit") in (True, False) and r.get("matures_on", "9") <= session
                and r.get("symbol") not in excluded]
        rec = [r for r in rows if r["matures_on"] >= recent_from]
        today = [r for r in rows if r["matures_on"] == session]
        all_, last = rate(sum(r["hit"] for r in rows), len(rows)), rate(sum(r["hit"] for r in rec), len(rec))
        drop = (all_.get("rate") is not None and last.get("rate") is not None
                and 100 * (all_["rate"] - last["rate"]) >= TREND_DROP_PP)
        out[b] = {"all": all_, "last_20_sessions": last, "matured_today": len(today), "deteriorating": drop,
                  "naive": naive(rows, base, b)}
        if b == SHADOW_BUCKET:
            # fsc-1.2-shadow (Owner 2026-12-18): only eligible rows keep a prediction; forward = observed from the start
            el = [r for r in rows if r.get("eligible") is True]
            fw = [r for r in el if str(r.get("session") or "") >= SHADOW_FROM]
            out[b]["shadow_fsc_1_2"] = {
                "forward": rate(sum(r["hit"] for r in fw), len(fw)),
                "recalculated": {**rate(sum(r["hit"] for r in el if r not in fw), len(el) - len(fw)),
                                 "note_zh": "事后重算，不算前瞻"},
                "no_prediction": sum(1 for r in rows if r.get("eligible") is False)}
    return out


# ------------------------------------------------------------------------------------------------ 4. understanding

def _http(run: dict) -> dict:
    """Actual requests and failures of one run (wxc-bot #145, from 2026-12-21). Older rows: unavailable, never 0."""
    h = run.get("http")
    if not isinstance(h, dict) or not h.get("requests"):
        return {"status": "unavailable"}
    failed = {str(k): int(v) for k, v in (h.get("failed") or {}).items()}
    n, bad = int(h["requests"]), sum(failed.values())
    return {"requests": n, "failed": failed, "failed_share": round(bad / n, 3),
            "note_zh": f"实际请求 {n} 次，其中失败 {bad} 次（{bad}/{n}）"}


def understanding(shadow_daily: list) -> dict:
    """Coverage comes from the newest run that had new records to label. A run with no new records (e.g. only the
    October backlog, 12/17 23:37Z: records 0, coverage null) is not a gap; quota stop and backlog come from the
    newest run of any kind."""
    if not shadow_daily:
        return {"status": "unavailable"}
    last = shadow_daily[-1]
    d = next((r for r in reversed(shadow_daily) if (r.get("records") or 0) > 0), None)
    if d is None:
        return {"status": "unavailable"}
    both, agree = d.get("both_pairs") or 0, d.get("direction_agree") or 0
    # dc-0.6: records that fell back to ce-4 are re-labelled by the next run (`retried`); 12/22 04:05Z left 9, the
    # 23:37Z run retried 9. Count the retries of runs after the coverage run so a healed gap is not reported as open.
    later = shadow_daily[shadow_daily.index(d) + 1:]
    return {"run_at": d.get("run_at"), "latest_run_at": last.get("run_at"), "records": d.get("records"),
            "coverage": d.get("coverage"),
            "quota_stop": last.get("quota_stop") or d.get("quota_stop"), "ce4_fallback": d.get("ce4_fallback"),
            "retried_later": sum(r.get("retried") or 0 for r in later),
            "calls": last.get("calls"),
            # E-28: `calls` counts labels, not requests; a busy server makes one label send up to four requests
            "http": _http(last), "labels_by_model": last.get("models") or {},
            "backlog_remaining": (last.get("backfill") or {}).get("remaining"),
            "agree_with_old_method": {"both_pairs": both, "direction_agree": agree,
                                      "rate": round(agree / both, 3) if both else None}}


# ------------------------------------------------------------------------------------------------ 5. issues

def issues(ov: list, dv: dict, ft: dict, un: dict, fw: list | None = None, views: list | None = None,
           sp: dict | None = None) -> list:
    out = []
    warn = [v for v in ov if v.get("early_warning")]
    if warn:
        out.append({"kind": "view_against_direction", "severity": "watch",
                    "zh": "；".join(f"{view_zh(v)}到今天反方向走了 {abs(v['interim_pp']):.1f} 个百分点，"
                                   f"期限过了 {v['sessions_elapsed']}/{v['horizon']} 个交易日" for v in warn)
                          + "。中间值不算打分，但要查依据是否已经失效。"})
    fw, by_id = fw or [], {v.get("view_id"): v for v in (views or [])}
    fired = [(f, c) for f in fw for c in f["checks"] if c["status"] == "fired"]
    near = [(f, c) for f in fw for c in f["checks"] if c["status"] == "near"]
    if fired:
        out.append({"kind": "falsifier_fired", "severity": "watch",
                    "zh": "；".join(f"{view_zh(by_id[f['view_id']])}自己写的失效条件已经出现：{c['symbol']} 在 {c['fired_on']} "
                                   f"收在 200 日均线上方" for f, c in fired if f["view_id"] in by_id)
                          + "。只记录，不改观点、不提前打分；写新观点时要考虑这个变化。"})
    if near:
        out.append({"kind": "falsifier_near", "severity": "watch",
                    "zh": "；".join(f"{view_zh(by_id[f['view_id']])}的失效条件快到了：{c['symbol']} 离 200 日均线只差 "
                                   f"{abs(c['gap_pct']):.1f}%" for f, c in near if f["view_id"] in by_id) + "。只记录。"})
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
        nv = ((x.get("naive") or {}).get("pooled") or {}).get("rate")
        weak = a.get("rate") is not None and a["rate"] < WEAK_RATE and a["ci95"][1] < 0.5
        if weak and nv is not None and nv <= a["ci95"][1]:
            out.append({"kind": "forward_bucket_like_market", "severity": "watch",
                        "zh": f"前瞻「{b}」20 天到期对了 {a['hits']}/{a['n']} = {a['rate']:.0%}，看着低，但同期不挑选、全部按同一方向猜"
                              f"也只有 {nv:.0%}：主要是行情所致，还不能说明这条规则差，也不能说明它有用。只记录。"})
        elif weak:
            out.append({"kind": "forward_weak_bucket", "severity": "owner_review",
                        "zh": f"前瞻「{b}」一直不准：20 天到期只对了 {a['hits']}/{a['n']} = {a['rate']:.0%}"
                              f"（95% 区间 {a['ci95'][0]:.0%}–{a['ci95'][1]:.0%}）。这类判断的规则要复查，改规则需 Owner 批准。"})
    if sp:
        first = sp["by_date"][GATE_DATES[0]]
        if not first["reachable"]:
            later = [d for d in GATE_DATES[1:] if sp["by_date"][d]["reachable"]]
            out.append({"kind": "sample_pace_short", "severity": "improve",
                        "zh": f"及格线要 {sp['need']} 个到期的 20 日独立观点；现在 {sp['independent_20']} 个。按现行规则"
                              f"（4 个主题、每主题每 {MERGE_SESSIONS} 个交易日最多 1 个），{GATE_DATES[0]} 前最多 "
                              f"{first['ceiling']} 个，" + (f"{later[0]} 前才可能够。" if later else
                              f"{GATE_DATES[-1]} 前最多 {sp['by_date'][GATE_DATES[-1]]['ceiling']} 个，也不够。")
                              + "这是规则上限，实际还要扣掉弃权和没有变化的日子。"})
    if un.get("status") == "unavailable":
        out.append({"kind": "understanding_unavailable", "severity": "fix", "zh": "读不到每日理解的运行记录。"})
    else:
        if (un.get("coverage") or 0) < 0.95 or un.get("quota_stop") or (un.get("ce4_fallback") or 0) > 0:
            fb, rl = un.get("ce4_fallback") or 0, un.get("retried_later") or 0
            healed = fb > 0 and rl >= fb
            out.append({"kind": "understanding_gap", "severity": "watch" if healed else "fix",
                        "zh": f"每日理解覆盖 {un.get('coverage')}，额度停止 {un.get('quota_stop')}，退回旧方法 {fb} 条。"
                              + (f"之后的运行已重试 {rl} 条，缺口已自动补上，只记录。" if healed
                                 else f"之后已重试 {rl} 条，其余等下一次运行重试。" if rl else "")})
    return out


# ------------------------------------------------------------------------------------------------ build

def build(session: str, views: list, outcomes: list, closes: dict, fwd: list, shadow_daily: list) -> dict:
    sessions = sorted(d for d in (closes.get("QQQ") or {}) if d <= session)
    ov = open_views(views, outcomes, closes, session)
    dv = diversity(views, session, sessions)
    ft = forward_trend(fwd, session, sessions)
    un = understanding(shadow_daily)
    fw = falsifier_watch(views, ov, closes, session)
    sp = sample_pace(views, session)
    on = [v for v in ov if "on_track" in v]
    return {"version": VERSION, "session": session, "production_use": False,
            "note_zh": "每日自查：中间值只用来提前发现问题，不算打分；打分仍按观点合同和及格线。",
            "open_views": {"count": len(on), "on_track": sum(v["on_track"] for v in on),
                           "early_warning": sum(v["early_warning"] for v in on), "items": ov},
            "falsifiers": {"note_zh": "按观点自己写的失效条件逐条核对；只记录，不改观点、不算打分",
                           "fired": sum(c["status"] == "fired" for f in fw for c in f["checks"]),
                           "near": sum(c["status"] == "near" for f in fw for c in f["checks"]),
                           "outcome_only": sum(outcome_only(f) for f in fw),
                           "outcome_only_note_zh": OUTCOME_ONLY_NOTE_ZH,
                           "items": fw},
            "sample_pace": sp,
            "diversity": dv, "forward_20d": ft, "understanding": un, "issues": issues(ov, dv, ft, un, fw, views, sp)}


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
                                "independent_20": (check.get("sample_pace") or {}).get("independent_20"),
                                "falsifiers": {k: (check.get("falsifiers") or {}).get(k) for k in ("fired", "near")},
                                "fwd_recent": {b: x["last_20_sessions"].get("rate") for b, x in ft.items()},
                                "understanding_coverage": check["understanding"].get("coverage"),
                                "issues": [i["kind"] for i in check["issues"]]}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    sys.exit(0)
