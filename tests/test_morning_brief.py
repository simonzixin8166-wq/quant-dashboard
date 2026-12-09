"""Morning brief: honest about late data, Owner's tiers, shock events (retracted skipped), calendar in Shanghai
time, one send per day plus one update when the close arrives late. Synthetic inputs, no network."""
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import morning_brief as mb

tiers = json.loads((ROOT / "config" / "playbooks.public.json").read_text(encoding="utf-8"))["core_tiers"]
NOW = datetime(2026, 11, 13, 0, 37, tzinfo=timezone.utc)          # Fri 08:37 Shanghai; expected session 11/12


def row(d, close, dd, chg=0.01):
    return {"date": d, "close": close, "strategy_drawdown": dd, "ath_is_true": True, "ath_validation": "PASS", "day_chg": chg}


def data(d):
    return {"stocks": {"NVDA": row(d, 166.19, -0.3, -0.0434)}, "index": {"QQQ": row(d, 680, -0.108, -0.015), "SMH": row(d, 490, -0.27, -0.03)},
            "market_indicators": {"ixic": row(d, 25000, -0.1, -0.012), "spx": row(d, 7550, -0.03, -0.006),
                                  "vix": {"date": d, "close": 20.4, "day_chg": 0.11}},
            "core": {"QQQM": row(d, 280.1, -0.1083), "VGT": row(d, 111.0, -0.152), "QLD": row(d, 79.0, -0.2226)}}


shock = {"events": [
    {"event_id": "NVDA@x", "subject": "NVDA", "kind": "company", "severity": "high", "first_seen": "2026-11-12T13:05:13+00:00",
     "quote": {"move_total": -0.0743}, "advice": ["核心…", "NVDA：管理层或治理事件，结果未定。", "期权：…", "研究提示…"],
     "upcoming": [{"date": "2026-11-17", "title_zh": "NVDA 财报"}]},
    {"event_id": "AMD@x", "subject": "AMD", "kind": "company", "severity": "medium", "first_seen": "2026-11-12T13:05:13+00:00",
     "quote": {"move_total": 0.0544}, "advice": ["核心…", "AMD：原因未经核实前…", "同期 NVDA 也有事件，两者可能相关（未核实）。"]},
    {"event_id": "X@x", "subject": "X", "kind": "company", "severity": "medium", "retracted": True,
     "first_seen": "2026-11-12T13:05:13+00:00", "quote": {"move_total": 0.09}, "advice": []},
    {"event_id": "OLD@x", "subject": "OLD", "kind": "company", "severity": "high", "first_seen": "2026-11-01T13:05:13+00:00",
     "quote": {"move_total": 0.09}, "advice": []}]}
calendar = {"events": [{"date": "2026-11-13", "title_zh": "美国 PPI", "datetime": "2026-11-13T08:30:00-05:00"},
                       {"date": "2026-11-17", "title_zh": "NVDA 财报", "time_status": "unofficial_date"},
                       {"date": "2026-11-30", "title_zh": "远期", "datetime": None}]}
learn = {"learning_state": "UNPROVEN", "measures": {
    "understanding": {"production": {"recall": {"k": 27, "n": 70}}, "rows": [{"extractor": "gemini-claims-0.2", "status": "partial", "answered_posts": 51}]},
    "judgments": {"observations": 672}, "experience": {"h20": {"scored": 110, "hits": 77}}}}
status = {"overall": "running", "active_module_failures": {}}
common = dict(tiers=tiers, shock=shock, calendar=calendar, learn=learn, status=status)

