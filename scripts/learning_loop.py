#!/usr/bin/env python3
"""Daily learning loop v0 (Owner 2026-12-04, design: Claude project claude/research/learning_loop_design_v0_2026-12-04.md).

look -> think -> check, in the back end only. Shadow: production_use=false, never on the homepage, never an alert,
never an order, never a threshold. Learning state stays UNPROVEN / FINAL=NO.

  plan   up to 3 of 4 topics per session (Nasdaq, AI semis, rates vs tech, gold), only when something changed
         (large move, drawdown-type change, author stance shift) or a view of that topic matured; otherwise nothing.
  look   only data MyAlpha already holds: Stooq closes, FRED macro context, drawdown type, Gemini-understood author
         claims (wxc-bot), and this loop's own matured outcomes ("what happened in similar cases").
  think  one Gemini call per topic: a falsifiable view (direction vs a benchmark, 20 or 60 sessions, evidence ids,
         what would prove it wrong) followed by its own red-team pass in the same call; abstain when unsure.
  record append-only research/archive/system_views.jsonl with hashes; attested_forward only when captured before the
         next session opens. A view whose only evidence is one author's same-direction claim is marked restated.
  check  matured views are scored under the frozen contract config/system_view_contract.json (hash-pinned): price
         return of symbol minus benchmark from the canonical close archive; rates are reported only from n >= 20.

Quota (Owner 2026-12-04): new-content understanding first, this loop second (<= LOOP_CALLS), images third, old backlog
last. The loop runs live only after wxc-bot's daily understanding run of the same Pacific quota day finished without a
quota stop and left room under the shared daily cap (Owner 2026-12-09: the loop goes first; busy answers no longer block); otherwise it records a skipped day and
never makes it up later. Dry run (default, LEARNING_LOOP_LIVE unset) never calls Gemini: it writes nothing to the
ledger and only reports what it would do.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import sys
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import trading_calendar as tc  # noqa: E402

ARCHIVE = ROOT / "data" / "history" / "stooq_watchlist.zip"
MACRO = ROOT / "docs" / "research" / "macro_context.json"
REGIME_HIST = ROOT / "research" / "regime" / "drawdown_regime_history.jsonl"
CONTRACT = ROOT / "config" / "system_view_contract.json"
VIEWS = ROOT / "research" / "archive" / "system_views.jsonl"
OUTCOMES = ROOT / "research" / "archive" / "system_view_outcomes.jsonl"
STATUS = ROOT / "research" / "learning_loop" / "status.json"
MEMORY_DIR = ROOT / "research" / "learning_loop" / "memory"
# experience memory shadow arm (design claude/research/experience_memory_v0_design_2026-12-14.md, section 4): the same
# topic again with the day's memory snapshot in the prompt; separate file, never counted by pass_gate_v1
SHADOW_VIEWS = ROOT / "research" / "archive" / "system_views_memory_shadow.jsonl"
SHADOW_OUTCOMES = ROOT / "research" / "archive" / "system_view_outcomes_memory_shadow.jsonl"
MEMORY_SHADOW = os.getenv("LEARNING_LOOP_MEMORY_SHADOW", "1") == "1"   # one setting rolls it back
CLAIMS_URL = "https://raw.githubusercontent.com/simonzixin8166-wq/wxc-bot/main/state/author_claims_hp.json"
SHADOW_DAILY_URL = "https://raw.githubusercontent.com/simonzixin8166-wq/wxc-bot/main/research/shadow/gemini_shadow_daily.jsonl"
CHECK_DIR = ROOT / "research" / "learning_loop"
ARCHIVE_DIR = ROOT / "research" / "archive"
SHADOW_URL = "https://raw.githubusercontent.com/simonzixin8166-wq/wxc-bot/main/research/shadow/gemini_shadow_daily.jsonl"
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"
MODEL = os.getenv("LEARNING_LOOP_MODEL", "gemini-3.5-flash")
VERSION = "learning-loop-0.1"
ET, PT = ZoneInfo("America/New_York"), ZoneInfo("America/Los_Angeles")
LOOP_CALLS = int(os.getenv("LEARNING_LOOP_CALLS", "3"))
DAILY_CAP = int(os.getenv("GEMINI_DAILY_CAP", "20"))
MAX_TOPICS = 3

TOPICS = {
    "nasdaq": {"zh": "纳指走势", "symbol": "QQQ", "benchmark": "CASH", "authors": {"QQQ", "QQQM", "TQQQ", "QLD", "NDX"}},
    "ai_semis": {"zh": "AI 半导体", "symbol": "SMH", "benchmark": "QQQ", "authors": {"SMH", "SOXX", "SOXL", "NVDA", "AMD", "AVGO", "TSM", "MU"}},
    "rates_tech": {"zh": "利率与科技股", "symbol": "QQQ", "benchmark": "SPY", "authors": {"TLT", "TMF", "QQQ"}},
    "gold": {"zh": "黄金", "symbol": "GLD", "benchmark": "CASH", "authors": {"GLD", "GLDM", "IAU", "GOLD", "XAUUSD"}},
}
BULL = {"bullish", "buy", "add", "hold"}
BEAR = {"bearish", "sell", "trim", "avoid"}


# ----------------------------------------------------------------------------------------------- inputs

def sha(obj) -> str:
    b = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(b).hexdigest()


def load_closes(archive: Path = ARCHIVE, symbols=("QQQ", "SPY", "SMH", "GLD", "TLT")) -> dict:
    out = {}
    with zipfile.ZipFile(archive) as z:
        for s in symbols:
            name = f"{s.lower()}_us_d.csv"
            if name not in z.namelist():
                continue
            out[s] = {r["Date"]: float(r["Close"]) for r in csv.DictReader(io.TextIOWrapper(z.open(name), encoding="utf-8"))
                      if r.get("Close") not in (None, "", "null")}
    return out


def read_jsonl(path: Path) -> list:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def ret(series: dict, day: str, n: int):
    ds = [d for d in sorted(series) if d <= day]
    if len(ds) <= n:
        return None
    return series[ds[-1]] / series[ds[-1 - n]] - 1


def price_facts(closes: dict, sym: str, day: str) -> dict | None:
    s = closes.get(sym) or {}
    ds = [d for d in sorted(s) if d <= day]
    if not ds or ds[-1] != day or len(ds) < 252:
        return None
    last = s[day]
    sma200 = sum(s[d] for d in ds[-200:]) / 200
    hi = max(s[d] for d in ds[-252:])
    return {"close": round(last, 4), "ret_1": round(ret(s, day, 1), 4), "ret_5": round(ret(s, day, 5), 4), "ret_20": round(ret(s, day, 20), 4),
            "ret_60": round(ret(s, day, 60), 4), "vs_sma200": round(last / sma200 - 1, 4),
            "from_52w_high": round(last / hi - 1, 4)}


def author_signal(claims: list, tickers: set, day: str, days: int = 7) -> dict:
    """Net author stance on a topic's tickers over the last `days` calendar days (Gemini-understood claims only)."""
    d0 = date.fromisoformat(day).toordinal() - days
    bull = bear = 0
    authors = {"bull": set(), "bear": set()}
    for c in claims or []:
        if str(c.get("symbol") or "").upper() not in tickers:
            continue
        pub = str(c.get("published_at") or "")[:10]
        try:
            if date.fromisoformat(pub).toordinal() < d0 or pub > day:
                continue
        except ValueError:
            continue
        st = str(c.get("stance") or "").lower()
        if st in BULL:
            bull += 1
            authors["bull"].add(c.get("author"))
        elif st in BEAR:
            bear += 1
            authors["bear"].add(c.get("author"))
    return {"bullish": bull, "bearish": bear, "bull_authors": len(authors["bull"]), "bear_authors": len(authors["bear"])}


