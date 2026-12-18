"""fsc-1.1 parallel view (Owner 10/30; GPT 6513028156 §1.5, 6537701769 §4.4): QQQ/QQQM leave hit/miss; same rules
otherwise; derived from fsc-1.0 rows (never writes outcome rows, never rescores); fsc-1.0 stays official."""
import copy, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import forward_outcome_ledger as fol

c10, d10 = fol.load_contract()
c11, d11 = fol.load_contract_v11()
assert d10 == "3eb0efc58e3eba8b" and d11 == fol.PINNED_V11[1] and c11["based_on"]["hash"] == d10
# only the benchmark-identical keys differ from fsc-1.0
extra = set(c11["rules"]) - set(c10["rules"])
assert extra == {"benchmark_identical_symbols", "benchmark_identical_policy"}
assert all(c11["rules"][k] == c10["rules"][k] for k in c10["rules"])
assert c11["rules"]["benchmark_identical_symbols"] == ["QQQ", "QQQM"] and c11["status"] == "parallel_view"
# a changed v1.1 rule is refused (no silent edits)
bad = copy.deepcopy(c11); bad["rules"]["benchmark_identical_symbols"] = ["QQQ"]
p = ROOT / "tests" / "_tmp_v11.json"; p.write_text(json.dumps(bad))
try:
    fol.load_contract_v11(p); raise AssertionError("mismatch accepted")
except fol.ContractError:
    pass
finally:
    p.unlink()

def row(sym, hit, status="matured", dec="等待修复"):
    return {"outcome_id": sym + str(hit), "event_id": sym, "group": "promoted", "h": 20, "symbol": sym, "decision": dec,
            "eligible": False, "session": "2026-09-29", "status": status, "hit": hit, "market_mode": "normal"}
cur = [row("QQQ", False), row("QQQM", True), row("SMH", True), row("TSLA", False), row("AMD", "abstain", dec="继续观察"),
       row("IREN", None, status="unavailable")]
before = json.dumps(cur, sort_keys=True)
v = fol.view_v11(cur, c11)
assert json.dumps(cur, sort_keys=True) == before                    # originals untouched
sc10 = fol.scorecard(cur, {}, "2026-10-30", c10, d10, "t")
sc11 = fol.scorecard(v, {}, "2026-10-30", c10, d10, "t")
cell = lambda sc: next(c for c in sc["cells"] if c["decision"] == "等待修复")
assert (cell(sc10)["scored"], cell(sc10)["hits"], cell(sc10)["benchmark_identical"]) == (4, 2, 0)
assert (cell(sc11)["scored"], cell(sc11)["hits"], cell(sc11)["benchmark_identical"]) == (2, 1, 2)
# real committed data: v1.1 removes exactly the QQQ/QQQM scored rows and nothing else
outs = fol.read_jsonl(fol.OUTCOMES)
n_bi = sum(1 for o in outs if o["symbol"] in ("QQQ", "QQQM") and o["status"] == "matured" and o["hit"] in (True, False))
s10 = sum(c["scored"] for c in fol.scorecard(outs, {}, "x", c10, d10, "t")["cells"])
s11 = sum(c["scored"] for c in fol.scorecard(fol.view_v11(outs, c11), {}, "x", c10, d10, "t")["cells"])
assert s10 - s11 == n_bi, (s10, s11, n_bi)
src = (ROOT / "scripts" / "forward_outcome_ledger.py").read_text(encoding="utf-8")
assert '"official": False' in src and "parallel_views" in src
print(f"PASS fsc-1.1 parallel view: QQQ/QQQM out of hit/miss ({n_bi} committed rows), fsc-1.0 unchanged and official")

# fsc-1.2-shadow (Owner 2026-12-18, shadow test): as fsc-1.1, plus 修复候选 with eligible=false -> 继续观察 (no prediction);
# rows observed before forward_from_session are an after-the-fact recalculation, never pooled with the forward rows.
c12, d12 = fol.load_contract_v12s()
assert d12 == fol.PINNED_V12S[1] and c12["based_on"]["hash"] == d11 and c12["status"] == "shadow"
assert {k for k in c12["rules"] if k not in c11["rules"]} == {"ineligible_reclass", "ineligible_reclass_policy",
                                                               "forward_from_session", "forward_from_policy"}