b = mb.build(now=NOW, data=data("2026-11-12"), **common)
t = b["text"]
assert b["fresh"] and "尚未更新" not in t and "MyAlpha 早报 · 11/13 五" in t
assert "QQQM 回撤 10.8%（已到接近一级线，距一级 1.2%）" in t and "VGT 回撤 15.2%（已到一级线，距二级 4.8%）" in t
assert "QLD 回撤 22.3%（正常区，距一级 2.7%）" in t
lines = t.splitlines()
i = lines.index("突发事件：")
assert lines[i + 1].startswith("· [高] NVDA 11/12 收盘 -4.3%（发现时 -7.4%）：管理层/治理事件") and "11/17 NVDA 财报" in lines[i + 1]
assert "AMD +5.4%：同行联动，可能与 NVDA 事件相关" in t and " X " not in t and "OLD" not in t
assert "今天 美国 PPI（北京 11/13 21:30）" in t and "11/17" not in t.split("日程")[1].split("\n")[0]
assert "Gemini 进行中 51/85" in t and "生产召回率 27/70" in t and "系统：正常" in t and t.endswith(mb.DISCLAIMER)
print("PASS content: tiers, shock events (high first, retracted/old skipped), Shanghai times, learning, health")

stale = mb.build(now=NOW, data=data("2026-11-11"), **common)
assert not stale["fresh"] and "⚠ 美股 2026-11-12 收盘数据尚未更新（最新 2026-11-11）" in stale["text"] and "数据未到" in stale["text"]
assert "NVDA 11/11 收盘" not in stale["text"] and "NVDA -7.4%" in stale["text"], "a close before the event is not shown"
print("PASS late close is said plainly, never filled in")

d = Path(tempfile.mkdtemp())
sent = []
kw = dict(state_path=d / "s.json", out_path=d / "o.json", send=lambda x: sent.append(x) or "sent", **common)
mb.run(now=NOW, data=data("2026-11-11"), **kw)
mb.run(now=NOW.replace(hour=1), data=data("2026-11-11"), **kw)
assert len(sent) == 1
mb.run(now=NOW.replace(hour=2), data=data("2026-11-12"), **kw)
assert len(sent) == 2 and sent[1].startswith("MyAlpha 早报（收盘数据已更新）")
mb.run(now=NOW.replace(hour=3), data=data("2026-11-12"), **kw)
assert len(sent) == 2
print("PASS one brief per day; one update when the close arrives late")

# 2026-11-30 / 12-02 / 12-03: a second chained run started from a commit older than the first run's push, saw no send
# for the day and sent the brief again; its push then failed. The committed state on main is read before sending.
sent.clear()
d2 = Path(tempfile.mkdtemp())
kw2 = dict(kw, state_path=d2 / "s.json", out_path=d2 / "o.json")
day = mb.build(now=NOW, data=data("2026-11-12"), **common)["local_date"]
committed = {day: {"status": "sent", "fresh": True, "at": "2026-11-12T23:00:00+00:00"}}
r = mb.run(now=NOW, data=data("2026-11-12"), remote=committed, **kw2)
assert not sent and r["delivery"] == "already_sent_elsewhere"
assert not (d2 / "s.json").exists() and not (d2 / "o.json").exists(), "nothing to commit, so no rebase conflict"
# the committed send was stale and this run has the close: exactly one update, marked as such
r = mb.run(now=NOW, data=data("2026-11-12"), remote={day: {"status": "sent", "fresh": False, "at": "x"}}, **kw2)
assert len(sent) == 1 and sent[0].startswith("MyAlpha 早报（收盘数据已更新）") and r["delivery"] == "sent"
# git unavailable (remote None) or an older committed state: behaviour is unchanged
sent.clear()
d4 = Path(tempfile.mkdtemp())
kw4 = dict(kw, state_path=d4 / "s.json", out_path=d4 / "o.json")
assert mb.run(now=NOW, data=data("2026-11-12"), remote=None, **kw4)["delivery"] == "sent"
assert mb.run(now=NOW.replace(hour=1), data=data("2026-11-12"), remote={"2026-11-01": {"status": "sent", "fresh": True}},
              **kw4)["delivery"] == "already_sent" and len(sent) == 1
assert mb.merge_state({"a": {"status": "sent", "fresh": True}}, {"a": {"status": "sent", "fresh": False}})["a"]["fresh"]
assert mb.remote_state(rel="no/such/file.json") is None
print("PASS a run started from an older commit never re-sends the day's brief (committed state wins)")

wf = (ROOT / ".github/workflows/morning-brief.yml").read_text(encoding="utf-8")
assert "privacy_canary_scan.py --staged" in wf and "37 0 * * *" in wf
print("PASS workflow wiring")

