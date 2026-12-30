"""Daily learning loop v0 (Owner 2026-12-04): plan, validation, restatement, quota gate, append-only views, scoring.
Fixtures are labelled as fixtures; no network and no Gemini call."""
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import learning_loop as ll  # noqa: E402

ll.MEMORY_DIR = Path(tempfile.mkdtemp()) / "memory"   # never write the experience-memory snapshot into the repo
ll.CHECK_DIR = Path(tempfile.mkdtemp()) / "check"     # nor the daily self-check
ll.SHADOW_VIEWS = Path(tempfile.mkdtemp()) / "shadow_views.jsonl"        # nor the memory shadow arm
ll.SHADOW_OUTCOMES = ll.SHADOW_VIEWS.with_name("shadow_outcomes.jsonl")

contract, chash = ll.load_contract()
assert contract["contract_id"] == "svc-1.0" and contract["rules"]["horizons_sessions"] == [20, 60]
assert set(contract["rules"]["topics"]) == set(ll.TOPICS)

# plan: nothing changed -> nothing to do; a large move / regime change / matured view -> at most 3 topics
calm = {"price": {"ret_5": 0.01, "ret_20": 0.02}, "authors": {}, "regime": {"changed": False}}
assert ll.plan({k: calm for k in ll.TOPICS}, set()) == []
busy = {"price": {"ret_5": -0.05, "ret_20": -0.10}, "authors": {"bull_authors": 2, "bear_authors": 3}, "regime": {"changed": True}}
picks = ll.plan({k: busy for k in ll.TOPICS}, {"gold"})
assert len(picks) == 3 and picks[0]["topic"] == "gold" and "有观点今天到期" in picks[0]["why_zh"]
assert ll.plan({"nasdaq": {"price": None}}, set()) == []
# one-day shock (2026-12-04: SMH -6.1% while the 5-day change was +0.2%) is a reason to look
shock = {"price": {"ret_1": -0.061, "ret_5": 0.002, "ret_20": -0.016}, "authors": {}, "regime": {"changed": False}}
_p = ll.plan({"ai_semis": shock, "nasdaq": calm}, set())
assert [x["topic"] for x in _p] == ["ai_semis"] and "单日涨跌 -6.1%" in _p[0]["why_zh"]

# select_topics (2026-12-24): the 3-topic cap applies after dedupe, so deferred topics never crowd out a writable one.
# Fixture: all four topics moving; ai_semis / nasdaq / rates_tech have views 1 session old, gold's view is 10 old.
_busy = {k: {"price": {"ret_5": 0.05, "ret_20": 0.02} if k != "gold" else {"ret_5": 0.01, "ret_20": 0.09},
             "authors": {}, "regime": {"changed": False}} for k in ll.TOPICS}            # gold scores 1, the rest 2
_vw = [{"decision": "view", "topic": t, "session": "2026-12-22"} for t in ("ai_semis", "nasdaq", "rates_tech")]
_vw.append({"decision": "view", "topic": "gold", "session": "2026-12-09"})
assert len(ll.plan(_busy, set())) == 3 and "gold" not in [p["topic"] for p in ll.plan(_busy, set())]  # old order lost gold
_sp, _sd = ll.select_topics(_busy, set(), _vw, "2026-12-23", False)
assert [p["topic"] for p in _sp] == ["gold"], _sp
assert sorted(d["topic"] for d in _sd) == ["ai_semis", "nasdaq", "rates_tech"]
_sp, _sd = ll.select_topics(_busy, set(), [], "2026-12-23", False)          # nothing recent -> still at most 3
assert len(_sp) == 3 and _sd == []
_sp, _sd = ll.select_topics(_busy, set(), _vw, "2026-12-23", True)          # drawdown type changed -> no dedupe
assert len(_sp) == 3 and _sd == []
_sp, _ = ll.select_topics(_busy, set(), [{"decision": "abstain", "topic": "gold", "session": "2026-12-23"}] + _vw,
                          "2026-12-23", False)                               # already looked at today -> not again
assert _sp == []
print("PASS select_topics: cap after dedupe, deferred topics never take a writable topic's slot")

# periodic review (W52 gap 1): a quiet topic not looked at for 10 sessions is looked at once; one a day, oldest first,
# after scored topics; an abstention counts as a look; a later run for the same session adds none; switch rolls back
_quiet = {k: {"price": {"ret_1": 0.0, "ret_5": 0.01, "ret_20": 0.02}, "authors": {}, "regime": {"changed": False}}
          for k in ll.TOPICS}
_hist = [{"decision": "view", "topic": "gold", "session": "2026-12-09"},
         {"decision": "view", "topic": "nasdaq", "session": "2026-12-10"},
         {"decision": "view", "topic": "rates_tech", "session": "2026-12-10"},
         {"decision": "view", "topic": "ai_semis", "session": "2026-12-11"}]
assert ll.plan(_quiet, set()) == []                                               # nothing moved: old loop idles
_sp, _sd = ll.select_topics(_quiet, set(), _hist, "2026-12-22", False)            # gold 9 sessions old: not yet due
assert _sp == [] and _sd == [], _sp
_sp, _ = ll.select_topics(_quiet, set(), _hist, "2026-12-23", False)               # gold 10 sessions old: due
assert [(p["topic"], p.get("periodic")) for p in _sp] == [("gold", True)] and "定期复查" in _sp[0]["why_zh"][0], _sp
_h2 = _hist + [{"decision": "abstain", "topic": "gold", "session": "2026-12-23"}]  # abstaining counts as a look
_sp, _ = ll.select_topics(_quiet, set(), _h2, "2026-12-24", False)
assert [p["topic"] for p in _sp] == ["nasdaq"], _sp                               # one a day, oldest first (tie: name)
assert ll.select_topics(_quiet, set(), _h2 + [{"decision": "view", "topic": "nasdaq", "session": "2026-12-24"}],
                        "2026-12-24", False)[0] == []                             # same session again: no second look
_mv = {**_quiet, "gold": {"price": {"ret_1": 0.0, "ret_5": 0.05, "ret_20": 0.02}, "authors": {}, "regime": {"changed": False}}}
_sp, _ = ll.select_topics(_mv, set(), _h2, "2026-12-28", False)                   # scored topic first, periodic fills
assert [(p["topic"], bool(p.get("periodic"))) for p in _sp] == [("gold", False), ("nasdaq", True)], _sp
_sp, _ = ll.select_topics(_quiet, set(), [], "2026-12-23", False)                 # never looked at: due
assert len(_sp) == ll.PERIODIC_PER_DAY == 1
ll.PERIODIC = False
assert ll.select_topics(_quiet, set(), _hist, "2026-12-23", False)[0] == []       # LEARNING_LOOP_PERIODIC=0
ll.PERIODIC = True
print("PASS periodic review: a quiet topic gets a view or an abstention about every 10 sessions, one a day")

# validate: a view needs direction, allowed horizon, citable evidence, invalidation and confidence
ids = {"price:ret_20", "author:bullish", "regime:type"}
good = {"decision": "view", "direction": "underperform", "horizon": 20, "evidence": ["price:ret_20", "made:up"],
        "invalidation_zh": "QQQ 收盘重新站上 200 日均线", "confidence": "medium", "reason_zh": "FIXTURE"}
v = ll.validate(good, contract, ids)
assert v["decision"] == "view" and v["evidence"] == ["price:ret_20"]
for bad in ({**good, "horizon": 10}, {**good, "evidence": ["made:up"]}, {**good, "invalidation_zh": " "},
            {**good, "direction": "up"}, {**good, "confidence": "sure"}, None, {"decision": "abstain"}):
    assert ll.validate(bad, contract, ids)["decision"] == "abstain", bad

# restated: only author evidence, same direction as the crowd
ctx = {"authors": {"bullish": 5, "bearish": 1}}
assert ll.restated({"direction": "outperform", "evidence": ["author:bullish"]}, ctx)
assert not ll.restated({"direction": "outperform", "evidence": ["author:bullish", "price:ret_20"]}, ctx)
assert not ll.restated({"direction": "underperform", "evidence": ["author:bullish"]}, ctx)