def regime_change(hist: list) -> dict:
    rows = [r for r in hist if r.get("type")]
    if not rows:
        return {"type": None, "changed": False}
    cur = rows[-1]["type"]
    prev = rows[-2]["type"] if len(rows) > 1 else cur
    return {"type": cur, "label_zh": rows[-1].get("label_zh"), "changed": cur != prev}


def macro_facts(macro: dict) -> dict:
    out = {}
    for k, v in ((macro or {}).get("series") or {}).items():
        lt = v.get("latest") or {}
        out[k] = {"value": lt.get("value"), "date": lt.get("date"), "chg_20": (v.get("changes") or {}).get("20")}
    return {"series": out, "regime": {k: v for k, v in ((macro or {}).get("regime") or {}).items() if k != "components"}}


# ----------------------------------------------------------------------------------------------- plan

def plan(topic_ctx: dict, matured_topics: set, limit=MAX_TOPICS) -> list:
    """Topics worth a look today, highest score first, at most `limit` (None = all); empty when nothing changed."""
    picks = []
    for key, c in topic_ctx.items():
        p = c.get("price")
        if not p:
            continue
        score, why = 0, []
        if abs(p.get("ret_1") or 0) >= 0.03:
            # 2026-12-04: SMH -6.1% in one day left the 5-day change near zero and the topic was not picked
            score += 2; why.append(f"单日涨跌 {p['ret_1']:+.1%}")
        if abs(p["ret_5"]) >= 0.03:
            score += 2; why.append(f"5 日涨跌 {p['ret_5']:+.1%}")
        if abs(p["ret_20"]) >= 0.08:
            score += 1; why.append(f"20 日涨跌 {p['ret_20']:+.1%}")
        a = c.get("authors") or {}
        if a.get("bull_authors", 0) >= 2 and a.get("bear_authors", 0) >= 2:
            score += 1; why.append("博主看法分歧")
        if c.get("regime", {}).get("changed"):
            score += 2; why.append("下跌类型改变")
        if key in matured_topics:
            score += 1; why.append("有观点今天到期")
        if score:
            picks.append((score, key, why))
    picks.sort(key=lambda x: (-x[0], x[1]))
    return [{"topic": k, "score": s, "why_zh": w} for s, k, w in picks[:limit]]