# event chain: a run outside the Shanghai morning never sends (the 08:15 Daily finishes after midnight Shanghai)
sent.clear()
d3 = Path(tempfile.mkdtemp())
kw3 = dict(kw, state_path=d3 / "s.json", out_path=d3 / "o.json")
late = mb.run(now=datetime(2026, 11, 13, 16, 58, tzinfo=timezone.utc), data=data("2026-11-12"), **kw3)   # 00:58 SH
early = mb.run(now=datetime(2026, 11, 12, 21, 50, tzinfo=timezone.utc), data=data("2026-11-12"), **kw3)  # 05:50 SH
assert not sent and late["delivery"] == "outside_window_early" and early["delivery"] == "outside_window_early"
assert mb.window(datetime(2026, 11, 13, 4, 30, tzinfo=timezone.utc)) == "late"                          # 12:30 SH
assert "workflow_run" in wf and "Daily Dashboard Update" in wf and "--wait" in wf
import daily_guardian as dg  # noqa: E402
assert dg.CHAINED_AFTER_DAILY == ("shock-event-watch.yml", "morning-brief.yml")
sw = (ROOT / ".github/workflows/shock-event-watch.yml").read_text(encoding="utf-8")
assert "workflow_run" in sw and "Daily Dashboard Update" in sw
# both run right after Daily outside the production-writer lock: a raced push is retried, never dropped (11/15 02:03Z)
sa = (ROOT / ".github/workflows/server-action-watch.yml").read_text(encoding="utf-8")   # 11/16, 11/17 lost pushes
for t in (wf, sw, sa):
    assert "for attempt in 1 2 3 4 5" in t and 'test "$pushed" -eq 1' in t and "&& git push)" not in t
print("PASS event chain: brief and shock watch follow every Daily; Guardian chains its own dispatch; morning window")

# audit 2026-12-05 P0-3: the brief never shows a hit count pooled across decision classes
_ll = mb.learning_line({"learning_state": "UNPROVEN", "measures": {"judgments": {"observations": 1062},
                        "experience": {"h20": {"scored": 482, "episode_scored": 122, "pooled_rate": None}}}})
assert "命中" not in _ll.replace("不合并算命中率", "") and "独立判断 122" in _ll, _ll
print("PASS morning brief: no pooled hit count")

# 2026-12-09: three briefs. Two runs chained to two Dailies woke at 07:00 together (one stale, from a Daily before
# the close) and both sent; the fresh one's push failed, so the 08:37 backstop sent a third. A chained run sends
# only when it has the close and no newer Daily has pushed; otherwise it writes nothing.
sent.clear()
d5 = Path(tempfile.mkdtemp())
kw5 = dict(kw, state_path=d5 / "s.json", out_path=d5 / "o.json")
r = mb.run(now=NOW, data=data("2026-11-11"), remote={}, chained=True, **kw5)            # stale, chained
assert r["delivery"] == "deferred_until_fresh" and not sent and not (d5 / "s.json").exists() and not (d5 / "o.json").exists()
r = mb.run(now=NOW, data=data("2026-11-12"), remote={}, chained=True, newer_daily=True, **kw5)   # fresh, older Daily
assert r["delivery"] == "deferred_newer_daily" and not sent and not (d5 / "s.json").exists()
r = mb.run(now=NOW, data=data("2026-11-12"), remote={}, chained=True, newer_daily=False, **kw5)  # newest fresh Daily
assert r["delivery"] == "sent" and len(sent) == 1 and not sent[0].startswith("MyAlpha 早报（收盘数据已更新）")
# the backstop (schedule / dispatch, not chained) still sends a stale brief when no fresh Daily came: unchanged
sent.clear()
d6 = Path(tempfile.mkdtemp())
kw6 = dict(kw, state_path=d6 / "s.json", out_path=d6 / "o.json")
assert mb.run(now=NOW, data=data("2026-11-11"), remote={}, chained=False, **kw6)["delivery"] == "sent" and len(sent) == 1
assert mb.newer_daily_on_main(rel="no/such/file.json") is False, "git unavailable or file missing -> fail open"
print("PASS a chained brief sends only from the newest Daily with the close; the backstop still covers a late close")
