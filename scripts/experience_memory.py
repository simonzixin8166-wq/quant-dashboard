#!/usr/bin/env python3
"""Experience memory v0 ("总结" step of the learning loop): what happened after similar situations.

Design: Claude project claude/research/experience_memory_v0_design_2026-12-14.md (W50 gap 1).

For each learning-loop topic it builds at most a few short, factual summaries from outcomes that had already
matured on or before the session (the loop writes its views after that session's close), so a view can cite
"memory:..." evidence. It reads only append-only ledgers the system already keeps; no network, no Gemini call.

Rules (design §3):
  - only outcomes matured on or before `session` (the newest matured date is recorded per item);
  - fewer than MIN_N outcomes -> the count only, no rate, no mean;
  - genuine forward and after-the-fact reconstruction are never mixed; every item says which it is;
  - facts only ("n times, k up"), never "so buy / sell";
  - the snapshot is deterministic for a given session and ledgers, and its sha256 is logged.

v0 writes the snapshot only. Feeding it to the loop's prompt starts as a shadow arm (design §4, from 12/22).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import trading_calendar as tc  # noqa: E402

VERSION = "em-0.2"   # 0.2 (12/23): n counts independent (non-overlapping) windows everywhere, not overlapping daily rows;
#                      memory:self reads the ledger learning_loop.score really writes (view_id, matured_on)
MERGE_SESSIONS = 10            # pass_gate_v1 §2: same topic and direction within 10 sessions is one view
MIN_N = 20                     # pass_gate_v1 §5: fewer than 20 matured -> count only
ARCHIVE = ROOT / "research" / "archive"
EVENTS = ROOT / "research" / "macro_events" / "event_outcome_records"
OUT_DIR = ROOT / "research" / "learning_loop" / "memory"
PRICES = ROOT / "data" / "history" / "stooq_watchlist.zip"

SEMIS = {"NVDA", "AMD", "AVGO", "TSM", "MU", "SMH", "SOXX"}
# which kinds of memory bear on which topic (learning_loop.TOPICS)
TOPIC_SOURCES = {
    "nasdaq": ("macro", "event", "self", "replay"),
    "rates_tech": ("macro", "event", "self", "replay"),
    "ai_semis": ("fwd", "self", "replay"),
    "gold": ("self", "replay"),
}
# symbol / benchmark per topic; must match learning_loop.TOPICS (a test checks it)
TOPIC_PAIRS = {"nasdaq": ("QQQ", "CASH"), "ai_semis": ("SMH", "QQQ"), "rates_tech": ("QQQ", "SPY"), "gold": ("GLD", "CASH")}
REPLAY_HORIZONS = (20, 60)
RET60_BUCKETS = ((-1e9, -0.20, "60 天跌超 20%"), (-0.20, -0.10, "60 天跌 10%–20%"),
                 (-0.10, 0.0, "60 天跌 0–10%"), (0.0, 1e9, "60 天上涨"))


def read_jsonl(p: Path) -> list:
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def wilson(k: int, n: int, z: float = 1.96) -> list:
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(c - h, 3), round(c + h, 3)]


def summarise(rets: list, ups: int, last: str) -> dict:
    """Count always; rate, interval and mean only from MIN_N on."""
    n = len(rets)
    out = {"n": n, "latest_matured": last}
    if n >= MIN_N:
        out.update({"up": ups, "up_rate": round(ups / n, 3), "up_rate_ci95": wilson(ups, n),
                    "mean_return_pct": round(sum(rets) / n, 2)})
    else:
        out["note_zh"] = f"样本不足 {MIN_N}，只给数量"
    return out


def independent(rows: list, start: str, end: str, key=lambda r: None) -> list:
    """Rows whose [start, end] windows do not overlap, per key, oldest first. Daily rows with a 20-session outcome
    share up to 19 of 20 sessions: on 12/22 "SPY up 3/23" was two market stretches, shown with a 23-sample interval."""
    out, busy = [], {}
    for r in sorted((r for r in rows if r.get(start) and r.get(end)), key=lambda r: (r[start], r[end], str(key(r)))):
        if r[start] >= busy.get(key(r), ""):
            out.append(r)
            busy[key(r)] = r[end]
    return out


# ------------------------------------------------------------------------------------------------ sources

def macro_items(session: str) -> list:
    """Same macro regime as the newest observation known at `session`: SPY over the next 20 sessions (genuine forward).

    The full six-part key rarely repeats within a few months (n=0 on 2026-12-11), so when it has fewer than MIN_N
    matured outcomes the match falls back to the rates and real-yield parts only, and the item says so."""
    obs = [o for o in read_jsonl(ARCHIVE / "macro_regime_observations.jsonl") if o.get("as_of", "") <= session]
    if not obs:
        return []
    cur = max(obs, key=lambda o: o["as_of"])
    key = cur.get("regime_key") or ""
    rows = [r for r in read_jsonl(ARCHIVE / "macro_regime_outcomes.jsonl")
            if r.get("horizon_sessions") == 20 and r.get("horizon_end", "9") <= session
            and r.get("spy_return_pct") is not None]
    match, level = [r for r in rows if r.get("regime_key") == key], "full"
    if len(match) < MIN_N:
        short = "|".join(key.split("|")[:2])
        match, level, key = [r for r in rows if "|".join(r.get("regime_key", "").split("|")[:2]) == short], "rates_real_yield", short
    raw, match = len(match), independent(match, "as_of", "horizon_end")
    rets = [r["spy_return_pct"] for r in match]
    s = summarise(rets, sum(1 for x in rets if x > 0), max((r["horizon_end"] for r in match), default=None))
    what = ("宏观状态与今天相同" if level == "full" else "利率和实际利率状态与今天相同") + f"（{key}）时，之后 20 个交易日 SPY 的表现"
    return [{"id": f"memory:macro:{key}:20", "kind": "genuine_forward", "match": level, "what_zh": what,
             "regime_as_of": cur["as_of"], "overlapping_rows": raw,
             "note_overlap_zh": "n 只数互不重叠的观察期；重叠的逐日记录不算新证据", **s}]


def expectations() -> dict:
    """decision bucket -> what the forward contract expects (fsc-1.0), e.g. 等待修复 -> underperform_qqq."""
    p = ROOT / "config" / "forward_scoring_contract.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if isinstance(v, dict) and "expect" in v:
                    out[k] = v["expect"]
                else:
                    walk(v)
    walk(d)
    return out


EXPECT_ZH = {"underperform_qqq": "预期跑输 QQQ", "outperform_qqq": "预期跑赢 QQQ"}


def fwd_items(session: str) -> list:
    """Semiconductor names in the daily forward ledger: 20-session hit by decision bucket (genuine forward only).
    A name stays in a bucket for many days, so only non-overlapping windows per name count."""
    by, exp = {}, expectations()
    for r in read_jsonl(ARCHIVE / "forward_outcomes.jsonl"):
        if (r.get("group") != "genuine_forward" or r.get("h") != 20 or r.get("symbol") not in SEMIS
                or r.get("hit") not in (True, False) or r.get("matures_on", "9") > session):
            continue
        by.setdefault(r.get("decision") or "?", []).append(r)
    out = []
    for dec in sorted(by):
        raw, rows = by[dec], independent(by[dec], "session", "matures_on", key=lambda r: r["symbol"])
        if not rows:
            continue
        rets = [100 * (r.get("excess_vs_qqq") or 0) for r in rows]
        s = summarise(rets, sum(1 for r in rows if r["hit"]), max(r["matures_on"] for r in rows))
        if "up" in s:   # for this source "up" means the bucket's call was right
            s["hit"], s["hit_rate"], s["hit_rate_ci95"] = s.pop("up"), s.pop("up_rate"), s.pop("up_rate_ci95")
            s["mean_excess_vs_qqq_pct"] = s.pop("mean_return_pct")
        e = EXPECT_ZH.get(exp.get(dec), exp.get(dec) or "预期未登记")
        out.append({"id": f"memory:fwd:semis:{dec}:20", "kind": "genuine_forward",
                    "what_zh": f"半导体个股被系统归为「{dec}」（{e}）后，20 个交易日这个预期对了几次",
                    "distinct_symbols": len({r["symbol"] for r in rows}),
                    "overlapping_rows": len(raw),
                    "note_overlap_zh": "n 按每只股票互不重叠的观察期计；同一时期的几只半导体仍会同涨同跌", **s})
    return out


def event_items(session: str) -> list:
    """Each released CPI/PPI: QQQ from the day before release to the newest checkpoint known at `session`."""
    out = []
    for p in sorted(EVENTS.glob("*.jsonl")) if EVENTS.exists() else []:
        rows = [r for r in read_jsonl(p) if r.get("session", "9") <= session]
        base = next((r for r in rows if r.get("checkpoint") == "T-1"), None)
        after = [r for r in rows if r.get("checkpoint", "").startswith("T") and r.get("checkpoint") != "T-1"]
        if not base or not after:
            continue
        last = max(after, key=lambda r: r["session"])
        q0, q1 = base["market"]["closes"].get("QQQ"), last["market"]["closes"].get("QQQ")
        if not q0 or not q1:
            continue
        out.append({"id": f"memory:event:{base['event']}", "kind": "genuine_record",
                    "what_zh": f"{base['event']} 发布前一天到 {last['checkpoint']}（{last['session']}）QQQ 的变化",
                    "qqq_change_pct": round(100 * (q1 / q0 - 1), 2), "checkpoint": last["checkpoint"],
                    "latest_matured": last["session"], "n": 1, "note_zh": "单次事件，只是事实，不是规律"})
    return out[-3:]


def self_items(session: str, topic: str) -> list:
    """The system's own matured views on this topic (from 2027-01-11 on); empty until then. Outcome rows carry only
    view_id and matured_on (learning_loop.score), so topic, direction and session come from the views ledger.
    Repeats within MERGE_SESSIONS count once and restated views never count, as in pass_gate_v1 §2."""
    views = {v["view_id"]: v for v in read_jsonl(ARCHIVE / "system_views.jsonl") if v.get("topic") == topic}
    got = sorted(((views[r["view_id"]], r) for r in read_jsonl(ARCHIVE / "system_view_outcomes.jsonl")
                  if r.get("view_id") in views and r.get("status") == "matured" and not r.get("restated")
                  and r.get("attested_forward") and (r.get("matured_on") or "9") <= session), key=lambda x: x[0]["session"])
    rows, last = [], {}
    for v, r in got:
        prev = last.get(v["direction"])
        if prev is None or len(tc.sessions_between(prev, v["session"])) >= MERGE_SESSIONS:
            rows.append(r)
        last[v["direction"]] = v["session"]
    if not rows:
        return []
    s = summarise([0.0] * len(rows), sum(1 for r in rows if r["hit"]), max(r["matured_on"] for r in rows))
    for k in ("mean_return_pct",):
        s.pop(k, None)
    if "up" in s:
        s["hit"], s["hit_rate"], s["hit_rate_ci95"] = s.pop("up"), s.pop("up_rate"), s.pop("up_rate_ci95")
    return [{"id": f"memory:self:{topic}", "kind": "genuine_forward",
             "what_zh": "系统自己在这个主题上已到期观点的打分", **s}]


def load_closes(path: Path | None = None) -> dict:
    """Canonical daily closes (the same Stooq archive the learning loop reads); missing archive -> {}."""
    path = path or PRICES
    out = {}
    try:
        z = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile):
        return out
    with z:
        for s in {x for pair in TOPIC_PAIRS.values() for x in pair if x != "CASH"}:
            name = f"{s.lower()}_us_d.csv"
            if name in z.namelist():
                out[s] = {r["Date"]: float(r["Close"]) for r in csv.DictReader(io.TextIOWrapper(z.open(name), encoding="utf-8"))
                          if r.get("Close") not in (None, "", "null")}
    return out


def _bucket(r60: float) -> str:
    return next(label for lo, hi, label in RET60_BUCKETS if lo <= r60 < hi)


def _state(series: dict, days: list, i: int):
    """(below SMA200, 60-day return bucket) at days[i], or None without 200 sessions of history."""
    if i < 200:
        return None
    c = series[days[i]]
    sma = sum(series[d] for d in days[i - 199:i + 1]) / 200
    return c < sma, _bucket(c / series[days[i - 60]] - 1)


def replay_items(session: str, topic: str, closes: dict) -> list:
    """After-the-fact reconstruction (W51 daily check, one_way_views): on past days when the topic's symbol was in the
    same trend state as at `session` (below / above its 200-day average and the same 60-day return bucket), how
    often did it beat its benchmark over the next 20 / 60 sessions? Only windows that ended on or before `session`.
    Windows are taken without overlap (after a match the next H sessions are skipped), so n counts independent
    windows. This is history, not forward evidence: it is labelled 事后重建 and never mixed with genuine forward."""
    sym, bench = TOPIC_PAIRS[topic]
    s = closes.get(sym) or {}
    b = closes.get(bench) or {} if bench != "CASH" else None
    days = [d for d in sorted(s) if d <= session]
    if not days or days[-1] != session or (b is not None and session not in b):
        return []
    now = _state(s, days, len(days) - 1)
    if now is None:
        return []
    below, bucket = now
    out = {"id": f"memory:replay:{topic}:{'below' if below else 'above'}_sma200:{bucket}",
           "kind": "replay_reconstruction",
           "what_zh": (f"事后重建：过去 {sym} {'低于' if below else '高于'} 200 日均线、且{bucket}时，之后 "
                       + "/".join(str(h) for h in REPLAY_HORIZONS) + " 个交易日"
                       + (f"跑赢 {bench} 的次数" if b is not None else "上涨的次数")),
           "symbol": sym, "benchmark": bench, "history_from": days[0],
           "note_zh": "历史回放，分量低于真实前瞻；观察期不重叠，n 是独立窗口数；只是事实，不是结论"}
    for h in REPLAY_HORIZONS:
        rets, last, i = [], None, 200
        while i + h < len(days):
            st = _state(s, days, i)
            d0, d1 = days[i], days[i + h]
            if st == now and (b is None or (d0 in b and d1 in b)):
                r = s[d1] / s[d0] - 1 - ((b[d1] / b[d0] - 1) if b is not None else 0.0)
                rets.append(round(100 * r, 4))
                last = d1
                i += h
            else:
                i += 1
        out[f"h{h}"] = summarise(rets, sum(1 for x in rets if x > 0), last)
    return [out]


# ------------------------------------------------------------------------------------------------ build

def build(session: str, closes: dict | None = None) -> dict:
    shared = {"macro": macro_items(session), "fwd": fwd_items(session), "event": event_items(session)}
    closes = load_closes() if closes is None else closes
    topics = {}
    for topic, kinds in TOPIC_SOURCES.items():
        items = []
        for k in kinds:
            if k == "self":
                items += self_items(session, topic)
            elif k == "replay":
                items += replay_items(session, topic, closes)
            else:
                items += shared[k]
        topics[topic] = items
    body = {"version": VERSION, "session": session, "min_n": MIN_N, "topics": topics,
            "production_use": False, "rules_zh": "只用该交易日收盘前已到期的结果；样本不足 20 只给数量；只给事实，不给买卖结论；历史回放标「事后重建」，不与真实前瞻混算"}
    body["sha256"] = hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return body


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--now", help="UTC ISO time (tests)")
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    a = ap.parse_args(argv)
    now = datetime.fromisoformat(a.now.replace("Z", "+00:00")) if a.now else datetime.now(timezone.utc)
    session = tc.expected_latest_completed_session(now).isoformat()
    snap = build(session)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "latest.json").write_text(json.dumps(snap, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    log = out / "snapshots.jsonl"
    seen = {(r["session"], r["sha256"]) for r in read_jsonl(log)}
    if (session, snap["sha256"]) not in seen:
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"session": session, "sha256": snap["sha256"], "version": VERSION,
                                "items": sum(len(v) for v in snap["topics"].values())}) + "\n")
    print(f"::notice title=Experience memory::{session} items="
          + ",".join(f"{k}:{len(v)}" for k, v in snap["topics"].items()) + f" sha={snap['sha256'][:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