RECENT_VIEW_SESSIONS = 10     # pass_gate_v1 §2: same topic and direction within 10 sessions counts as one view


def open_recent_topics(views: list, session: str, regime_changed: bool) -> dict:
    """Topics with a view written fewer than RECENT_VIEW_SESSIONS sessions before `session` -> that view's session.

    2026-12-09/10/11: ai_semis wrote "SMH underperforms QQQ" three days running from the same trend facts. Under
    pass_gate_v1 those merge into one independent view, so the two extra calls added nothing but quota. A topic is
    looked at again once its last view is 10 sessions old, or at once when the drawdown type changes."""
    if regime_changed:
        return {}
    out = {}
    for v in views:
        if v.get("decision") != "view" or not v.get("session") or v["session"] >= session:
            continue
        if len(tc.sessions_between(v["session"], session)) < RECENT_VIEW_SESSIONS:
            out[v["topic"]] = max(out.get(v["topic"], ""), v["session"])
    return out


# Periodic review (W52 gap 1): from 12/14 to 12/24 the loop wrote nothing for 10 sessions because a topic is looked
# at only after a large move (plan) and then not again for 10 sessions. A topic not looked at (view OR abstention)
# for RECENT_VIEW_SESSIONS sessions is looked at once, even in a quiet market, so each topic gets a view or an
# explicit abstention about every 10 sessions. At most PERIODIC_PER_DAY such topics a day, after the scored ones, so
# the memory shadow arm keeps room inside LOOP_CALLS. LEARNING_LOOP_PERIODIC=0 rolls it back.
PERIODIC = os.getenv("LEARNING_LOOP_PERIODIC", "1") != "0"
STALE_GUARD = os.getenv("LEARNING_LOOP_STALE_GUARD", "1") != "0"
PERIODIC_PER_DAY = 1


def last_looked(views: list, session: str) -> dict:
    """topic -> latest session before `session` with any decision (view or abstention)."""
    out = {}
    for v in views:
        s = v.get("session")
        if v.get("topic") and s and s < session:
            out[v["topic"]] = max(out.get(v["topic"], ""), s)
    return out


def periodic_picks(ctxs: dict, views: list, session: str, taken: set) -> list:
    """Topics due for a periodic look today (oldest first), at most PERIODIC_PER_DAY; none when switched off."""
    if not PERIODIC or any(v.get("session") == session for v in views):
        return []  # a later run for a session that already wrote something adds no periodic look (late duplicate Daily)
    looked = last_looked(views, session)
    due = []
    for key, c in ctxs.items():
        if key in taken or not c.get("price"):
            continue
        last = looked.get(key)
        if last is None or len(tc.sessions_between(last, session)) >= RECENT_VIEW_SESSIONS:
            due.append((last or "", key))
    due.sort()
    return [{"topic": k, "score": 0, "periodic": True,
             "why_zh": [f"定期复查：上次看是 {last or '从未'}，已满 {RECENT_VIEW_SESSIONS} 个交易日（行情没有大变化也看一次，证据不够就弃权）"]}
            for last, k in due[:PERIODIC_PER_DAY]]


def select_topics(ctxs: dict, matured_topics: set, views: list, session: str, regime_changed: bool):
    """(picks, deferred) for today. MAX_TOPICS is applied AFTER dropping topics already written today or within
    RECENT_VIEW_SESSIONS, so a deferred topic never takes the slot of one that may be written (2026-12-24 daily
    improvement check: with all four topics moving, three deferred ones would have crowded out the fourth).
    Scored topics come first; a periodic review (see PERIODIC) only fills a slot they leave free."""
    picks = plan(ctxs, matured_topics, limit=None)
    picks += periodic_picks(ctxs, views, session, {p["topic"] for p in picks})
    done_today = {(v.get("session"), v.get("topic")) for v in views}
    picks = [p for p in picks if (session, p["topic"]) not in done_today]
    recent = open_recent_topics(views, session, regime_changed)
    deferred = [{"topic": p["topic"], "reason_zh": f"{recent[p['topic']]} 已写过同主题观点，不到 "
                 f"{RECENT_VIEW_SESSIONS} 个交易日，按及格线会合并成同一个观点，不重复写"}
                for p in picks if p["topic"] in recent]
    picks = [p for p in picks if p["topic"] not in recent][:MAX_TOPICS]
    return picks, deferred


# ----------------------------------------------------------------------------------------------- think

