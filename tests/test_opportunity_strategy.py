from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from opportunity_strategy import decide_tqqq_state, build_leaps_radar, build_leverage_rebound_signal, merge_alert_history


target, rule, _ = decide_tqqq_state(67, {"hard_exit": True, "full_restore": True})
assert (target, rule) == (0, "hard_exit")

target, rule, _ = decide_tqqq_state(67, {"tier2": True, "tier1": True})
assert (target, rule) == (0, "tier2")

target, rule, _ = decide_tqqq_state(67, {"tier1": True})
assert (target, rule) == (33, "tier1")

target, rule, _ = decide_tqqq_state(0, {"oversold_restore": True})
assert (target, rule) == (33, "partial_restore")

target, rule, _ = decide_tqqq_state(33, {"full_restore": True})
assert (target, rule) == (67, "full_restore")

target, rule, _ = decide_tqqq_state(0, {})
assert (target, rule) == (0, "hold")

rows = []
for i in range(240):
    # Latest close is depressed enough to trigger a candidate/strong setup.
    close = 100 + i * .15 if i < 225 else 133 - (i - 225) * 1.2
    rows.append({"datetime": f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}", "close": close})

radar = build_leaps_radar({"QQQ": rows, "SMH": rows, "VGT": rows}, 22)
assert radar["risk_limits"] == {"single_pct": .01, "total_pct": .03}
assert all(row["available"] for row in radar["assets"])
assert all(row["status"] in {"watch", "candidate", "strong"} for row in radar["assets"])

history = merge_alert_history([], {"available": True, "changed": True, "target_position": 0, "date": "2026-09-25", "action": "硬退出"}, radar)
assert any(row["kind"] == "TQQQ_X2" for row in history)
assert len({(x["date"], x["kind"], x["symbol"]) for x in history}) == len(history)

print("test_opportunity_strategy.py: all assertions passed")


# V6.8.2 rebound context: no material drawdown => no alert.
flat_rows=[{"datetime":f"2026-{1+i//28:02d}-{1+i%28:02d}","close":100+i*.2} for i in range(240)]
flat_vix=[{"datetime":x["datetime"],"close":16} for x in flat_rows]
inactive=build_leverage_rebound_signal(flat_rows,flat_vix,{"available":True,"status_label":"X2目标敞口","action":"保持"},radar,{"b20":.55,"b50":.55,"slope_10d":.05})
assert inactive["status"]=="inactive"
assert inactive["trigger_8"] is False

# 12%+ correction with repair should enter a comparison window, never an order.
reb=[]
for i in range(240):
    if i<220: close=100+i*.25
    elif i<232: close=155-(i-220)*2.7
    else: close=122+(i-232)*2.0
    reb.append({"datetime":f"2026-{1+i//28:02d}-{1+i%28:02d}","close":close})
reb_vix=[{"datetime":x["datetime"],"close":18 if i>231 else 24} for i,x in enumerate(reb)]
sig=build_leverage_rebound_signal(reb,reb_vix,{"available":True,"status_label":"部分敞口","action":"恢复部分敞口"},radar,{"b20":.45,"b50":.44,"slope_10d":.08})
assert sig["available"] is True
assert sig["trigger_10"] is True
assert sig["status"] in {"watch","candidate","risk"}
assert "不修改TQQQ X2" in sig["guardrail"]
assert sig["source_method"]["author"].startswith("lionhill")

# 2026-12-11/12: the late follow-up Daily (~01:30Z) built X2 from Yahoo 5y data ending one session earlier than the
# close-run Daily had already written; docs/data.json rolled back to the older session and today_actions marked
# tqqq_x2 untrusted. A later run must never replace a newer closed-session state with an older one.
from opportunity_strategy import keep_newer_tqqq_x2
_old = {"available": True, "date": "2026-12-11", "rule": "hard_exit", "target_position": 0, "changed": False}
_new = {"available": True, "date": "2026-12-10", "rule": "hard_exit", "target_position": 0, "changed": False}
_kept = keep_newer_tqqq_x2(_new, _old)
assert _kept["date"] == "2026-12-11" and _kept["kept_from_previous_run"]["rejected_date"] == "2026-12-10"
assert "kept_from_previous_run" not in _old                      # the previous state itself is not mutated
_newer = dict(_new, date="2026-12-14")
assert keep_newer_tqqq_x2(_newer, _old) is _newer                # a newer session always wins
_same = dict(_new, date="2026-12-11", rule="hold")
assert keep_newer_tqqq_x2(_same, _old) is _same                  # same session: the fresh computation wins
assert keep_newer_tqqq_x2({"available": False, "error": "x"}, _old)["available"] is False   # errors stay visible
assert keep_newer_tqqq_x2(_new, None) is _new and keep_newer_tqqq_x2(_new, {"available": False}) is _new
_src = (Path(__file__).resolve().parents[1] / "scripts" / "fetch_and_build.py").read_text(encoding="utf-8")
assert 'keep_newer_tqqq_x2(build_tqqq_x2_strategy(' in _src and 'old_data.get("tqqq_x2")' in _src
print("test_opportunity_strategy.py: X2 no-rollback guard passed")