# author signal: window, ticker set, stance mapping
claims = [{"symbol": "NVDA", "stance": "buy", "published_at": "2026-12-02 10:00", "author": "a"},
          {"symbol": "SMH", "stance": "bearish", "published_at": "2026-12-03", "author": "b"},
          {"symbol": "NVDA", "stance": "sell", "published_at": "2026-11-01", "author": "c"},
          {"symbol": "AAPL", "stance": "buy", "published_at": "2026-12-03", "author": "d"}]
assert ll.author_signal(claims, ll.TOPICS["ai_semis"]["authors"], "2026-12-03") == \
    {"bullish": 1, "bearish": 1, "bull_authors": 1, "bear_authors": 1}

# quota gate (Owner 2026-12-09, "先学习循环再理解"): the loop goes first; not blocked by a busy understanding run;
# skipped only when the day's quota is really gone (quota stop, or no room left under the shared cap)
now = datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc)          # 01:00 PT on 12-04
row = {"run_at": "2026-12-04T08:07:00+00:00", "calls": 10, "errors": {}, "quota_stop": False}
assert ll.quota_gate([], now) == (True, "学习循环先于每日理解运行")
assert ll.quota_gate([{**row, "run_at": "2026-12-03T08:07:00+00:00"}], now) == (True, "学习循环先于每日理解运行")
assert ll.quota_gate([row], now) == (True, "当天已用 10 次")
assert ll.quota_gate([{**row, "quota_stop": "http_429"}], now)[0] is False
assert ll.quota_gate([{**row, "errors": {"503": 2}}], now) == (True, "当天已用 10 次"), "a busy understanding run no longer blocks"
assert ll.quota_gate([{**row, "calls": 18}], now)[0] is False
# the 12/8 case: one 503 at 08:07Z, loop at 21:30Z the same Pacific day -> runs now
_d8 = [{"run_at": "2026-12-08T08:07:20+00:00", "calls": 14, "errors": {"503": 1}, "quota_stop": False},
       {"run_at": "2026-12-08T20:15:00+00:00", "calls": 1, "errors": {}, "quota_stop": False}]
assert ll.quota_gate(_d8, datetime(2026, 12, 8, 21, 30, tzinfo=timezone.utc)) == (True, "当天已用 15 次")
# own call: one retry after a busy 5xx only; 429 / 4xx / success are not retried
_seq, _slept = [], []
def _post_seq(codes):
    it = iter(codes)
    def f(url, payload, headers):
        c = next(it); _seq.append(c)
        return c, {"outputs": [{"text": '{"decision": "abstain"}'}]} if c == 200 else {}
    return f
assert ll.call_gemini("p", "k", post=_post_seq([503, 200]), sleep=_slept.append) == ({"decision": "abstain"}, 200)
assert _seq == [503, 200] and _slept == [ll.BUSY_RETRY_WAIT]
_seq.clear()
assert ll.call_gemini("p", "k", post=_post_seq([503, 503]), sleep=lambda s: None) == (None, 503) and _seq == [503, 503]
_seq.clear()
assert ll.call_gemini("p", "k", post=_post_seq([429]), sleep=lambda s: None) == (None, 429) and _seq == [429]
_seq.clear()
assert ll.call_gemini("p", "k", post=_post_seq([200]), sleep=lambda s: None)[1] == 200 and _seq == [200]

# view rows: maturity on the NYSE calendar, attested only before the next open, hashes present, never production
pctx = {"price": {"close": 600.0}, "bench_price": {"close": 650.0}, "authors": {}}
r = ll.view_row("2026-12-03", "rates_tech", v, pctx, chash, "FIXTURE prompt",
                datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc), "fixture-model")
assert r["matures"] == {"20": "2027-01-04"} and r["attested_forward"] and r["production_use"] is False
assert r["start_close"] == {"QQQ": 600.0, "SPY": 650.0} and len(r["row_sha"]) == 16
late = ll.view_row("2026-12-03", "rates_tech", v, pctx, chash, "p", datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc), "m")
assert late["attested_forward"] is False and late["view_id"] == r["view_id"]
ab = ll.view_row("2026-12-03", "gold", {"decision": "abstain", "abstain_reason_zh": "证据不足"},
                 {"price": {"close": 300.0}, "authors": {}}, chash, "p", datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc), "m")
assert ab["matures"] == {} and ab["restated"] is False

# scoring: relative return vs benchmark; missing close -> unavailable; never re-scored; other contracts ignored
closes = {"QQQ": {"2027-01-04": 630.0}, "SPY": {"2027-01-04": 650.0}}
out = ll.score([r, ab], [], closes, "2027-01-04", chash)
assert len(out) == 1 and out[0]["status"] == "matured" and out[0]["hit"] is False and out[0]["relative_return"] == 0.05
assert ll.score([r], out, closes, "2027-01-04", chash) == []
assert ll.score([r], [], closes, "2027-01-01", chash) == []
assert ll.score([r], [], {"QQQ": {}, "SPY": {}}, "2027-01-04", chash)[0]["status"] == "unavailable"
assert ll.score([{**r, "contract_hash": "other"}], [], closes, "2027-01-04", chash) == []

# summary: no rate below n=20; restated rows excluded from rates
s = ll.summary([r, ab], out, 20)
assert s["views"] == 1 and s["abstentions"] == 1 and s["by_horizon"]["20"] == {"n": 1, "status": "insufficient_sample"}
many = [{**out[0], "view_id": str(i), "hit": i % 2 == 0} for i in range(20)]
assert ll.summary([], many, 20)["by_horizon"]["20"] == {"n": 20, "hits": 10, "hit_rate": 0.5}

# dry run end to end on the real archive: no Gemini, no ledger line, status written
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    ll.VIEWS, ll.OUTCOMES, ll.STATUS = d / "v.jsonl", d / "o.jsonl", d / "s.json"
    ll.fetch_json = lambda *a, **k: (_ for _ in ()).throw(OSError("no network in tests"))
    latest = max(ll.load_closes()["QQQ"])
    import os
    os.environ.pop("LEARNING_LOOP_LIVE", None)
    assert ll.main(["--now", f"{latest}T23:00:00+00:00"]) == 0
    st = json.loads(ll.STATUS.read_text(encoding="utf-8"))
    assert not ll.VIEWS.exists() and st["live"] is False and st["production_use"] is False and st["final"] == "NO"
    assert st["skipped_reason_zh"] in ("演练模式（LEARNING_LOOP_LIVE 未开启），不调用 Gemini", "今天没有值得研究的变化") \
        or st["skipped_reason_zh"].startswith("价格数据未到"), st

src = (ROOT / "scripts" / "learning_loop.py").read_text(encoding="utf-8")
for w in ("broker", "place_order", "下单"):
    assert w not in src.replace("never an order", ""), w
print("PASS learning loop v0: plan, validation, restatement, quota gate, attested append-only views, frozen scoring, dry run")

# one attempt only; a busy answer returns no view (stdlib POST injected)
assert ll.call_gemini("p", "k", post=lambda *a: (200, {"outputs": [{"text": '{"decision":"abstain"}'}]})) == ({"decision": "abstain"}, 200)
assert ll.call_gemini("p", "k", post=lambda *a: (503, None), sleep=lambda s: None) == (None, 503)
print("PASS learning loop Gemini call: one attempt, busy -> no view")


# 2026-12-07 first live run: the model was never shown the evidence ids, so a gold view was dropped as
# "no citable evidence". The prompt now lists every id validate() accepts, and nothing else.
_ctx = {"price": {"close": 1.0, "ret_60": -0.1}, "bench_price": None, "authors": {"bullish": 1}, "regime": {}}
_pr = ll.prompt_for("gold", _ctx, contract)
_listed = set(json.loads(_pr.split("Evidence ids you may cite")[1].split(": ", 1)[1].split("\n")[0]))
assert _listed == ll.evidence_ids(_ctx) and "price:ret_60" in _listed and "in brackets" not in _pr
print("PASS learning loop prompt lists the citable evidence ids")