def prompt_for(topic: str, ctx: dict, contract: dict) -> str:
    t = TOPICS[topic]
    ids = sorted(evidence_ids(ctx))
    bench = "cash (absolute return)" if t["benchmark"] == "CASH" else t["benchmark"]
    return (
        "You are MyAlpha's research analyst. Form at most ONE falsifiable view, or abstain. Use only the facts below; "
        "do not invent data. Cite evidence only by the ids listed below.\n"
        f"Topic: {t['zh']} ({topic}). Instrument: {t['symbol']}. Benchmark: {bench}.\n"
        f"Allowed horizons (NYSE sessions): {contract['rules']['horizons_sessions']}.\n"
        f"Scoring is fixed in advance and is the only test of the view: at the close of the horizon's last session, "
        f"relative_return = ({t['symbol']} close / start close - 1) - "
        f"({'0' if t['benchmark'] == 'CASH' else t['benchmark'] + ' close / start close - 1'}); 'outperform' is right "
        "if relative_return > 0, 'underperform' if it is < 0. So invalidation_zh must state exactly that condition in "
        "plain words; do not add other conditions (moving-average crossings, rate moves, intermediate prices).\n"
        f"Facts (JSON): {json.dumps(ctx, ensure_ascii=False, sort_keys=True)}\n"
        f"Evidence ids you may cite (exact strings, e.g. price:ret_60 means facts.price.ret_60): {json.dumps(ids)}\n"
        "Steps: 1) draft a view: direction 'outperform' or 'underperform' versus the benchmark over one horizon, the "
        "evidence ids, what would prove it wrong (a checkable condition), confidence low/medium/high. 2) red-team it: "
        "list the strongest counter-argument; if it is fatal, abstain. Abstain whenever evidence is thin or mixed, or "
        "when the only support is author opinions.\n"
        "Answer JSON only: {\"decision\":\"view\"|\"abstain\",\"direction\":...,\"horizon\":...,\"evidence\":[...],"
        "\"invalidation_zh\":...,\"confidence\":...,\"reason_zh\":...,\"red_team_zh\":...,\"abstain_reason_zh\":...}. "
        "Write the *_zh fields in plain Chinese, one or two sentences each."
    )


def memory_prompt(base: str, items: list) -> str:
    """The production prompt plus the matured experience-memory items for this topic (facts only)."""
    block = ("Experience memory (matured outcomes MyAlpha already holds; each item is a fact, not a conclusion). "
             "kind=genuine_forward and genuine_record were captured before the outcome; kind=replay_reconstruction is "
             "after-the-fact history and weighs less. n < 20 means count only. You may cite these ids too, but a view "
             "must also cite at least one of today's facts; memory alone is not enough.\n"
             f"Memory (JSON): {json.dumps(items, ensure_ascii=False, sort_keys=True)}\n")
    return base.replace("Steps: 1)", block + "Steps: 1)", 1)


def validate_memory(ans, contract: dict, today_ids: set, memory_ids: set) -> dict:
    """Shadow view: same checks, memory ids allowed as evidence, but at least one of today's ids (design rule 5)."""
    v = validate(ans, contract, today_ids | memory_ids)
    if v["decision"] == "view":
        if not [e for e in v["evidence"] if e in today_ids]:
            return {"decision": "abstain", "abstain_reason_zh": "只引用了经验记忆，没有当天依据"}
        v["memory_cited"] = [e for e in v["evidence"] if e in memory_ids]
    return v


def validate(ans, contract: dict, evidence_ids: set) -> dict:
    """A view only when every required field is present and valid; anything else is an abstention with a reason."""
    if not isinstance(ans, dict):
        return {"decision": "abstain", "abstain_reason_zh": "模型无有效回答"}
    if ans.get("decision") != "view":
        return {"decision": "abstain", "abstain_reason_zh": str(ans.get("abstain_reason_zh") or "证据不足，弃权")[:300],
                "red_team_zh": str(ans.get("red_team_zh") or "")[:300]}
    ev = [e for e in ans.get("evidence") or [] if e in evidence_ids]
    problems = []
    if ans.get("direction") not in ("outperform", "underperform"):
        problems.append("方向无效")
    if ans.get("horizon") not in contract["rules"]["horizons_sessions"]:
        problems.append("期限无效")
    if not ev:
        problems.append("没有可核对的依据")
    if not str(ans.get("invalidation_zh") or "").strip():
        problems.append("没写什么情况算错")
    if ans.get("confidence") not in ("low", "medium", "high"):
        problems.append("把握程度无效")
    if problems:
        return {"decision": "abstain", "abstain_reason_zh": "回答不完整：" + "、".join(problems)}
    return {"decision": "view", "direction": ans["direction"], "horizon": ans["horizon"], "evidence": ev,
            "invalidation_zh": str(ans["invalidation_zh"])[:300], "confidence": ans["confidence"],
            "reason_zh": str(ans.get("reason_zh") or "")[:400], "red_team_zh": str(ans.get("red_team_zh") or "")[:300]}


def restated(view: dict, ctx: dict) -> bool:
    """Same direction as the author crowd and no evidence other than author claims -> a restatement, not a judgment."""
    ev = view.get("evidence") or []
    if not ev or any(not e.startswith("author:") for e in ev):
        return False
    a = ctx.get("authors") or {}
    crowd = "outperform" if a.get("bullish", 0) > a.get("bearish", 0) else "underperform"
    return view["direction"] == crowd