assert all(c12["rules"][k] == c11["rules"][k] for k in c11["rules"])            # everything else as fsc-1.1
assert c12["rules"]["ineligible_reclass"] == {"修复候选": "继续观察"} and c12["rules"]["forward_from_session"] == "2026-12-18"
bad = copy.deepcopy(c12); bad["rules"]["ineligible_reclass"] = {"修复候选": "继续观察", "等待修复": "继续观察"}
p = ROOT / "tests" / "_tmp_v12.json"; p.write_text(json.dumps(bad, ensure_ascii=False))
try:
    fol.load_contract_v12s(p); raise AssertionError("changed shadow contract accepted")
except fol.ContractError:
    pass
finally:
    p.unlink()

def row12(sym, dec, el, hit, sess, status="matured"):
    return {"outcome_id": f"{sym}{dec}{el}{hit}{sess}", "event_id": sym + sess, "group": "genuine_forward", "h": 20,
            "symbol": sym, "decision": dec, "eligible": el, "session": sess, "status": status, "hit": hit, "market_mode": "normal"}
cur12 = [row12("AMD", "修复候选", False, False, "2026-12-18"), row12("AVGO", "修复候选", True, True, "2026-12-21"),
         row12("TSLA", "修复候选", False, True, "2026-11-02"), row12("NVDA", "修复候选", True, False, "2026-11-02"),
         row12("QQQ", "修复候选", True, False, "2026-12-21"), row12("MU", "等待修复", False, True, "2026-12-21"),
         row12("ORCL", "修复候选", False, None, "2026-12-22", status="unavailable")]
before = json.dumps(cur12, sort_keys=True)
fwd12, rec12 = fol.view_v12s(cur12, c12)
assert json.dumps(cur12, sort_keys=True) == before                              # originals untouched
assert {o["symbol"] for o in fwd12} == {"AMD", "AVGO", "QQQ", "MU", "ORCL"} and {o["symbol"] for o in rec12} == {"TSLA", "NVDA"}
by = {o["symbol"]: o for o in fwd12 + rec12}
assert by["AMD"]["decision"] == "继续观察" and by["AMD"]["hit"] == "abstain"      # ineligible: no prediction
assert by["TSLA"]["hit"] == "abstain"                                            # a past hit is not kept either
assert by["AVGO"]["hit"] is True and by["NVDA"]["hit"] is False                  # eligible: scored as fsc-1.1
assert by["QQQ"]["hit"] == "benchmark_identical" and by["MU"]["hit"] is True     # fsc-1.1 rule kept; other classes untouched
assert by["ORCL"]["status"] == "unavailable" and by["ORCL"]["hit"] is None       # missing data stays unavailable
cellf = lambda rows, dec, el: next(c for c in fol.scorecard(rows, {}, "x", c10, d10, "t")["cells"]
                                   if c["decision"] == dec and c["eligible"] is el)
assert (cellf(fwd12, "修复候选", True)["scored"], cellf(fwd12, "修复候选", True)["hits"]) == (1, 1)
assert cellf(fwd12, "继续观察", False)["abstain"] == 1
# committed data: the recalculated view drops exactly the ineligible 修复候选 scored rows (QQQ/QQQM already out)
f_all, r_all = fol.view_v12s(outs, c12)
n_inel = sum(1 for o in fol.view_v11(outs, c11) if o["decision"] == "修复候选" and o.get("eligible") is False
             and o["status"] == "matured" and o["hit"] in (True, False))
s12 = sum(c["scored"] for c in fol.scorecard(f_all + r_all, {}, "x", c10, d10, "t")["cells"])
assert s11 - s12 == n_inel, (s11, s12, n_inel)
assert "fsc-1.2-shadow" in src and "recalculated_cells" in src
print(f"PASS fsc-1.2-shadow: ineligible 修复候选 -> 继续观察 ({n_inel} committed rows), forward from 2026-12-18 kept apart")