# 2026-12-11: a late duplicate Daily for the same session rewrote status.json with written=[] and
# "no change today". The later run now keeps that session's views and says it already ran.
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    ll.VIEWS, ll.OUTCOMES, ll.STATUS = d / "v.jsonl", d / "o.jsonl", d / "s.json"
    ll.fetch_json = lambda *a, **k: (_ for _ in ()).throw(OSError("no network in tests"))
    latest = max(ll.load_closes()["QQQ"])
    done = {"session": latest, "decision": "view", "contract_hash": "x", "attested_forward": True, "restated": False, "horizon": 20}
    ll.VIEWS.write_text("".join(json.dumps({**done, "topic": t, "view_id": f"id-{t}"}) + "\n"
                                for t in ll.TOPICS), encoding="utf-8")
    os.environ["LEARNING_LOOP_LIVE"] = "1"
    try:
        assert ll.main(["--now", f"{latest}T23:30:00+00:00"]) == 0
    finally:
        os.environ.pop("LEARNING_LOOP_LIVE", None)
    st = json.loads(ll.STATUS.read_text(encoding="utf-8"))
    if not str(st["skipped_reason_zh"]).startswith("价格数据未到"):
        assert st["planned"] == [] and st["skipped_reason_zh"] == "本交易日已写过观点，不重复", st
        assert sorted(w["view_id"] for w in st["written"]) == sorted(f"id-{t}" for t in ll.TOPICS), st
    assert len(ll.VIEWS.read_text(encoding="utf-8").splitlines()) == len(ll.TOPICS)  # nothing appended
print("PASS learning loop: a second run for the same session keeps that session's views")


# W50 review (2026-12-13): ai_semis wrote the same "SMH underperforms QQQ" view on 12/09, 12/10 and 12/11. Under
# pass_gate_v1 they merge into one, so a topic with a view < 10 sessions old is not re-asked (unless the drawdown
# type changed); abstentions do not block; the boundary is exactly 10 sessions.
_v = lambda s, t="ai_semis", d="view": {"session": s, "topic": t, "decision": d}
assert ll.open_recent_topics([_v("2026-12-09"), _v("2026-12-10"), _v("2026-12-07", "gold", "abstain")],
                             "2026-12-11", False) == {"ai_semis": "2026-12-10"}
assert ll.open_recent_topics([_v("2026-12-09")], "2026-12-11", True) == {}
assert ll.open_recent_topics([_v("2026-12-11")], "2026-12-11", False) == {}          # same session: handled elsewhere
assert len(ll.tc.sessions_between("2026-12-09", "2026-12-23")) == 10
assert ll.open_recent_topics([_v("2026-12-09")], "2026-12-23", False) == {}          # 10 sessions later: look again
assert ll.open_recent_topics([_v("2026-12-09")], "2026-12-22", False) == {"ai_semis": "2026-12-09"}

# the scoring rule is stated in the prompt and written into each view as plain Chinese
_pr2 = ll.prompt_for("nasdaq", _ctx, contract)
assert "relative_return = (QQQ close / start close - 1) - (0)" in _pr2 and "do not add other conditions" in _pr2
assert "SMH close / start close - 1) - (QQQ close / start close - 1)" in ll.prompt_for("ai_semis", _ctx, contract)
_rv = ll.view_row("2026-12-10", "nasdaq", {**v, "horizon": 20}, {"price": {"close": 632.21}, "authors": {}}, chash, "p",
                  datetime(2026, 12, 10, 21, 30, tzinfo=timezone.utc), "m")
assert _rv["scored_as_zh"] == "2027-01-11 收盘时，QQQ 收盘价低于写观点当天的收盘价算对，否则算错。按写下当天固定的规则打分，事后不改。", _rv
_rb = ll.view_row("2026-12-10", "ai_semis", {**v, "direction": "outperform", "horizon": 60},
                  {"price": {"close": 413.47}, "bench_price": {"close": 632.21}, "authors": {}}, chash, "p",
                  datetime(2026, 12, 10, 21, 30, tzinfo=timezone.utc), "m")
assert _rb["scored_as_zh"].startswith("2027-03-10 收盘时，SMH 的涨跌幅高于 QQQ"), _rb
assert "scored_as_zh" not in ab

# end to end: every picked topic already has a recent view -> no call, status says why
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    ll.VIEWS, ll.OUTCOMES, ll.STATUS = d / "v.jsonl", d / "o.jsonl", d / "s.json"
    ll.fetch_json = lambda *a, **k: (_ for _ in ()).throw(OSError("no network in tests"))
    latest = max(ll.load_closes()["QQQ"])
    prev = ll.tc.previous_session(__import__("datetime").date.fromisoformat(latest)).isoformat()
    ll.VIEWS.write_text("".join(json.dumps({**done, "session": prev, "topic": t, "view_id": f"p-{t}"}) + "\n"
                                for t in ll.TOPICS), encoding="utf-8")
    _orig_plan = ll.plan
    ll.plan = lambda ctxs, m, limit=None: [{"topic": t, "score": 2, "why_zh": ["FIXTURE"]} for t in list(ll.TOPICS)[:3]]
    ll.regime_change = (lambda f: (lambda hist: {**f(hist), "changed": False}))(ll.regime_change)
    os.environ["LEARNING_LOOP_LIVE"] = "1"
    try:
        assert ll.main(["--now", f"{latest}T23:30:00+00:00"]) == 0
    finally:
        os.environ.pop("LEARNING_LOOP_LIVE", None)
        ll.plan = _orig_plan
    st = json.loads(ll.STATUS.read_text(encoding="utf-8"))
    if not str(st["skipped_reason_zh"]).startswith("价格数据未到"):
        assert st["planned"] == [] and len(st["deferred"]) == 3, st
        assert st["skipped_reason_zh"] == "今天值得看的主题都有不到 10 个交易日的观点，不重复写", st
    assert len(ll.VIEWS.read_text(encoding="utf-8").splitlines()) == len(ll.TOPICS)   # no call, nothing appended
print("PASS learning loop: recent same-topic views are not re-asked; scoring rule stated in prompt and view")


# 2026-12-14 experience memory v0: the loop writes the snapshot for its session but does not put it in the prompt yet
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    ll.VIEWS, ll.OUTCOMES, ll.STATUS = d / "v.jsonl", d / "o.jsonl", d / "s.json"
    latest = max(ll.load_closes()["QQQ"])
    assert ll.main(["--now", f"{latest}T23:30:00+00:00"]) == 0      # live off: no Gemini call
    st = json.loads(ll.STATUS.read_text(encoding="utf-8"))
    if not str(st.get("skipped_reason_zh")).startswith("价格数据未到"):
        m = st["memory"]
        assert m["in_prompt"] is False and ("sha256" in m or "error" in m), m
        if "sha256" in m:
            assert json.loads((ll.MEMORY_DIR / "latest.json").read_text(encoding="utf-8"))["sha256"] == m["sha256"]
            assert set(m["items"]) == set(ll.TOPICS), m
print("PASS learning loop: experience memory snapshot recorded, not in the prompt")

# ------------------------------------------------------------------ experience memory v0 (scripts/experience_memory.py)
# Kept in this file (already in the CI lists) rather than a new test file. Direct tests: no look-ahead,
# count-only below 20, fallback match, deterministic snapshot, hash logged once.
import experience_memory as em  # noqa: E402