# Google's changelog (2026-10-08): gemini-3.5-flash is deprecated and its requests are routed to gemini-3.6-flash, so the
# requested model is not proof of who answered. Every view records the name the response itself gives (None if absent).
SERVED = {"model": None}
BUSY_RETRY_WAIT = 45          # seconds; a 5xx is the server being busy, not a used call


def call_gemini(prompt: str, key: str, post=None, sleep=None):
    """Returns (answer|None, status). One attempt, plus one retry only after a busy 5xx answer (Owner 2026-12-09:
    busy days kept skipping the loop; a 5xx is not a successful call, so the retry does not double-spend)."""
    import time as _t
    post, sleep = post or _post, sleep or _t.sleep
    ans, st = _call_once(prompt, key, post)
    if isinstance(st, int) and 500 <= st < 600:
        sleep(BUSY_RETRY_WAIT)
        ans, st = _call_once(prompt, key, post)
    return ans, st


def _call_once(prompt: str, key: str, post):
    SERVED["model"] = None
    try:
        code, body = post(ENDPOINT, {"model": MODEL, "input": [{"type": "text", "text": prompt}]},
                          {"x-goog-api-key": key, "Content-Type": "application/json"})
    except Exception as e:  # noqa: BLE001
        return None, type(e).__name__
    if code != 200:
        return None, code
    SERVED["model"] = (body.get("model") or body.get("modelVersion")) if isinstance(body, dict) else None
    texts = []

    def walk(x):
        if isinstance(x, dict):
            if isinstance(x.get("text"), str):
                texts.append(x["text"])
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(body)
    joined = "\n".join(texts)
    s, e = joined.find("{"), joined.rfind("}")
    try:
        return (json.loads(joined[s:e + 1]) if s >= 0 and e > s else None), 200
    except json.JSONDecodeError:
        return None, 200


# ----------------------------------------------------------------------------------------------- gate

def quota_gate(shadow_rows: list, now_utc: datetime) -> tuple[bool, str]:
    """Owner 2026-12-09 ("每天先学习循环，然后再理解"): the loop goes first in the Pacific quota day and no longer
    waits for, or is blocked by, the daily understanding run. A busy (5xx) answer there says nothing about the
    server hours later (12/8: one 503 at 08:07Z blocked the 21:30Z loop). Skip only when the day's quota is really
    gone: an understanding run already hit a quota stop, or its calls leave no room for the loop."""
    today = now_utc.astimezone(PT).date().isoformat()
    rows = [r for r in shadow_rows if str(r.get("run_at") or "")
            and datetime.fromisoformat(str(r["run_at"]).replace("Z", "+00:00")).astimezone(PT).date().isoformat() == today]
    if any(r.get("quota_stop") for r in rows):
        return False, "当天额度已用完（每日理解碰到额度上限）"
    used = sum(int(r.get("calls") or 0) for r in rows)
    if used + LOOP_CALLS > DAILY_CAP:
        return False, f"当天已用 {used} 次，留给学习循环的额度不够"
    return True, (f"当天已用 {used} 次" if rows else "学习循环先于每日理解运行")


# ----------------------------------------------------------------------------------------------- record / check

def next_open_utc(session: date) -> datetime:
    return datetime.combine(tc.next_session(session), time(9, 30), ET).astimezone(timezone.utc)


def scored_as_zh(t: dict, direction: str, matures_on: str) -> str:
    """The frozen scoring rule (config/system_view_contract.json hit_if) in plain Chinese, written with the view.

    W50 review: 3 of the first 6 views wrote an invalidation that differs from how they are scored (e.g. "QQQ breaks
    above its 200-day average" for a view scored on QQQ's 20-session return), so the record now says it outright."""
    up = direction == "outperform"
    if t["benchmark"] == "CASH":
        cond = f"{t['symbol']} 收盘价{'高于' if up else '低于'}写观点当天的收盘价"
    else:
        cond = f"{t['symbol']} 的涨跌幅{'高于' if up else '低于'} {t['benchmark']}（都从写观点当天收盘算起）"
    return f"{matures_on} 收盘时，{cond}算对，否则算错。按写下当天固定的规则打分，事后不改。"


def view_row(session: str, topic: str, view: dict, ctx: dict, contract_hash: str, prompt: str, now_utc: datetime,
             model: str | None, served: str | None = None) -> dict:
    t = TOPICS[topic]
    sess = date.fromisoformat(session)
    row = {
        "view_id": sha(f"{session}|{topic}|{contract_hash}")[:20], "session": session, "topic": topic,
        "symbol": t["symbol"], "benchmark": t["benchmark"],
        "start_close": {t["symbol"]: ctx["price"]["close"],
                        **({t["benchmark"]: ctx["bench_price"]["close"]} if t["benchmark"] != "CASH" else {})},
        **view,
        "matures": ({str(view["horizon"]): tc.add_sessions(sess, view["horizon"]).isoformat()}
                    if view["decision"] == "view" else {}),
        "restated": restated(view, ctx) if view["decision"] == "view" else False,
        **({"scored_as_zh": scored_as_zh(t, view["direction"], tc.add_sessions(sess, view["horizon"]).isoformat())}
           if view["decision"] == "view" else {}),
        "captured_at": now_utc.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "attested_forward": now_utc < next_open_utc(sess),
        "contract_hash": contract_hash, "prompt_sha": sha(prompt.encode())[:16], "input_sha": sha(ctx)[:16],
        "model": model, "model_served": served, "engine": VERSION, "production_use": False,
    }
    row["row_sha"] = sha({k: v for k, v in row.items() if k != "row_sha"})[:16]
    return row


