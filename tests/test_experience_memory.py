"""Experience memory v0: no look-ahead, count-only below 20, deterministic snapshot, fallback match, no network."""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import experience_memory as em  # noqa: E402


def write(p: Path, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    em.ARCHIVE, em.EVENTS = d / "archive", d / "events"
    key = "STABLE|STABLE|NORMAL|HOT|EASY|NEUTRAL"
    write(em.ARCHIVE / "macro_regime_observations.jsonl",
          [{"as_of": "2026-12-01", "regime_key": key}, {"as_of": "2026-12-20", "regime_key": "RISING|RISING|X|X|X|X"}])
    # 25 matured on or before 12/11 with the same rates|real-yield prefix (other parts differ), 5 maturing later
    macro = [{"horizon_sessions": 20, "regime_key": "STABLE|STABLE|NORMALIZING|HOT|NEUTRAL|NEUTRAL",
              "horizon_end": f"2026-11-{10 + i:02d}", "spy_return_pct": (1.0 if i % 5 else -2.0)} for i in range(20)]
    macro += [{"horizon_sessions": 20, "regime_key": key, "horizon_end": "2026-12-11", "spy_return_pct": 0.5}] * 5
    macro += [{"horizon_sessions": 20, "regime_key": key, "horizon_end": "2026-12-15", "spy_return_pct": 9.9}] * 5
    macro += [{"horizon_sessions": 5, "regime_key": key, "horizon_end": "2026-12-01", "spy_return_pct": 9.9}] * 30
    write(em.ARCHIVE / "macro_regime_outcomes.jsonl", macro)
    fwd = [{"group": "genuine_forward", "h": 20, "symbol": "NVDA", "decision": "等待修复", "hit": i < 15,
            "excess_vs_qqq": -0.02, "matures_on": "2026-12-01"} for i in range(21)]
    fwd += [{"group": "genuine_forward", "h": 20, "symbol": "AMD", "decision": "修复候选", "hit": True,
             "excess_vs_qqq": 0.03, "matures_on": "2026-12-01"}] * 3
    fwd += [{"group": "genuine_forward", "h": 20, "symbol": "AMD", "decision": "修复候选", "hit": False,
             "excess_vs_qqq": -0.03, "matures_on": "2026-12-30"}] * 40           # not matured yet at 12/11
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
    assert m["match"] == "rates_real_yield" and m["n"] == 25 and m["up"] == 21, m   # full key had 5 < 20 -> fallback
    assert 0 < m["up_rate_ci95"][0] < m["up_rate"] < m["up_rate_ci95"][1] < 1, m
    semis = {i["id"]: i for i in t["ai_semis"]}
    w = semis["memory:fwd:semis:等待修复:20"]
    assert w["n"] == 21 and w["hit"] == 15 and w["distinct_symbols"] == 1, w          # promoted, AAPL, non-bool excluded
    r = semis["memory:fwd:semis:修复候选:20"]
    assert r["n"] == 3 and "hit" not in r and "hit_rate" not in r and "样本不足" in r["note_zh"], r   # count only
    ev = t["rates_tech"][-1]
    assert ev["id"] == "memory:event:cpi_2026_11" and ev["checkpoint"] == "T+1" and ev["qqq_change_pct"] == -2.0, ev
    assert t["gold"] == [] and snap["production_use"] is False
    assert all("买" not in json.dumps(i, ensure_ascii=False) for v in t.values() for i in v)   # facts, no calls
    assert em.build("2026-12-11")["sha256"] == snap["sha256"]                                  # deterministic
    print("PASS experience memory: matured-before-session only, fallback match, count-only below 20, deterministic")

    # system's own matured views feed memory:self once they exist (from 2027-01-11)
    write(em.ARCHIVE / "system_view_outcomes.jsonl",
          [{"topic": "gold", "hit": True, "matures_on": "2026-12-01"}, {"topic": "gold", "hit": False, "matures_on": "2027-01-30"}])
    g = em.build("2026-12-11")["topics"]["gold"]
    assert g and g[0]["id"] == "memory:self:gold" and g[0]["n"] == 1 and "hit_rate" not in g[0], g
    print("PASS experience memory: own matured views counted, future ones not")

    # main writes latest.json and logs each (session, sha) once
    out = d / "mem"
    for _ in range(2):
        assert em.main(["--now", "2026-12-12T03:00:00+00:00", "--out-dir", str(out)]) == 0
    log = [json.loads(x) for x in (out / "snapshots.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(log) == 1 and log[0]["session"] == "2026-12-11", log
    assert json.loads((out / "latest.json").read_text(encoding="utf-8"))["sha256"] == log[0]["sha256"]
    print("PASS experience memory: snapshot written, hash logged once per session")