def write(p: Path, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    em.ARCHIVE, em.EVENTS = d / "archive", d / "events"
    em.PRICES = d / "no_prices.zip"          # no price archive -> no replay items (replay has its own test below)
    key = "STABLE|STABLE|NORMAL|HOT|EASY|NEUTRAL"
    write(em.ARCHIVE / "macro_regime_observations.jsonl",
          [{"as_of": "2026-12-01", "regime_key": key}, {"as_of": "2026-12-20", "regime_key": "RISING|RISING|X|X|X|X"}])
    # 25 matured on or before 12/11 with the same rates|real-yield prefix (other parts differ), 5 maturing later
    macro = [{"horizon_sessions": 20, "regime_key": "STABLE|STABLE|NORMALIZING|HOT|NEUTRAL|NEUTRAL",
              "as_of": f"2024-{1 + i // 2:02d}-{1 + 14 * (i % 2):02d}", "horizon_end": f"2024-{1 + i // 2:02d}-{14 + 14 * (i % 2):02d}",
              "spy_return_pct": (1.0 if i % 5 else -2.0)} for i in range(20)]
    macro += [{"horizon_sessions": 20, "regime_key": key, "as_of": "2026-11-12", "horizon_end": "2026-12-11", "spy_return_pct": 0.5}] * 5
    macro += [{"horizon_sessions": 20, "regime_key": key, "horizon_end": "2026-12-15", "spy_return_pct": 9.9}] * 5
    macro += [{"horizon_sessions": 5, "regime_key": key, "horizon_end": "2026-12-01", "spy_return_pct": 9.9}] * 30
    write(em.ARCHIVE / "macro_regime_outcomes.jsonl", macro)
    fwd = [{"group": "genuine_forward", "h": 20, "symbol": "NVDA", "decision": "等待修复", "hit": i < 15,
            "excess_vs_qqq": -0.02, "session": f"{2024 + i // 12}-{1 + i % 12:02d}-01",
            "matures_on": f"{2024 + i // 12}-{1 + i % 12:02d}-28"} for i in range(21)]
    fwd += [{**fwd[0], "session": f"2024-01-{2 + i:02d}", "matures_on": "2024-01-30"} for i in range(19)]    # overlapping
    fwd += [{"group": "genuine_forward", "h": 20, "symbol": "AMD", "decision": "修复候选", "hit": True,
             "excess_vs_qqq": 0.03, "session": f"2026-0{i}-01", "matures_on": f"2026-0{i}-28"} for i in (1, 2, 3)]
    fwd += [{"group": "genuine_forward", "h": 20, "symbol": "AMD", "decision": "修复候选", "hit": False,
             "excess_vs_qqq": -0.03, "session": "2026-12-01", "matures_on": "2026-12-30"}] * 40           # not matured yet at 12/11
    fwd += [{"group": "promoted", "h": 20, "symbol": "NVDA", "decision": "等待修复", "hit": False,
             "matures_on": "2026-12-01"}] * 9                                       # not genuine forward
    fwd += [{"group": "genuine_forward", "h": 20, "symbol": "AAPL", "decision": "等待修复", "hit": False,
             "matures_on": "2026-12-01"}] * 9                                       # not a semiconductor name
    fwd += [{"group": "genuine_forward", "h": 20, "symbol": "TSM", "decision": "等待修复", "hit": "benchmark_identical",
             "matures_on": "2026-12-01"}]
    write(em.ARCHIVE / "forward_outcomes.jsonl", fwd)
    write(em.EVENTS / "cpi_2026_11.jsonl", [
        {"event": "cpi_2026_11", "checkpoint": "T-1", "session": "2026-12-09", "market": {"closes": {"QQQ": 100.0}}},
        {"event": "cpi_2026_11", "checkpoint": "T", "session": "2026-12-10", "market": {"closes": {"QQQ": 97.0}}},
        {"event": "cpi_2026_11", "checkpoint": "T+1", "session": "2026-12-11", "market": {"closes": {"QQQ": 98.0}}},
        {"event": "cpi_2026_11", "checkpoint": "T+3", "session": "2026-12-15", "market": {"closes": {"QQQ": 150.0}}},
    ])

    snap = em.build("2026-12-11")
    t = snap["topics"]
    m = t["nasdaq"][0]
    # look-ahead: the 12/20 observation and outcomes ending after 12/11 are not used; 5-session rows ignored
    assert m["regime_as_of"] == "2026-12-01" and m["latest_matured"] == "2026-12-11", m
    assert m["match"] == "rates_real_yield" and m["n"] == 21 and m["overlapping_rows"] == 25 and m["up"] == 17, m   # full key had 5 < 20 -> fallback
    assert 0 < m["up_rate_ci95"][0] < m["up_rate"] < m["up_rate_ci95"][1] < 1, m
    semis = {i["id"]: i for i in t["ai_semis"]}
    w = semis["memory:fwd:semis:等待修复:20"]
    assert w["n"] == 21 and w["overlapping_rows"] == 40 and w["hit"] == 15 and w["distinct_symbols"] == 1, w          # promoted, AAPL, non-bool excluded
    r = semis["memory:fwd:semis:修复候选:20"]
    assert r["n"] == 3 and "hit" not in r and "hit_rate" not in r and "样本不足" in r["note_zh"], r   # count only
    ev = t["rates_tech"][-1]
    assert ev["id"] == "memory:event:cpi_2026_11" and ev["checkpoint"] == "T+1" and ev["qqq_change_pct"] == -2.0, ev
    assert t["gold"] == [] and snap["production_use"] is False
    assert all("买" not in json.dumps(i, ensure_ascii=False) for v in t.values() for i in v)   # facts, no calls
    assert em.build("2026-12-11")["sha256"] == snap["sha256"]                                  # deterministic
    print("PASS experience memory: matured-before-session only, fallback match, count-only below 20, deterministic")

    # system's own matured views feed memory:self once they exist (from 2027-01-11)
    # rows come from learning_loop.score itself: em-0.1 read "topic"/"matures_on", which the scorer never writes
    import learning_loop as ll_s
    def gv(i, sess, md, **k):
        return {"view_id": i, "topic": "gold", "decision": "view", "session": sess, "symbol": "GLD", "benchmark": "CASH",
                "direction": "underperform", "start_close": {"GLD": 100.0}, "matures": {"20": md}, "contract_hash": "h",
                "attested_forward": True, **k}
    own = [gv("g1", "2026-10-01", "2026-10-29"), gv("g2", "2026-10-05", "2026-11-02"),     # 2 sessions later: same view
           gv("g3", "2026-11-03", "2026-12-02"), gv("g4", "2026-11-20", "2026-12-21"),     # g4 matures after 12/11
           gv("g5", "2026-08-03", "2026-08-31", restated=True)]
    write(em.ARCHIVE / "system_views.jsonl", own)
    write(em.ARCHIVE / "system_view_outcomes.jsonl",
          ll_s.score(own, [], {"GLD": {v["matures"]["20"]: 95.0 for v in own}}, "2026-12-31", "h"))
    g = em.build("2026-12-11")["topics"]["gold"]
    assert g and g[0]["id"] == "memory:self:gold" and g[0]["n"] == 2 and "hit_rate" not in g[0], g
    assert g[0]["latest_matured"] == "2026-12-02", g
    print("PASS experience memory: own matured views counted, future ones not")

    # main writes latest.json and logs each (session, sha) once
    out = d / "mem"
    for _ in range(2):
        assert em.main(["--now", "2026-12-12T03:00:00+00:00", "--out-dir", str(out)]) == 0
    log = [json.loads(x) for x in (out / "snapshots.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(log) == 1 and log[0]["session"] == "2026-12-11", log
    assert json.loads((out / "latest.json").read_text(encoding="utf-8"))["sha256"] == log[0]["sha256"]
    print("PASS experience memory: snapshot written, hash logged once per session")

# replay base rates (W51 daily check, one_way_views): same trend state, windows ended on/before the session,
# no overlapping windows, labelled 事后重建 and kept apart from genuine forward.
import learning_loop as ll  # noqa: E402
assert {t: (v["symbol"], v["benchmark"]) for t, v in ll.TOPICS.items()} == em.TOPIC_PAIRS

from datetime import date, timedelta  # noqa: E402
days_r, d0 = [], date(2020, 1, 1)
while len(days_r) < 1000:
    if d0.weekday() < 5:
        days_r.append(d0.isoformat())
    d0 += timedelta(days=1)
# GLD: 300 sessions flat at 100, then a steady fall (below SMA200, 60-day return -10%..-20%), then flat again
gld, px = {}, 100.0
for i, dd in enumerate(days_r):
    if 300 <= i < 900:
        px *= 0.9975          # ~ -14% over 60 sessions
    gld[dd] = px
session_r = days_r[899]
it = em.replay_items(session_r, "gold", {"GLD": gld})
assert len(it) == 1 and it[0]["kind"] == "replay_reconstruction" and "事后重建" in it[0]["what_zh"], it
assert it[0]["id"] == "memory:replay:gold:below_sma200:60 天跌 10%–20%", it[0]["id"]
h20 = it[0]["h20"]
assert h20["latest_matured"] <= session_r, h20                                       # no look-ahead
# matching days: from the first day the state holds until session-20; one window every 20 sessions
first = next(i for i in range(200, 900) if em._state(gld, days_r, i) == (True, "60 天跌 10%–20%"))
assert h20["n"] == len(range(first, 900 - 20, 20)) >= 20, (h20, first)                   # windows do not overlap
assert h20["up"] == 0 and h20["mean_return_pct"] < 0, h20
# later prices never change the snapshot for that session (outcomes after the session are not seen)
gld_more = dict(gld, **{dd: 1000.0 for dd in days_r[900:]})
assert em.replay_items(session_r, "gold", {"GLD": gld_more}) == it
# relative topic: needs the benchmark on the session; missing -> nothing, not a guess
assert em.replay_items(session_r, "ai_semis", {"SMH": gld}) == []
rel = em.replay_items(session_r, "ai_semis", {"SMH": gld, "QQQ": {k: 50.0 for k in days_r}})
assert rel and "跑赢 QQQ" in rel[0]["what_zh"] and rel[0]["h20"]["up"] == 0, rel
assert em.replay_items("2019-06-03", "gold", {"GLD": gld}) == []                       # no data on that day
assert em.replay_items(days_r[100], "gold", {"GLD": gld}) == []                        # < 200 sessions of history
snap_r = em.build(session_r, closes={"GLD": gld})
assert snap_r["topics"]["gold"] == it, snap_r["topics"]["gold"]                          # gold now has memory
assert all(i["kind"] != "replay_reconstruction" for i in snap_r["topics"]["nasdaq"])    # no QQQ prices -> none
print("PASS experience memory: replay base rates matured-before-session, non-overlapping, labelled 事后重建")


# ------------------------------------------------------------------ daily self-check (scripts/daily_check.py), Owner 2026-12-17
import daily_check as dc  # noqa: E402

closes_t = {"QQQ": {"2026-12-01": 100.0, "2026-12-02": 101.0, "2026-12-03": 104.0},
            "SMH": {"2026-12-01": 200.0, "2026-12-02": 200.0, "2026-12-03": 213.0},
            "GLD": {"2026-12-01": 50.0, "2026-12-03": 48.0}}
views_t = [
    {"view_id": "a", "decision": "view", "topic": "ai_semis", "session": "2026-12-01", "symbol": "SMH", "benchmark": "QQQ",
     "direction": "underperform", "horizon": 20, "start_close": {"SMH": 200.0, "QQQ": 100.0}},       # SMH +6.5% vs QQQ +4%: against
    {"view_id": "b", "decision": "view", "topic": "gold", "session": "2026-12-01", "symbol": "GLD", "benchmark": "CASH",
     "direction": "underperform", "horizon": 20, "start_close": {"GLD": 50.0}},                       # GLD -4%: on track
    {"view_id": "c", "decision": "view", "topic": "nasdaq", "session": "2026-12-01", "symbol": "QQQ", "benchmark": "CASH",
     "direction": "underperform", "horizon": 20, "start_close": {"QQQ": 100.0}},
    {"view_id": "d", "decision": "view", "topic": "rates_tech", "session": "2026-12-02", "symbol": "QQQ", "benchmark": "SPY",
     "direction": "underperform", "horizon": 20, "start_close": {"QQQ": 101.0, "SPY": 1.0}},          # SPY missing: unavailable
    {"view_id": "e", "decision": "view", "topic": "gold", "session": "2026-12-03", "symbol": "GLD", "benchmark": "CASH",
     "direction": "outperform", "horizon": 20, "start_close": {"GLD": 48.0}},                         # written today: not open yet
    {"view_id": "f", "decision": "abstain", "topic": "ai_semis", "session": "2026-12-02"}]
fwd_t = ([{"group": "genuine_forward", "h": 20, "decision": "修复候选", "hit": i < 6, "matures_on": "2026-12-02"} for i in range(25)]
         + [{"group": "genuine_forward", "h": 20, "decision": "等待修复", "hit": True, "matures_on": "2026-12-03"}] * 30
         + [{"group": "genuine_forward", "h": 20, "decision": "等待修复", "hit": False, "matures_on": "2026-12-09"}] * 30)  # future
sd_t = [{"run_at": "2026-12-03T23:37:00+00:00", "records": 10, "coverage": 0.8, "quota_stop": "http_429", "ce4_fallback": 2,
         "both_pairs": 4, "direction_agree": 3, "backfill": {"remaining": 0}}]
c = dc.build("2026-12-03", views_t, [{"view_id": "c"}], closes_t, fwd_t, sd_t)
items = {v["view_id"]: v for v in c["open_views"]["items"]}
assert set(items) == {"a", "b", "d"}, items                                  # c already scored, e written today, f abstain
assert items["a"]["interim_pp"] == 2.5 and items["a"]["on_track"] is False and items["a"]["early_warning"] is False
assert items["b"]["interim_pp"] == -4.0 and items["b"]["on_track"] is True
assert items["d"]["status"] == "unavailable"
assert c["open_views"]["count"] == 2 and c["open_views"]["on_track"] == 1
assert c["diversity"]["views"] == 5 and c["diversity"]["one_way"] is False and c["diversity"]["abstentions"] == 1
assert c["diversity"]["by_direction"] == {"underperform": 4, "outperform": 1}            # view e points the other way
c1 = dc.build("2026-12-03", views_t[:4] + views_t[5:], [{"view_id": "c"}], closes_t, fwd_t, sd_t)
assert c1["diversity"]["one_way"] is True and c1["issues"][0]["kind"] == "one_way_views" and "跑输" in c1["issues"][0]["zh"]
assert c["forward_20d"]["等待修复"]["all"]["n"] == 30                         # rows maturing after the session not used
kinds = [i["kind"] for i in c["issues"]]
assert kinds == ["forward_weak_bucket", "sample_pace_short", "understanding_gap"], kinds
assert "6/25" in c["issues"][0]["zh"] and "Owner" in c["issues"][0]["zh"]
assert c["understanding"]["agree_with_old_method"]["rate"] == 0.75 and c["production_use"] is False
views_t[0]["start_close"]["SMH"] = 190.0                                     # now SMH +12.1% vs QQQ +4%: early warning
c2 = dc.build("2026-12-03", views_t, [], closes_t, fwd_t, [])
assert c2["issues"][0]["kind"] == "view_against_direction" and "AI 半导体" in c2["issues"][0]["zh"]
assert "understanding_unavailable" in [i["kind"] for i in c2["issues"]]
with tempfile.TemporaryDirectory() as d:
    for _ in range(2):
        dc.write(c, Path(d))
    log = (Path(d) / "daily_check_log.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(log) == 1 and json.loads(log[0])["issues"] == kinds
print("PASS daily check: interim per open view, early warning, one-way, weak forward bucket, understanding gap, log once")

# dc-0.2 (daily improvement check 2026-12-18): benchmark-identical symbols (fsc-1.1: QQQ, QQQM) are never a hit or
# a miss, and a run with no new records (backlog only) is not an understanding gap.
assert dc.benchmark_identical() == {"QQQ", "QQQM"}
fwd_b = fwd_t + [{"group": "genuine_forward", "h": 20, "decision": "修复候选", "symbol": s, "hit": h, "matures_on": "2026-12-02"}
                 for s, h in (("QQQ", False),) * 6 + (("QQQM", True),) * 4]
cb = dc.build("2026-12-03", views_t, [], closes_t, fwd_b, sd_t)
assert cb["forward_20d"]["修复候选"]["all"]["n"] == 25 and cb["forward_20d"]["修复候选"]["all"]["hits"] == 6, cb["forward_20d"]
sd_b = sd_t + [{"run_at": "2026-12-04T03:00:00+00:00", "records": 13, "coverage": 1.0, "quota_stop": False, "ce4_fallback": 0,
                "both_pairs": 2, "direction_agree": 2, "backfill": {"remaining": 158}, "calls": 1},
               {"run_at": "2026-12-04T23:37:00+00:00", "records": 0, "coverage": None, "quota_stop": False, "ce4_fallback": 0,
                "both_pairs": 0, "direction_agree": 0, "backfill": {"remaining": 60}, "calls": 12}]
un = dc.understanding(sd_b)
assert un["coverage"] == 1.0 and un["run_at"].startswith("2026-12-04T03") and un["latest_run_at"].startswith("2026-12-04T23"), un
assert un["backlog_remaining"] == 60 and un["calls"] == 12, un
assert "understanding_gap" not in [i["kind"] for i in dc.build("2026-12-03", views_t, [], closes_t, fwd_t, sd_b)["issues"]]
sd_q = sd_b[:-1] + [{**sd_b[-1], "quota_stop": "http_429"}]                     # a 429 in the newest run still counts
assert "understanding_gap" in [i["kind"] for i in dc.build("2026-12-03", views_t, [], closes_t, fwd_t, sd_q)["issues"]]
assert dc.understanding([{"records": 0, "coverage": None}]) == {"status": "unavailable"}
print("PASS daily check dc-0.2: benchmark-identical rows out of rates; backlog-only run is not an understanding gap")

# dc-0.5 (daily improvement check 2026-12-22, lessons E-28): `calls` counts labels; the real request count and the
# busy share come from the run's `http` field. Rows written before wxc-bot #145 have none -> unavailable, never 0.
sd_h = sd_b[:-1] + [{**sd_b[-1], "calls": 13, "models": {"gemini-3.5-flash": 6, "gemini-3.8-flash": 6, "None": 1},
                     "http": {"requests": 28, "failed": {"503": 16}}}]
uh = dc.understanding(sd_h)
assert uh["calls"] == 13 and uh["http"]["requests"] == 28 and uh["http"]["failed"] == {"503": 16}, uh
assert uh["http"]["failed_share"] == 0.571 and "16/28" in uh["http"]["note_zh"], uh
assert uh["labels_by_model"]["gemini-3.8-flash"] == 6, uh
assert dc.understanding(sd_b)["http"] == {"status": "unavailable"} and dc.understanding(sd_b)["labels_by_model"] == {}
assert dc.understanding(sd_b[:-1] + [{**sd_b[-1], "http": {"requests": 0}}])["http"] == {"status": "unavailable"}
# dc-0.7 (12/23): a low hit rate that equals the naive "everything goes this way" call is the market, not a bad rule
def fr(sym, i, dec, x):
    e = x < 0 if dec == "等待修复" else x > 0
    return {"group": "genuine_forward", "h": 20, "decision": dec, "symbol": sym, "excess_vs_qqq": x, "hit": e,
            "session": f"2026-10-{1 + i:02d}", "matures_on": f"2026-11-{1 + i:02d}"}
mk = [fr("AMD", i, "修复候选", 0.01 if i % 4 == 0 else -0.01) for i in range(27)]                 # 7/27 right
mk += [fr("MU", i, "等待修复", 0.01 if i % 4 == 0 else -0.01) for i in range(27)]                  # same market
ft7 = dc.forward_trend(mk, "2026-12-03", ["2026-12-03"], excluded=set())
nv7 = ft7["修复候选"]["naive"]
assert nv7["pooled"] == {"n": 54, "hits": 14, "rate": 0.259} and nv7["same_day_peers"] == {"rows": 27, "rate": 0.259}, nv7
assert nv7["independent_windows"] == {"n": 1, "hits": 1}, nv7                                        # 27 rows, one window
assert ft7["等待修复"]["naive"]["pooled"]["rate"] == 0.741
u_unused = dc.understanding([])
k7 = [i["kind"] for i in dc.issues([], {"one_way": False}, ft7, u_unused)]
assert "forward_bucket_like_market" in k7 and "forward_weak_bucket" not in k7, k7
bad = mk[:27] + [fr("MU", i, "等待修复", 0.01) for i in range(27)]                                   # market up, rule down
k8 = [i["kind"] for i in dc.issues([], {"one_way": False}, dc.forward_trend(bad, "2026-12-03", ["2026-12-03"], excluded=set()), u_unused)]
assert "forward_weak_bucket" in k8, k8
print("PASS daily check dc-0.7: buckets compared with the naive call; only worse-than-market is raised to the Owner")

# the response, not the request, says which model answered (3.5-flash is routed to 3.6-flash since 2026-10-08)
ll_m = __import__("learning_loop")
ll_m._call_once("p", "k", lambda *a: (200, {"model": "gemini-3.6-flash", "outputs": [{"text": "{}"}]}))
assert ll_m.SERVED["model"] == "gemini-3.6-flash"
ll_m._call_once("p", "k", lambda *a: (503, None))
assert ll_m.SERVED["model"] is None
print("PASS learning loop: served model taken from the response, never carried over")

# dc-0.6 (12/23): a gap whose ce-4 fallbacks were re-labelled by a later run is recorded as healed, not as a fix
gap = {"run_at": "2026-12-22T04:05:47+00:00", "records": 49, "coverage": 0.816, "quota_stop": "http_429",
       "ce4_fallback": 9, "retried": 0}
after = {"run_at": "2026-12-22T23:37:24+00:00", "records": 10, "coverage": 0.9, "quota_stop": False, "ce4_fallback": 1,
         "retried": 9}
u_open = dc.understanding([gap])
assert u_open["retried_later"] == 0
i_open = next(i for i in dc.issues([], {"one_way": False}, {}, u_open) if i["kind"] == "understanding_gap")
assert i_open["severity"] == "fix" and "重试" not in i_open["zh"], i_open
u_heal = dc.understanding([gap, {**after, "records": 0, "coverage": None}])   # later run only retried, no new records
assert u_heal["run_at"] == gap["run_at"] and u_heal["retried_later"] == 9, u_heal
i_heal = next(i for i in dc.issues([], {"one_way": False}, {}, u_heal) if i["kind"] == "understanding_gap")
assert i_heal["severity"] == "watch" and "已自动补上" in i_heal["zh"], i_heal
u_new = dc.understanding([gap, after])                                          # newest coverage run is the later one
assert u_new["run_at"] == after["run_at"] and u_new["retried_later"] == 0 and u_new["ce4_fallback"] == 1
print("PASS daily check dc-0.5: real HTTP requests and busy share reported apart from label calls; old rows unavailable")

# fsc-1.2-shadow in the daily check (Owner 2026-12-18): eligible-only 修复候选, forward from 12/18, recalculation apart
fwd_s = ([{"group": "genuine_forward", "h": 20, "decision": "修复候选", "symbol": "AMD", "eligible": True, "hit": i < 12,
           "session": "2026-11-02", "matures_on": "2026-12-01"} for i in range(23)]
         + [{"group": "genuine_forward", "h": 20, "decision": "修复候选", "symbol": "ORCL", "eligible": False, "hit": False,
             "session": "2026-11-02", "matures_on": "2026-12-01"}] * 30
         + [{"group": "genuine_forward", "h": 20, "decision": "修复候选", "symbol": "AVGO", "eligible": True, "hit": True,
             "session": "2026-12-18", "matures_on": "2026-12-03"}] * 2)
sh = dc.forward_trend(fwd_s, "2026-12-03", ["2026-12-01", "2026-12-02", "2026-12-03"], excluded=set())["修复候选"]["shadow_fsc_1_2"]
assert sh["forward"] == {"n": 2, "note_zh": "样本不足 20"} and sh["no_prediction"] == 30, sh
assert sh["recalculated"]["n"] == 23 and sh["recalculated"]["hits"] == 12 and "事后重算" in sh["recalculated"]["note_zh"], sh
print("PASS daily check: fsc-1.2-shadow forward vs recalculated, ineligible rows carry no prediction")

# dc-0.3 (daily improvement check 2026-12-19): each open view's own invalidation_zh re-checked from closes.
# 200-session average crossing -> fired / near / not_fired; "relative return > 0" is the outcome itself (at maturity);
# real-yield conditions stay manual. Recorded only: never changes the view or its score.
days_f = [f"2026-{m:02d}-{d:02d}" for m in range(1, 13) for d in range(1, 29)][:260]
qqq_f = {d: 100.0 for d in days_f[:255]}
qqq_f.update({days_f[255]: 99.0, days_f[256]: 99.5, days_f[257]: 101.0, days_f[258]: 98.9, days_f[259]: 99.2})
smh_f = {d: 200.0 for d in days_f[:255]} | {d: 170.0 for d in days_f[255:]}
closes_f = {"QQQ": qqq_f, "SMH": smh_f, "SPY": {d: 50.0 for d in days_f}}
s0, today_f = days_f[255], days_f[259]
views_f = [
    {"view_id": "n1", "decision": "view", "topic": "nasdaq", "session": s0, "symbol": "QQQ", "benchmark": "CASH",
     "direction": "underperform", "horizon": 20, "start_close": {"QQQ": 99.0},
     "invalidation_zh": "若QQQ在未来20个交易日内向上突破200日均线，则本观点失效。"},                 # closed above on day 257
    {"view_id": "n2", "decision": "view", "topic": "nasdaq", "session": days_f[257], "symbol": "QQQ", "benchmark": "CASH",
     "direction": "underperform", "horizon": 20, "start_close": {"QQQ": 101.0},
     "invalidation_zh": "若QQQ在未来20个交易日内向上突破200日均线，则本观点失效。"},                 # since then below, within 2%
    {"view_id": "s1", "decision": "view", "topic": "ai_semis", "session": s0, "symbol": "SMH", "benchmark": "QQQ",
     "direction": "underperform", "horizon": 60, "start_close": {"SMH": 170.0, "QQQ": 99.0},
     "invalidation_zh": "若未来60个交易日内SMH相对QQQ表现出正向超额收益，或SMH价格重新站上200日均线（price:vs_sma200 > 0），则本观点被证伪。"},
    {"view_id": "r1", "decision": "view", "topic": "rates_tech", "session": s0, "symbol": "QQQ", "benchmark": "SPY",
     "direction": "underperform", "horizon": 20, "start_close": {"QQQ": 99.0, "SPY": 50.0},
     "invalidation_zh": "若在未来20个交易日内QQQ的相对收益率超越SPY，或10年期实际收益率（DFII10）出现大幅回落，则本观点失效。"}]
cf = dc.build(today_f, views_f, [], closes_f, [], sd_b)
fz = {f["view_id"]: {c["kind"]: c for c in f["checks"]} for f in cf["falsifiers"]["items"]}
assert fz["n1"]["sma200"]["status"] == "fired" and fz["n1"]["sma200"]["fired_on"] == days_f[257], fz["n1"]
assert fz["n2"]["sma200"]["status"] == "near" and -2 < fz["n2"]["sma200"]["gap_pct"] < 0, fz["n2"]
assert fz["s1"]["sma200"]["symbol"] == "SMH" and fz["s1"]["sma200"]["status"] == "not_fired"   # not QQQ's average
assert fz["s1"]["same_as_outcome"]["status"] == "at_maturity"
assert fz["r1"]["same_as_outcome"]["status"] == "at_maturity" and fz["r1"]["other_data"]["status"] == "manual"
assert "sma200" not in fz["r1"]
assert cf["falsifiers"]["fired"] == 1 and cf["falsifiers"]["near"] == 1
kf = [i["kind"] for i in cf["issues"]]
assert "falsifier_fired" in kf and "falsifier_near" in kf, kf
assert "falsifier_not_independent" not in kf, kf
fired_zh = next(i["zh"] for i in cf["issues"] if i["kind"] == "falsifier_fired")
assert "纳指" in fired_zh and days_f[257] in fired_zh and "不改观点" in fired_zh
assert cf["open_views"]["count"] == 4                                             # views themselves untouched
cg = dc.build(today_f, [views_f[3], {**views_f[3], "view_id": "r2"}, views_f[0]], [], closes_f, [], sd_b)
# dc-0.6 (12/23): since #384 the prompt makes invalidation restate the scoring rule, so outcome-only views are counted,
# never raised as an issue asking for a condition the prompt forbids
assert "falsifier_not_independent" not in [i["kind"] for i in cg["issues"]], cg["issues"]
assert cg["falsifiers"]["outcome_only"] == 2 and "#384" in cg["falsifiers"]["outcome_only_note_zh"], cg["falsifiers"]
# dc-0.8 (12/30): a CASH-benchmark view names its benchmark as "现金基准" (the 12/24 gold row), never "CASH";
# that is still the scored outcome itself, not "unparsed"
g_cash = {"view_id": "g1", "decision": "view", "topic": "gold", "session": s0, "symbol": "SPY", "benchmark": "CASH",
          "direction": "underperform", "horizon": 60, "start_close": {"SPY": 50.0},
          "invalidation_zh": "在该期限最后一个交易日收盘时，GLD相对于现金基准的相对收益率大于0%。"}
fc = {f["view_id"]: [c["kind"] for c in f["checks"]] for f in dc.build(today_f, [g_cash], [], closes_f, [], sd_b)["falsifiers"]["items"]}
assert fc["g1"] == ["same_as_outcome"], fc
g_other = {**g_cash, "view_id": "g2", "invalidation_zh": "若金价大幅上涨，则本观点失效。"}   # no relative-return wording
fo = {f["view_id"]: [c["kind"] for c in f["checks"]] for f in dc.build(today_f, [g_other], [], closes_f, [], sd_b)["falsifiers"]["items"]}
assert fo["g2"] == ["unparsed"], fo
print("PASS daily check dc-0.8: a CASH view's \"相对于现金基准的相对收益率\" is the outcome itself, not unparsed")
assert cf["falsifiers"]["outcome_only"] == 1                                       # s1 has a 200-day check too
assert dc.sma_gaps({"2026-01-01": 1.0}, ["2026-01-01"]) == {"2026-01-01": None}   # < 200 closes: unavailable
with tempfile.TemporaryDirectory() as d:
    dc.write(cf, Path(d))
    row = json.loads((Path(d) / "daily_check_log.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert row["falsifiers"] == {"fired": 1, "near": 1} and row["version"] == dc.VERSION, row
print("PASS daily check dc-0.3: falsifier watch (200-day average fired/near, outcome-restating, manual real yield)")

# ------------------------------------------------------------------ experience memory shadow arm (design 2026-12-14 §4)
_tmp = Path(tempfile.mkdtemp())
ll.SHADOW_VIEWS = _tmp / "system_views_memory_shadow.jsonl"     # never write into the repo
ll.SHADOW_OUTCOMES = _tmp / "system_view_outcomes_memory_shadow.jsonl"
_ctx = {"price": {"close": 100.0, "ret_60": -0.05, "ret_20": -0.03, "ret_5": 0.01, "vs_sma200": -0.02}}
_ids = ll.evidence_ids(_ctx)
assert _ids, "fixture has today's evidence ids"
_today_id = sorted(_ids)[0]
_snap = {"sha256": "f" * 64, "version": "em-0.1",
         "topics": {"nasdaq": [{"id": "memory:replay:nasdaq:x", "kind": "replay_reconstruction", "h20": {"n": 76, "up": 50}}],
                    "gold": []}}
_mp = ll.memory_prompt(ll.prompt_for("nasdaq", _ctx, contract), _snap["topics"]["nasdaq"])
assert "memory:replay:nasdaq:x" in _mp and _mp.index("Experience memory") < _mp.index("Steps: 1)")
assert "Experience memory" not in ll.prompt_for("nasdaq", _ctx, contract), "production prompt unchanged"
_calls = []


def _fake(prompt, key, ans=None):
    _calls.append(prompt)
    return ({"decision": "view", "direction": "outperform", "horizon": 20, "evidence": [_today_id, "memory:replay:nasdaq:x"],
             "invalidation_zh": "到期时 QQQ 收益小于 0 算错", "confidence": "low", "reason_zh": "FIXTURE"}, 200)


_st = {"written": [{"topic": "nasdaq", "decision": "view", "view_id": "m1"}, {"topic": "gold", "decision": "view", "view_id": "m2"}]}
_o = ll.memory_shadow("2026-12-23", _st, {"nasdaq": _ctx, "gold": _ctx}, contract, chash, _snap, "k", call=_fake)
_rows = ll.read_jsonl(ll.SHADOW_VIEWS)
assert len(_calls) == 1 and len(_rows) == 1 and _o["written"][0]["topic"] == "nasdaq"
assert [s["topic"] for s in _o["skipped"]] == ["gold"] and "还没有经验记忆" in _o["skipped"][0]["reason_zh"]
_r = _rows[0]
assert _r["arm"] == "memory_shadow" and _r["counted_by_pass_gate"] is False and _r["main_view_id"] == "m1"
assert _r["memory_cited"] == ["memory:replay:nasdaq:x"] and _r["memory_sha"] == "f" * 64 and _r["direction"] == "outperform"
assert _r["view_id"] != ll.sha(f"2026-12-23|nasdaq|{chash}")[:20], "shadow id never collides with the main view"
assert not ll.read_jsonl(ll.VIEWS) or all(v.get("arm") != "memory_shadow" for v in ll.read_jsonl(ll.VIEWS))
# same session again: nothing new (append-only, one shadow per topic per session)
ll.memory_shadow("2026-12-23", _st, {"nasdaq": _ctx, "gold": _ctx}, contract, chash, _snap, "k", call=_fake)
assert len(_calls) == 1 and len(ll.read_jsonl(ll.SHADOW_VIEWS)) == 1
# budget: three main calls already used -> no shadow call (never beyond LOOP_CALLS)
_st3 = {"written": [{"topic": t, "decision": "view", "view_id": t} for t in ("nasdaq", "ai_semis", "rates_tech")]}
_o3 = ll.memory_shadow("2026-12-24", _st3, {t: _ctx for t in ("nasdaq", "ai_semis", "rates_tech")}, contract, chash,
                       {**_snap, "topics": {t: _snap["topics"]["nasdaq"] for t in ("nasdaq", "ai_semis", "rates_tech")}},
                       "k", call=_fake)
assert len(_calls) == 1 and not _o3["written"] and all("预留" in s["reason_zh"] for s in _o3["skipped"])
# memory-only evidence -> abstention (design rule 5)
_v = ll.validate_memory({"decision": "view", "direction": "outperform", "horizon": 20, "evidence": ["memory:replay:nasdaq:x"],
                         "invalidation_zh": "x", "confidence": "low"}, contract, _ids, {"memory:replay:nasdaq:x"})
assert _v["decision"] == "abstain" and "经验记忆" in _v["abstain_reason_zh"]
# switch off: no call at all
ll.MEMORY_SHADOW = False
assert ll.memory_shadow("2026-12-28", _st, {"nasdaq": _ctx}, contract, chash, _snap, "k", call=_fake)["on"] is False
ll.MEMORY_SHADOW = True
assert len(_calls) == 1
print("PASS memory shadow arm: separate file, within the loop's call reserve, memory never the only evidence, off switch")
# dc-0.4 sample pace (W51, lessons E-27): independent views as pass_gate_v1 §2 counts them, rule-based ceiling per gate date
_pv = [{"view_id": "p1", "decision": "view", "topic": "nasdaq", "direction": "underperform", "horizon": 20, "session": "2026-12-10"},
       {"view_id": "p2", "decision": "view", "topic": "nasdaq", "direction": "underperform", "horizon": 20, "session": "2026-12-11"},  # merged
       {"view_id": "p3", "decision": "view", "topic": "nasdaq", "direction": "outperform", "horizon": 20, "session": "2026-12-14"},   # other way
       {"view_id": "p4", "decision": "view", "topic": "nasdaq", "direction": "underperform", "horizon": 20, "session": "2026-12-28"}, # 10+ later
       {"view_id": "p5", "decision": "view", "topic": "gold", "direction": "underperform", "horizon": 60, "session": "2026-12-09"},
       {"view_id": "p6", "decision": "abstain", "topic": "ai_semis", "session": "2026-12-09"}]
assert [v["view_id"] for v in dc.independent_views(_pv)] == ["p5", "p1", "p3", "p4"]
assert [v["view_id"] for v in dc.independent_views(_pv, 20)] == ["p1", "p3", "p4"]
_sp = dc.sample_pace(_pv[:3] + _pv[4:], "2026-12-18")
assert _sp["independent_20"] == 2 and _sp["independent_all"] == 3 and _sp["matured_20"] == 0
_m = _sp["by_date"]["2027-03-31"]
assert _m["last_write_session"] == "2027-03-02" and _m["matured_by_then_so_far"] == 2
# nasdaq next eligible 12/28 (10 sessions after 12/14), gold 12/23, ai_semis and rates_tech from 12/21: 5 slots each
assert _m["ceiling"] == 2 + 5 * 4 and _m["reachable"] is False, _m
assert dc.sample_pace(_pv, "2026-12-18")["by_date"]["2027-04-30"]["last_write_session"] == "2027-04-02"  # a session (Fri), not the weekend after it
for _v in _pv[:5]:
    _v.update(symbol="GLD" if _v["topic"] == "gold" else "QQQ", benchmark="CASH",
              start_close={"GLD" if _v["topic"] == "gold" else "QQQ": 1.0})
_c = dc.build("2026-12-18", _pv[:3] + _pv[4:], [], {"QQQ": {"2026-12-18": 1.0}, "GLD": {"2026-12-18": 1.0}}, [], [])
_i = [i for i in _c["issues"] if i["kind"] == "sample_pace_short"]
assert _i and "最多 22 个" in _i[0]["zh"] and _c["sample_pace"]["need"] == 30
print("PASS daily check dc-0.4: sample pace counts independent views like pass_gate_v1 and states the rule-based ceiling")

# 2026-12-28 (lessons E-37): GitHub started the 08:15Z Daily at 18:56Z, after the 12/28 open. The loop wrote a
# 12/24 gold view with attested_forward=false and spent 2 Gemini calls. Once the next session has opened, no call.
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    ll.VIEWS, ll.OUTCOMES, ll.STATUS = d / "v.jsonl", d / "o.jsonl", d / "s.json"
    ll.SHADOW_VIEWS = d / "sv.jsonl"
    ll.fetch_json = lambda url, lines=False: [] if lines else {}   # quota gate open, no author claims
    latest = max(ll.load_closes()["QQQ"])
    _ls = __import__("datetime").date.fromisoformat(latest)
    _nxt = ll.tc.next_session(_ls)
    _orig_plan, _orig_sel, _orig_call = ll.plan, ll.select_topics, ll.call_gemini
    ll.select_topics = lambda *a, **k: ([{"topic": "gold", "score": 0, "periodic": True, "why_zh": ["FIXTURE"]}], [])
    _late_calls = []
    ll.call_gemini = lambda *a, **k: (_late_calls.append(1), (None, 503))[1]
    os.environ["LEARNING_LOOP_LIVE"] = "1"; os.environ["GEMINI_API_KEY"] = "test-not-a-key"
    try:
        # after the next session's open (14:30Z) but before its close: latest completed session is still `latest`
        assert ll.tc.expected_latest_completed_session(datetime.combine(_nxt, __import__("datetime").time(19, 6), timezone.utc)).isoformat() == latest
        assert ll.main(["--now", f"{_nxt.isoformat()}T19:06:00+00:00"]) == 0
        st = json.loads(ll.STATUS.read_text(encoding="utf-8"))
        assert _late_calls == [] and not ll.VIEWS.exists(), st
        assert "不算前瞻" in st["skipped_reason_zh"] and st["planned"], st
        # a fresh run (same evening) still calls; switch off restores the old behaviour
        assert ll.main(["--now", f"{latest}T23:30:00+00:00"]) == 0
        assert len(_late_calls) == 1 and "不算前瞻" not in str(json.loads(ll.STATUS.read_text(encoding="utf-8"))["skipped_reason_zh"])
        ll.STALE_GUARD = False
        assert ll.main(["--now", f"{_nxt.isoformat()}T19:06:00+00:00"]) == 0
        assert len(_late_calls) == 2
    finally:
        ll.STALE_GUARD = True
        os.environ.pop("LEARNING_LOOP_LIVE", None); os.environ.pop("GEMINI_API_KEY", None)
        ll.select_topics, ll.call_gemini = _orig_sel, _orig_call
print("PASS learning loop: no Gemini call once the next session has opened (late Daily), off switch restores it")