def score(views: list, outcomes: list, closes: dict, latest: str, contract_hash: str) -> list:
    """New outcome rows for views matured on or before `latest` (canonical closes only; missing -> unavailable)."""
    done = {(o["view_id"], o["horizon"]) for o in outcomes}
    new = []
    for v in views:
        if v.get("decision") != "view" or v.get("contract_hash") != contract_hash:
            continue
        for h, md in (v.get("matures") or {}).items():
            if md > latest or (v["view_id"], int(h)) in done:
                continue
            s0 = v["start_close"][v["symbol"]]
            s1 = (closes.get(v["symbol"]) or {}).get(md)
            b0 = v["start_close"].get(v["benchmark"]) if v["benchmark"] != "CASH" else None
            b1 = (closes.get(v["benchmark"]) or {}).get(md) if v["benchmark"] != "CASH" else None
            if s1 is None or (v["benchmark"] != "CASH" and (b0 is None or b1 is None)):
                new.append({"view_id": v["view_id"], "horizon": int(h), "matured_on": md, "status": "unavailable",
                            "contract_hash": contract_hash})
                continue
            rel = (s1 / s0 - 1) - ((b1 / b0 - 1) if b0 else 0.0)
            hit = rel > 0 if v["direction"] == "outperform" else rel < 0
            new.append({"view_id": v["view_id"], "horizon": int(h), "matured_on": md, "status": "matured",
                        "relative_return": round(rel, 6), "hit": hit, "restated": bool(v.get("restated")),
                        "attested_forward": bool(v.get("attested_forward")), "attribution": "pending_review",
                        "contract_hash": contract_hash})
    return new


def summary(views: list, outcomes: list, min_n: int) -> dict:
    mat = [o for o in outcomes if o["status"] == "matured" and o["attested_forward"]]
    by_h = {}
    for h in sorted({o["horizon"] for o in mat}):
        rows = [o for o in mat if o["horizon"] == h and not o["restated"]]
        hits = sum(o["hit"] for o in rows)
        by_h[str(h)] = ({"n": len(rows), "hits": hits, "hit_rate": round(hits / len(rows), 3)} if len(rows) >= min_n
                        else {"n": len(rows), "status": "insufficient_sample"})
    return {"views": sum(v["decision"] == "view" for v in views),
            "abstentions": sum(v["decision"] == "abstain" for v in views),
            "restated": sum(bool(v.get("restated")) for v in views),
            "attested_forward_views": sum(v["decision"] == "view" and v["attested_forward"] for v in views),
            "matured": len(mat), "by_horizon": by_h}


# ----------------------------------------------------------------------------------------------- main

def load_contract() -> tuple[dict, str]:
    c = json.loads(CONTRACT.read_text(encoding="utf-8"))
    h = sha(c["rules"])[:16]
    if c.get("rules_hash") != h:
        raise SystemExit(f"system_view_contract rules hash mismatch ({h}); a rule change needs a new contract_id")
    return c, h


def _post(url: str, payload: dict, headers: dict, timeout: int = 180):
    """Standard-library POST; returns (status, parsed JSON body or None)."""
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, None


def fetch_json(url: str, lines=False):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "MyAlpha-Research"}), timeout=30) as r:
        text = r.read().decode("utf-8")
    return [json.loads(x) for x in text.splitlines() if x.strip()] if lines else json.loads(text)


def build_context(topic, closes, day, claims, regime, macro) -> dict:
    t = TOPICS[topic]
    ctx = {"price": price_facts(closes, t["symbol"], day),
           "bench_price": price_facts(closes, t["benchmark"], day) if t["benchmark"] != "CASH" else None,
           "authors": author_signal(claims, t["authors"], day), "regime": regime}
    if topic in ("rates_tech", "gold"):
        ctx["macro"] = macro
    return ctx


def evidence_ids(ctx: dict) -> set:
    ids = {f"price:{k}" for k in (ctx.get("price") or {})} | {f"bench:{k}" for k in (ctx.get("bench_price") or {})}
    ids |= {f"author:{k}" for k in (ctx.get("authors") or {})}
    ids |= {"regime:type"} | {f"macro:{k}" for k in ((ctx.get("macro") or {}).get("series") or {})}
    return ids


def memory_shadow(session: str, status: dict, ctxs: dict, contract: dict, chash: str, snap, key: str,
                  call=None) -> dict:
    """For each view written today (in order), one shadow call with the memory snapshot while calls stay within
    LOOP_CALLS. Appends to SHADOW_VIEWS; returns what it did (for status.json)."""
    call = call or call_gemini
    out = {"on": MEMORY_SHADOW, "written": [], "skipped": []}
    if not MEMORY_SHADOW:
        out["reason_zh"] = "影子已关闭（LEARNING_LOOP_MEMORY_SHADOW=0）"
        return out
    if not snap or not snap.get("sha256"):
        out["reason_zh"] = "今天没有经验记忆快照"
        return out
    done = {(r.get("session"), r.get("topic")) for r in read_jsonl(SHADOW_VIEWS)}
    today = [w for w in status.get("written") or [] if w.get("decision") in ("view", "abstain")]
    used = len(today)          # one main call per row written this session
    for w in today:
        t = w["topic"]
        items = (snap.get("topics") or {}).get(t) or []
        if (session, t) in done:
            continue
        if not items:
            out["skipped"].append({"topic": t, "reason_zh": "这个主题还没有经验记忆"}); continue
        if used >= LOOP_CALLS:
            out["skipped"].append({"topic": t, "reason_zh": f"今天学习循环已用 {used} 次，影子不超过 {LOOP_CALLS} 次的预留"}); continue
        ctx = ctxs[t]
        pr = memory_prompt(prompt_for(t, ctx, contract), items)
        ans, st = call(pr, key)
        used += 1
        if st != 200:
            out["skipped"].append({"topic": t, "reason_zh": f"Gemini 返回 {st}，影子停止"}); break
        v = validate_memory(ans, contract, evidence_ids(ctx), {i.get("id") for i in items if i.get("id")})
        row = view_row(session, t, v, ctx, chash, pr, datetime.now(timezone.utc), MODEL,
                       SERVED["model"])
        row["view_id"] = sha(f"{session}|{t}|{chash}|memory")[:20]
        row.update(arm="memory_shadow", memory_sha=snap["sha256"], memory_version=snap.get("version"),
                   main_view_id=w.get("view_id"), counted_by_pass_gate=False)
        row["row_sha"] = sha({k: x for k, x in row.items() if k != "row_sha"})[:16]
        SHADOW_VIEWS.parent.mkdir(parents=True, exist_ok=True)
        with SHADOW_VIEWS.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        out["written"].append({"topic": t, "decision": row["decision"], "view_id": row["view_id"],
                               "direction": row.get("direction")})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--now", help="UTC ISO time (tests)")
    a = ap.parse_args(argv)
    now = datetime.fromisoformat(a.now.replace("Z", "+00:00")) if a.now else datetime.now(timezone.utc)
    live = os.getenv("LEARNING_LOOP_LIVE") == "1"
    contract, chash = load_contract()
    closes = load_closes()
    session = tc.expected_latest_completed_session(now).isoformat()
    latest = max(closes["QQQ"])
    views, outcomes = read_jsonl(VIEWS), read_jsonl(OUTCOMES)

    new_out = score(views, outcomes, closes, latest, chash)
    matured_topics = {v["topic"] for v in views for o in new_out if o["view_id"] == v["view_id"]}
    status = {"version": VERSION, "generated_at": now.isoformat(), "session": session, "live": live,
              "production_use": False, "learning_state": "UNPROVEN", "final": "NO", "planned": [], "written": [],
              "skipped_reason_zh": None}

    if latest != session:
        status["skipped_reason_zh"] = f"价格数据未到 {session}（最新 {latest}）"
    else:
        # experience memory v0 (W50 gap 1): snapshot only, not in the prompt yet (shadow arm from 12/22); never blocks
        snap = None
        try:
            import experience_memory as em
            snap = em.build(session)
            MEMORY_DIR.mkdir(parents=True, exist_ok=True)
            (MEMORY_DIR / "latest.json").write_text(json.dumps(snap, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            log = MEMORY_DIR / "snapshots.jsonl"
            if not any(r.get("session") == session and r.get("sha256") == snap["sha256"] for r in read_jsonl(log)):
                with log.open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"session": session, "sha256": snap["sha256"], "version": snap["version"],
                                        "items": sum(len(v) for v in snap["topics"].values())}) + "\n")
            status["memory"] = {"sha256": snap["sha256"], "version": snap["version"],
                                "items": {k: len(v) for k, v in snap["topics"].items()}, "in_prompt": False}
        except Exception as e:  # noqa: BLE001
            status["memory"] = {"error": f"{type(e).__name__}: {e}"[:200], "in_prompt": False}
        try:
            claims = (fetch_json(CLAIMS_URL) or {}).get("claims") or []
        except Exception:  # noqa: BLE001
            claims = []
        macro = macro_facts(json.loads(MACRO.read_text(encoding="utf-8"))) if MACRO.exists() else {}
        regime = regime_change(read_jsonl(REGIME_HIST))
        ctxs = {k: build_context(k, closes, session, claims, regime, macro) for k in TOPICS}
        picks, deferred = select_topics(ctxs, matured_topics, views, session, bool(regime.get("changed")))
        if deferred:
            status["deferred"] = deferred
        status["planned"] = picks
        # A later run for the same session (e.g. a late duplicate Daily) keeps what that session already wrote.
        status["written"] = [{"topic": v["topic"], "decision": v["decision"], "view_id": v["view_id"]}
                             for v in views if v.get("session") == session]
        # 12/28: GitHub started the 08:15Z Daily at 18:56Z, after the 12/28 open; the loop then wrote a 12/24 gold view
        # that can never count (attested_forward=false) and spent 2 Gemini calls of the day. Once the next session
        # has opened, a new view cannot be forward, so no call is made. LEARNING_LOOP_STALE_GUARD=0 rolls it back.
        stale = STALE_GUARD and now >= next_open_utc(date.fromisoformat(session))
        if picks and live and stale:
            status["skipped_reason_zh"] = (f"下一个交易日已开盘（{session} 之后），现在写的观点不算前瞻，"
                                           "不调用 Gemini（迟到的 Daily）")
        elif picks and live:
            try:
                ok, why = quota_gate(fetch_json(SHADOW_URL, lines=True), now)
            except Exception as e:  # noqa: BLE001
                ok, why = False, f"读不到每日理解记录（{type(e).__name__}）"
            status["quota_gate_zh"] = why
            key = os.getenv("GEMINI_API_KEY", "").strip()
            if not ok or not key:
                status["skipped_reason_zh"] = why if not ok else "没有 Gemini 密钥"
            else:
                for p in picks[:LOOP_CALLS]:
                    ctx = ctxs[p["topic"]]
                    pr = prompt_for(p["topic"], ctx, contract)
                    ans, st = call_gemini(pr, key)
                    if st != 200:
                        status["skipped_reason_zh"] = f"Gemini 返回 {st}，今天停止（不补写）"
                        break
                    row = view_row(session, p["topic"], validate(ans, contract, evidence_ids(ctx)), ctx, chash, pr,
                                   datetime.now(timezone.utc), MODEL, SERVED["model"])
                    views.append(row)
                    status["written"].append({"topic": p["topic"], "decision": row["decision"], "view_id": row["view_id"]})
                    with VIEWS.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
                # memory shadow arm: only inside the loop's own call budget (LOOP_CALLS, the reserve the daily
                # understanding leaves for it), so it never takes quota from understanding or images (E-21, E-23)
                if not str(status.get("skipped_reason_zh") or "").startswith("Gemini 返回"):
                    status["memory_shadow"] = memory_shadow(session, status, ctxs, contract, chash, snap, key)
        elif picks:
            status["skipped_reason_zh"] = "演练模式（LEARNING_LOOP_LIVE 未开启），不调用 Gemini"
        elif status["written"]:
            status["skipped_reason_zh"] = "本交易日已写过观点，不重复"
        elif deferred:
            status["skipped_reason_zh"] = "今天值得看的主题都有不到 10 个交易日的观点，不重复写"
        else:
            status["skipped_reason_zh"] = "今天没有值得研究的变化"

    if new_out:
        OUTCOMES.parent.mkdir(parents=True, exist_ok=True)
        with OUTCOMES.open("a", encoding="utf-8") as f:
            for o in new_out:
                f.write(json.dumps(o, ensure_ascii=False, sort_keys=True) + "\n")
        outcomes += new_out
    status["summary"] = summary(views, outcomes, contract["rules"]["min_n_for_rate"])
    sh_views, sh_out = read_jsonl(SHADOW_VIEWS), read_jsonl(SHADOW_OUTCOMES)
    sh_new = score(sh_views, sh_out, closes, latest, chash)
    if sh_new:
        with SHADOW_OUTCOMES.open("a", encoding="utf-8") as f:
            for o in sh_new:
                f.write(json.dumps(o, ensure_ascii=False, sort_keys=True) + "\n")
    status["memory_shadow_summary"] = {**summary(sh_views, sh_out + sh_new, contract["rules"]["min_n_for_rate"]),
                                       "counted_by_pass_gate": False}
    # Owner 2026-12-17: daily self-check with leading signals (open views so far, one-way views, forward trend,
    # understanding run); read by Claude every morning. Descriptive only; never blocks the loop.
    if latest == session:
        try:
            import daily_check as dc
            try:
                shadow_daily = fetch_json(SHADOW_DAILY_URL, lines=True)[-3:]
            except Exception:  # noqa: BLE001
                shadow_daily = []
            chk = dc.build(session, views, outcomes, closes, dc.read_jsonl(ARCHIVE_DIR / "forward_outcomes.jsonl"), shadow_daily)
            dc.write(chk, CHECK_DIR)
            status["daily_check"] = {"version": chk["version"], "issues": [i["kind"] for i in chk["issues"]]}
        except Exception as e:  # noqa: BLE001
            status["daily_check"] = {"error": f"{type(e).__name__}: {e}"[:200]}
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"::notice title=Learning loop::session={session} live={live} planned={[p['topic'] for p in status['planned']]} "
          f"written={len(status['written'])} scored={len(new_out)} skipped={status['skipped_reason_zh']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
