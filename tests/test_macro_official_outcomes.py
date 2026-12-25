"""P0-A (#133 6148675138): CPI official outcome — time order, fail-closed states, same-measure surprise only,
cross-check conflict withholds the outcome, append-only checkpoint records with exact as_of. No network."""
import copy, json, sys
from datetime import datetime, timezone
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import macro_official_outcomes as mo  # noqa: E402
import brightline_tranche_shadow as bl  # noqa: E402

CAL = json.loads((ROOT / "research/macro_events/event_facts_2026q4.json").read_text(encoding="utf-8"))
COMMITTED = CAL["events"]["cpi_2026_09"]
# the committed calendar fills after the 10/14 release; state-machine tests use the pre-release shape of the same event
EV = {k: v for k, v in COMMITTED.items() if k not in ("official_outcome", "surprise", "summary", "official_outcome_candidate",
                                                      "outcome_status_detail", "outcome_last_attempt_at")}
EV.update(outcome_status="pending", official_outcome_recorded_at=None)
EXP = json.loads((ROOT / "research/macro_events/expectations/cpi_2026_09.json").read_text(encoding="utf-8"))
T = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))


def series(sid, pts):
    return {"seriesID": sid, "data": [{"year": k[:4], "period": "M" + k[5:], "value": str(v)} for k, v in pts.items()]}


# synthetic indices (not real data): Sep/Aug = +0.3 % SA headline, +0.2 % core; y/y 3.0 % headline, 2.5 % core
SA_H = {"2026-08": 330.000, "2026-09": 331.000}
SA_C = {"2026-08": 335.000, "2026-09": 335.670}
NSA_H = {"2025-09": 320.000, "2026-08": 329.000, "2026-09": 329.600}
NSA_C = {"2025-09": 326.000, "2026-08": 333.500, "2026-09": 334.150}
GOOD = {"status": "REQUEST_SUCCEEDED", "Results": {"series": [series("CUSR0000SA0", SA_H), series("CUSR0000SA0L1E", SA_C),
                                                              series("CUUR0000SA0", NSA_H), series("CUUR0000SA0L1E", NSA_C)]}}
OLD = copy.deepcopy(GOOD)
for s in OLD["Results"]["series"]:
    s["data"] = [d for d in s["data"] if d["period"] != "M09"]
TEXT = ("<h2>CONSUMER PRICE INDEX – SEPTEMBER 2026</h2><p>The Consumer Price Index for All Urban Consumers (CPI-U) rose 0.3 percent "
        "on a seasonally adjusted basis in September ... Over the last 12 months, the all items index rose 3.0 percent before seasonal "
        "adjustment. ... The index for all items less food and energy rose 0.2 percent in September.</p>")

calls = []
def api(body, status=200):
    def f(url, payload, timeout=30):
        calls.append(url)
        return status, json.dumps(body).encode()
    return f
def text(body, status=200):
    return lambda url, timeout=30: (status, body.encode())
def boom(*a, **k):
    raise AssertionError("network must not be called before release")

# 1) before release: pending, no network call, outcome never filled by the date
ev, log = mo.step("cpi_2026_09", EV, T("2026-10-14T12:29:59Z"), fetch_api=boom, fetch_text=boom, expectations=EXP)
assert ev["outcome_status"] == "pending" and ev["official_outcome_recorded_at"] is None and log is None

# 2) released but API still on August → official_result_unavailable; after 24 h → stale; outcome stays null
ev, log = mo.step("cpi_2026_09", EV, T("2026-10-14T12:36:00Z"), fetch_api=api(OLD), fetch_text=boom, expectations=EXP)
assert ev["outcome_status"] == "official_result_unavailable" and ev["official_outcome_recorded_at"] is None and log["result"] == ev["outcome_status"]
assert log["latest_period_per_series"]["headline_sa"] == "2026-08"
ev, _ = mo.step("cpi_2026_09", EV, T("2026-10-15T13:00:00Z"), fetch_api=api({}, 403), fetch_text=boom, expectations=EXP)
assert ev["outcome_status"] == "stale" and ev["official_outcome_recorded_at"] is None

# 3) success + matching release text → recorded with exact one-decimal values, hash, published/captured times
ev, log = mo.step("cpi_2026_09", EV, T("2026-10-14T12:36:00Z"), fetch_api=api(GOOD), fetch_text=text(TEXT), expectations=EXP)
v = ev["official_outcome"]["values"]
assert ev["outcome_status"] == "recorded" and ev["official_outcome_recorded_at"] == "2026-10-14T12:36:00Z"
assert (v["headline_mom_sa"], v["core_mom_sa"], v["headline_yoy_nsa"], v["core_yoy_nsa"]) == (0.3, 0.2, 3.0, 2.5), v
src = ev["official_outcome"]["official_source"]
assert src["published_at"] == "2026-10-14T12:30:00Z" and src["captured_at"] == "2026-10-14T12:36:00Z" and len(src["data_sha256"]) == 64
assert ev["official_outcome"]["cross_check"]["result"] == "match" and "parsed" in ev["official_outcome"]["cross_check"]
assert "release_text" not in json.dumps(log["cross_check"]).replace('"release_text"', "")  # no text in the log

# 4) no survey consensus → consensus_unavailable, surprise unknown; reference diffs are same-measure only
assert ev["surprise"] == "unknown" and ev["official_outcome"]["consensus_status"] == "consensus_unavailable"
assert "不判定偏软/偏热" in ev["summary"]
for d in ev["official_outcome"]["reference_expectation_diffs"]:
    assert d["official"] == v[d["measure"]] and "never used" in d["note"]
hy = [d for d in ev["official_outcome"]["reference_expectation_diffs"] if d["measure"] == "headline_yoy_nsa"][0]
assert hy["expected"] == 3.7 and hy["diff_pp"] == -0.7  # y/y compared with y/y, never with m/m
# … and the state machine keeps both CPI conditions unknown (never 'unmet' from a missing consensus)
inp = {"expected_session": "2026-10-14", "macro": {"y10": {"value": 4.95, "date": "2026-10-13", "change_20": -0.1}},
       "breadth": {"b200": 0.52, "as_of": "2026-10-14"}, "events": {"events": {"cpi_2026_09": ev}},
       "core": {"QQQM": {"drawdown": -0.02, "date": "2026-10-14", "tiers": {"t1": 0.12}}}}
st = bl.evaluate(inp)
cs = [c for c in st["tranches"]["1_policy_rate"]["early"] if c["name"] == "cpi_soft"][0]
rk = [c for c in st["risk_off"]["conditions"] if c["name"] == "cpi_well_above_expectations"][0]
assert cs["status"] == "unknown" and rk["status"] == "unknown" and "consensus_unavailable" in rk["note"]

# 5) a preregistered survey consensus of the same measure sets the label; m/m and y/y never mixed
exp2 = copy.deepcopy(EXP); exp2["survey_consensus"] = {"core_mom_sa": {"value": 0.3}}
ev2, _ = mo.step("cpi_2026_09", EV, T("2026-10-14T12:36:00Z"), fetch_api=api(GOOD), fetch_text=text(TEXT), expectations=exp2)
assert ev2["surprise"] == "soft" and ev2["official_outcome"]["surprise_measure"] == "core_mom_sa" and ev2["official_outcome"]["surprise_diff_pp"] == -0.1
exp3 = copy.deepcopy(EXP); exp3["survey_consensus"] = {"headline_yoy_nsa": {"value": 2.8}}
ev3, _ = mo.step("cpi_2026_09", EV, T("2026-10-14T12:36:00Z"), fetch_api=api(GOOD), fetch_text=text(TEXT), expectations=exp3)
assert ev3["surprise"] == "hot" and ev3["official_outcome"]["surprise_measure"] == "headline_yoy_nsa"
inp["events"]["events"]["cpi_2026_09"] = ev3
assert bl.evaluate(inp)["risk_off"]["active"] and bl.evaluate(inp)["overall"] == "risk_elevated"
inp["events"]["events"]["cpi_2026_09"] = ev2
assert bl.evaluate(inp)["tranches"]["1_policy_rate"]["state"] == "candidate"  # soft CPI AND real 10Y < 5 %

# 6) release text disagrees → conflict, outcome withheld, state machine stays unknown
ev4, log4 = mo.step("cpi_2026_09", EV, T("2026-10-14T12:36:00Z"), fetch_api=api(GOOD), fetch_text=text(TEXT.replace("rose 0.3", "rose 0.5")), expectations=EXP)
assert ev4["outcome_status"] == "conflict" and ev4["official_outcome_recorded_at"] is None and log4["result"] == "conflict"
assert bl.event_fact({"events": {"cpi_2026_09": ev4}}, "cpi_2026_09") is None
# release text still showing August, or unreachable → API record kept, cross-check marked (not a conflict)
ev5, _ = mo.step("cpi_2026_09", EV, T("2026-10-14T12:36:00Z"), fetch_api=api(GOOD), fetch_text=text(TEXT.replace("SEPTEMBER", "AUGUST")), expectations=EXP)
assert ev5["outcome_status"] == "recorded" and ev5["official_outcome"]["cross_check"]["result"] == "release_text_not_for_reference_month"
ev6, _ = mo.step("cpi_2026_09", EV, T("2026-10-14T12:36:00Z"), fetch_api=api(GOOD), fetch_text=text("", 403), expectations=EXP)
assert ev6["outcome_status"] == "recorded" and ev6["official_outcome"]["cross_check"]["result"] == "unavailable"
# once recorded, later runs do not refetch (official values are immutable)
n = len(calls)
ev7, log7 = mo.step("cpi_2026_09", ev, T("2026-10-15T21:40:00Z"), fetch_api=boom, fetch_text=boom, expectations=EXP)
assert ev7 == ev and log7 is None and len(calls) == n

# 7) checkpoint records: T-1 only before release and only from data whose as_of is T-1; T+n only after recorded
mk = lambda d, q: {"as_of": d, "closes": {"QQQ": q, "QQQM": q / 2.4, "VGT": None, "VOO": 700.0}, "drawdowns": {}}
r = mo.checkpoint_records("cpi_2026_09", EV, T("2026-10-13T21:45:00Z"), market=mk("2026-10-13", 740.0), existing=[])
assert [x["checkpoint"] for x in r] == ["T-1"] and r[0]["market_as_of"] == "2026-10-13"
assert mo.checkpoint_records("cpi_2026_09", EV, T("2026-10-14T13:00:00Z"), market=mk("2026-10-13", 740.0), existing=[]) == []  # baseline after release refused
assert mo.checkpoint_records("cpi_2026_09", EV, T("2026-10-14T21:45:00Z"), market=mk("2026-10-14", 750.0), existing=r) == []  # not recorded yet
r2 = mo.checkpoint_records("cpi_2026_09", ev, T("2026-10-14T21:45:00Z"), market=mk("2026-10-14", 750.0), existing=r)
assert [x["checkpoint"] for x in r2] == ["T"] and r2[0]["vs_baseline"]["QQQ"] == round(750 / 740 - 1, 4) and r2[0]["vs_baseline"]["VGT"] is None
assert r2[0]["author_forecast_check"]["status"] == "pending" and r2[0]["used_in_decision"] is False
assert mo.checkpoint_records("cpi_2026_09", ev, T("2026-10-14T22:45:00Z"), market=mk("2026-10-14", 751.0), existing=r + r2) == []  # idempotent
r3 = mo.checkpoint_records("cpi_2026_09", ev, T("2026-10-15T21:45:00Z"), market=mk("2026-10-15", 745.0), existing=[])
assert r3[0]["checkpoint"] == "T+1" and r3[0]["vs_baseline"] is None and "baseline_unavailable" in r3[0]["baseline_status"]
# a checkpoint whose session is not exactly the market as_of is never backfilled
assert mo.checkpoint_records("cpi_2026_09", ev, T("2026-10-20T21:45:00Z"), market=mk("2026-10-20", 745.0), existing=r + r2) == []

# 8) release-text parser: signs and 'unchanged'
p = mo.parse_release_text("CONSUMER PRICE INDEX - OCTOBER 2026 (CPI-U) was unchanged on a seasonally adjusted basis ... all items index rose 2.9 percent "
                          "... index for all items less food and energy fell 0.1 percent in October")
assert p == {"reference_month": "2026-10", "headline_mom_sa": 0.0, "headline_yoy_nsa": 2.9, "core_mom_sa": -0.1}, p

# 9) committed calendar: CPI not recorded before the release; preregistration precedes it
assert COMMITTED.get("official_outcome_recorded_at") is None or (COMMITTED["outcome_status"] == "recorded" and COMMITTED["official_outcome_recorded_at"] >= COMMITTED["release"]["utc"])
assert T(EXP["preregistered_at"]) < T(EV["release"]["utc"]) and EXP["consensus_status"] == "consensus_unavailable"

# 10) BLS API blocked (GitHub runners get 403 from bls.gov) → FRED mirror of the same BLS series; provenance kept
def pts_of(body):
    return mo.series_points(body)
mirror = lambda ref: (pts_of(GOOD), {"status": "ok"})
nomirror = lambda ref: (None, {"status": "fred_error: no key"})
evm, logm = mo.step("cpi_2026_09", EV, T("2026-10-14T12:40:00Z"), fetch_api=api({}, 403), fetch_text=text("", 403), expectations=EXP, fetch_mirror=mirror)
assert evm["outcome_status"] == "recorded" and evm["official_outcome"]["official_source"]["source_used"] == "fred_mirror"
assert evm["official_outcome"]["values"] == v and logm["http_status"] == 403 and logm["mirror"]["status"] == "ok"
assert evm["official_outcome"]["official_source"]["mirror"]["headline_sa"] == "CPIAUCSL"
evb, _ = mo.step("cpi_2026_09", EV, T("2026-10-14T12:36:00Z"), fetch_api=api(GOOD), fetch_text=text(TEXT), expectations=EXP, fetch_mirror=boom)
assert evb["official_outcome"]["official_source"]["source_used"] == "bls_api"          # mirror never called when BLS works
evn, logn = mo.step("cpi_2026_09", EV, T("2026-10-14T12:40:00Z"), fetch_api=api({}, 403), fetch_text=boom, expectations=EXP, fetch_mirror=nomirror)
assert evn["outcome_status"] == "official_result_unavailable" and "FRED mirror fred_error" in evn["outcome_status_detail"]
oldm = lambda ref: (pts_of(OLD), {"status": "ok"})                                     # mirror not yet updated → still unavailable
assert mo.step("cpi_2026_09", EV, T("2026-10-14T12:40:00Z"), fetch_api=api({}, 403), fetch_text=boom, expectations=EXP, fetch_mirror=oldm)[0]["outcome_status"] == "official_result_unavailable"
evc, _ = mo.step("cpi_2026_09", EV, T("2026-10-14T12:40:00Z"), fetch_api=api({}, 403), fetch_text=text(TEXT.replace("rose 0.3", "rose 0.6")), expectations=EXP, fetch_mirror=mirror)
assert evc["outcome_status"] == "conflict" and "fred_mirror" in evc["outcome_status_detail"]
print("PASS macro official outcomes (CPI)")

# 11) November CPI (2026-12-10 13:30Z), enabled in the W49 review: same fail-closed path, its own reference month,
# T-1 baseline from the 12/9 session only, nothing fetched before the release
NOV = {k: v for k, v in CAL["events"]["cpi_2026_11"].items() if k not in ("official_outcome", "surprise", "summary",
                                                                           "outcome_status_detail", "outcome_last_attempt_at")}
NOV.update(outcome_status="pending", official_outcome_recorded_at=None)
assert mo.CPI_EVENTS["cpi_2026_11"]["reference"] == "2026-11" and NOV["checkpoints"]["T-1"] == "2026-12-09"
ev, log = mo.step("cpi_2026_11", NOV, T("2026-12-10T13:29:59Z"), fetch_api=boom, fetch_text=boom, expectations={})
assert ev["outcome_status"] == "pending" and log is None
ev, log = mo.step("cpi_2026_11", NOV, T("2026-12-10T13:36:00Z"), fetch_api=api(GOOD), fetch_text=boom, expectations={},
                  fetch_mirror=lambda ref: (None, {"status": "test"}))
assert ev["outcome_status"] == "official_result_unavailable" and "reference 2026-11 not available" in ev["outcome_status_detail"]
shift = lambda pts: {("2026-11" if k == "2026-09" else "2026-10" if k == "2026-08" else "2025-11" if k == "2025-09" else k): v
                     for k, v in pts.items()}
NOVAPI = {"status": "REQUEST_SUCCEEDED", "Results": {"series": [series("CUSR0000SA0", shift(SA_H)), series("CUSR0000SA0L1E", shift(SA_C)),
                                                                series("CUUR0000SA0", shift(NSA_H)), series("CUUR0000SA0L1E", shift(NSA_C))]}}
ev, log = mo.step("cpi_2026_11", NOV, T("2026-12-10T13:36:00Z"), fetch_api=api(NOVAPI), fetch_text=text(TEXT.replace("SEPTEMBER", "NOVEMBER").replace("September", "November")),
                  expectations={})
assert ev["outcome_status"] == "recorded" and ev["official_outcome"]["values"]["reference_month"] == "2026-11"
assert ev["official_outcome"]["values"]["headline_mom_sa"] == 0.3 and ev["official_outcome"]["cross_check"]["result"] == "match"
assert ev["surprise"] == "unknown"
r = mo.checkpoint_records("cpi_2026_11", NOV, T("2026-12-09T21:45:00Z"), market=mk("2026-12-09", 660.0), existing=[])
assert [x["checkpoint"] for x in r] == ["T-1"]
assert mo.checkpoint_records("cpi_2026_11", NOV, T("2026-12-10T13:31:00Z"), market=mk("2026-12-09", 660.0), existing=[]) == []
print("PASS November CPI: pending before 12/10 13:30Z, own reference month, T-1 from the 12/9 session only")

# 12) November PPI (2026-12-15 13:30Z), added 2026-12-07 (W49 gap 3): BLS final-demand series, own release text and
# parser, FRED mirror of the same ids, fail-closed on conflict, T-1 from the 12/14 session only, no CPI-only fields
PPI = {k: v for k, v in CAL["events"]["ppi_2026_11"].items() if k not in ("official_outcome", "surprise", "summary",
                                                                          "outcome_status_detail", "outcome_last_attempt_at")}
PPI.update(outcome_status="pending", official_outcome_recorded_at=None)
assert mo.OUTCOME_EVENTS["ppi_2026_11"] == {"reference": "2026-11", "kind": "ppi"} and PPI["checkpoints"]["T-1"] == "2026-12-14"
assert set(mo.OUTCOME_EVENTS) >= set(mo.CPI_EVENTS) and mo.OUTCOME_EVENTS["cpi_2026_09"]["kind"] == "cpi"
assert mo.PPI_SERIES == {"headline_sa": "WPSFD4", "core_sa": "WPSFD49116", "headline_nsa": "WPUFD4", "core_nsa": "WPUFD49116"}
# synthetic indices: final demand +0.4 % m/m SA, 3.0 % y/y NSA; core +0.2 % m/m, 2.5 % y/y
P_SA_H = {"2026-10": 150.000, "2026-11": 150.600}
P_SA_C = {"2026-10": 140.000, "2026-11": 140.280}
P_NSA_H = {"2025-11": 146.000, "2026-10": 150.000, "2026-11": 150.380}
P_NSA_C = {"2025-11": 136.000, "2026-10": 139.000, "2026-11": 139.400}
PAPI = {"status": "REQUEST_SUCCEEDED", "Results": {"series": [series("WPSFD4", P_SA_H), series("WPSFD49116", P_SA_C),
                                                              series("WPUFD4", P_NSA_H), series("WPUFD49116", P_NSA_C)]}}
PTEXT = ("<h2>PRODUCER PRICE INDEXES – NOVEMBER 2026</h2><p>The Producer Price Index for final demand rose 0.4 percent in November, "
         "seasonally adjusted ... Final demand prices edged down 0.1 percent in October ... On an unadjusted basis, the index for final "
         "demand increased 3.0 percent for the 12 months ended in November.</p><p>The index for final demand less foods, energy, and trade "
         "services moved up 0.2 percent in November after edging down 0.1 percent in October. For the 12 months ended in November, prices "
         "for final demand less foods, energy, and trade services advanced 2.5 percent.</p>")
assert mo.parse_ppi_release_text(PTEXT) == {"reference_month": "2026-11", "headline_mom_sa": 0.4, "headline_yoy_nsa": 3.0,
                                            "core_mom_sa": 0.2, "core_yoy_nsa": 2.5}, mo.parse_ppi_release_text(PTEXT)
pu = mo.parse_ppi_release_text("PRODUCER PRICE INDEXES - JULY 2026 The Producer Price Index for final demand was unchanged in July ... "
                               "the index for final demand fell 1.2 percent for the 12 months ended in July. Prices for final demand less "
                               "foods, energy, and trade services declined 0.3 percent in July")
assert pu == {"reference_month": "2026-07", "headline_mom_sa": 0.0, "headline_yoy_nsa": -1.2, "core_mom_sa": -0.3}, pu
assert mo.parse_release_text(PTEXT) == {} or "reference_month" not in mo.parse_release_text(PTEXT)  # CPI parser ignores PPI text
ppi_calls = []
def papi(body, status=200):
    def f(url, payload, timeout=30):
        ppi_calls.append(payload["seriesid"])
        return status, json.dumps(body).encode()
    return f
ev, log = mo.step("ppi_2026_11", PPI, T("2026-12-15T13:29:59Z"), fetch_api=boom, fetch_text=boom, expectations={}, fetch_mirror=boom)
assert ev["outcome_status"] == "pending" and log is None
ev, log = mo.step("ppi_2026_11", PPI, T("2026-12-15T13:36:00Z"), fetch_api=papi(PAPI), fetch_text=text(PTEXT), expectations={}, fetch_mirror=boom)
assert ppi_calls[-1] == ["WPSFD4", "WPSFD49116", "WPUFD4", "WPUFD49116"]
assert ev["outcome_status"] == "recorded", ev.get("outcome_status_detail")
pv = ev["official_outcome"]["values"]
assert (pv["headline_mom_sa"], pv["headline_yoy_nsa"], pv["core_mom_sa"], pv["core_yoy_nsa"]) == (0.4, 3.0, 0.2, 2.5), pv
src = ev["official_outcome"]["official_source"]
assert src["release_text"].endswith("ppi.nr0.htm") and src["series"]["core_sa"] == "WPSFD49116" and src["source_used"] == "bls_api"
assert ev["official_outcome"]["cross_check"]["result"] == "match" and ev["surprise"] == "unknown"
assert ev["summary"].startswith("2026年11月 PPI：最终需求环比 +0.4%") and "CPI" not in ev["summary"]
# core 12-month disagreement in the release text → conflict, outcome withheld
evx, _ = mo.step("ppi_2026_11", PPI, T("2026-12-15T13:36:00Z"), fetch_api=papi(PAPI), fetch_text=text(PTEXT.replace("advanced 2.5", "advanced 2.7")),
                 expectations={}, fetch_mirror=boom)
assert evx["outcome_status"] == "conflict" and evx["official_outcome_recorded_at"] is None and "official_outcome" not in evx
# BLS blocked → FRED mirror asked for the PPI ids (never the CPI ids); old data → still unavailable
asked = []
def pmirror(ref, fred_series=None):
    asked.append(fred_series)
    return mo.series_points(PAPI, mo.PPI_SERIES), {"status": "ok"}
evm, logm = mo.step("ppi_2026_11", PPI, T("2026-12-15T13:40:00Z"), fetch_api=papi({}, 403), fetch_text=text("", 403), expectations={}, fetch_mirror=pmirror)
assert asked[-1] == mo.PPI_FRED_SERIES and evm["outcome_status"] == "recorded" and evm["official_outcome"]["official_source"]["source_used"] == "fred_mirror"
assert "PPI" in logm["mirror"]["source"] and evm["official_outcome"]["cross_check"]["result"] == "unavailable"
OLDP = copy.deepcopy(PAPI)
for s in OLDP["Results"]["series"]:
    s["data"] = [d for d in s["data"] if d["period"] != "M11"]
evo, _ = mo.step("ppi_2026_11", PPI, T("2026-12-15T13:40:00Z"), fetch_api=papi(OLDP), fetch_text=boom, expectations={},
                 fetch_mirror=lambda ref, fred_series=None: (None, {"status": "test"}))
assert evo["outcome_status"] == "official_result_unavailable" and "reference 2026-11 not available" in evo["outcome_status_detail"]
evs, _ = mo.step("ppi_2026_11", PPI, T("2026-12-16T14:00:00Z"), fetch_api=papi(OLDP), fetch_text=boom, expectations={},
                 fetch_mirror=lambda ref, fred_series=None: (None, {"status": "test"}))
assert evs["outcome_status"] == "stale"
# checkpoints: T-1 from the 12/14 session before release only; no CPI author-forecast field on PPI records
r = mo.checkpoint_records("ppi_2026_11", PPI, T("2026-12-14T21:45:00Z"), market=mk("2026-12-14", 660.0), existing=[])
assert [x["checkpoint"] for x in r] == ["T-1"]
assert mo.checkpoint_records("ppi_2026_11", PPI, T("2026-12-15T13:31:00Z"), market=mk("2026-12-14", 660.0), existing=[]) == []
rt = mo.checkpoint_records("ppi_2026_11", ev, T("2026-12-15T21:45:00Z"), market=mk("2026-12-15", 663.3), existing=r)
assert [x["checkpoint"] for x in rt] == ["T"] and "author_forecast_check" not in rt[0] and "PPI" in rt[0]["risk_note_zh"]
assert rt[0]["production_use"] is False and rt[0]["used_in_decision"] is False
# committed calendar: no PPI outcome before the release. Before 12/15 13:30Z it is pending; once the Daily records it
# (12/15 19:46Z) the recorded time must be after the release. (Was "always pending", which broke CI on 12/16.)
_ppi = CAL["events"]["ppi_2026_11"]
_rec = _ppi.get("official_outcome_recorded_at")
if _rec is None:
    assert _ppi["outcome_status"] == "pending", _ppi.get("outcome_status")
else:
    assert _rec >= "2026-12-15T13:30:00Z" and _ppi["outcome_status"] != "pending", (_rec, _ppi.get("outcome_status"))
print("PASS November PPI: BLS final-demand series, own parser and mirror, fail-closed, T-1 from the 12/14 session only")

# January 2027 calendar (W51 review): official dates from the BLS January 2027 schedule and the Fed's revised 2027
# FOMC schedule; checkpoints follow the NYSE calendar (1/18 MLK closed). December CPI/PPI are fetched automatically;
# FOMC stays date-only; December payrolls are fetched automatically since 2026-12-25 (section 14). Fixed times only, so the test holds before and after the Daily records them (E-25).
import trading_calendar as _tc
from datetime import date as _d
_jan = {"empsit_2026_12": "2027-01-08T13:30:00Z", "cpi_2026_12": "2027-01-13T13:30:00Z",
        "ppi_2026_12": "2027-01-14T13:30:00Z", "fomc_2027_01": "2027-01-27T19:00:00Z"}
for _k, _utc in _jan.items():
    _e = CAL["events"][_k]
    assert _e["release"]["utc"] == _utc and _e["official_source"].startswith(("https://www.bls.gov/", "https://www.federalreserve.gov/"))
    _t = _d.fromisoformat(_utc[:10])
    assert _e["checkpoints"]["T"] == str(_t) and _e["checkpoints"]["T-1"] == str(_tc.previous_session(_t))
    assert _e["checkpoints"]["T+10"] == str(_tc.add_sessions(_t, 10))
assert CAL["events"]["cpi_2026_12"]["checkpoints"]["T+3"] == "2027-01-19", "MLK day 1/18 is skipped"
assert mo.OUTCOME_EVENTS["cpi_2026_12"] == {"reference": "2026-12", "kind": "cpi"}
assert mo.OUTCOME_EVENTS["ppi_2026_12"] == {"reference": "2026-12", "kind": "ppi"}
assert mo.OUTCOME_EVENTS["empsit_2026_12"] == {"reference": "2026-12", "kind": "empsit"}  # handler added 2026-12-25
assert "empsit_2026_11" not in mo.OUTCOME_EVENTS and "fomc_2027_01" not in mo.OUTCOME_EVENTS
_fresh = {k: v for k, v in CAL["events"]["cpi_2026_12"].items() if not k.startswith("official_outcome") and k != "outcome_status"}
_pend, _log = mo.step("cpi_2026_12", _fresh, T("2027-01-13T13:00:00Z"), fetch_api=boom, fetch_text=boom, expectations={})
assert _pend["outcome_status"] == "pending" and _log is None, "no fetch before the release"
print("PASS January 2027 calendar: payrolls 1/8, CPI 1/13, PPI 1/14 (auto-recorded), FOMC 1/27; NYSE checkpoints")

# 14) December payrolls (2027-01-08 13:30Z), handler added 2026-12-25 (promised in W51 before the release): BLS
# Employment Situation series, own release-text parser on real 2026 wordings, FRED mirror of the same data,
# fail-closed on payroll / unemployment disagreement, AHE differences only noted, T-1 from the 1/7 session only.
EMP = {k: v for k, v in CAL["events"]["empsit_2026_12"].items() if not k.startswith("official_outcome")
       and k not in ("outcome_status", "surprise", "summary", "outcome_status_detail", "outcome_last_attempt_at")}
EMP.update(outcome_status="pending", official_outcome_recorded_at=None)
assert EMP["checkpoints"]["T-1"] == "2027-01-07" and EMP["release"]["utc"] == "2027-01-08T13:30:00Z"
assert mo.EMPSIT_SERIES == {"payrolls_sa": "CES0000000001", "unemployment_sa": "LNS14000000", "ahe_sa": "CES0500000003"}
# real wordings of the BLS release text (January and November 2026 releases); the numbers below are synthetic
r1 = mo.parse_empsit_release_text("<h2>THE EMPLOYMENT SITUATION -- JANUARY 2026</h2><p>Total nonfarm payroll employment rose by "
                                  "130,000 in January, and the unemployment rate changed little at 4.3 percent, the U.S. Bureau of Labor "
                                  "Statistics reported today.</p><p>In January, average hourly earnings for all employees on private nonfarm "
                                  "payrolls rose by 15 cents, or 0.4 percent, to $37.17. Over the past 12 months, average hourly earnings have "
                                  "increased by 3.7 percent.</p>")
assert r1 == {"reference_month": "2026-01", "payrolls_change_k": 130, "unemployment_rate": 4.3, "ahe_mom_sa": 0.4, "ahe_yoy_sa": 3.7}, r1
r2 = mo.parse_empsit_release_text("THE EMPLOYMENT SITUATION - NOVEMBER 2026 Total nonfarm payroll employment was essentially unchanged "
                                  "in November (-6,000), and the unemployment rate changed little at 4.0 percent")
assert r2 == {"reference_month": "2026-11", "payrolls_change_k": -6, "unemployment_rate": 4.0}, r2
r3 = mo.parse_empsit_release_text("THE EMPLOYMENT SITUATION -- JULY 2026 Total nonfarm payroll employment declined by 33,000 in July, "
                                  "and the unemployment rate, at 4.5 percent, was little changed")
assert r3 == {"reference_month": "2026-07", "payrolls_change_k": -33, "unemployment_rate": 4.5}, r3
r4 = mo.parse_empsit_release_text("THE EMPLOYMENT SITUATION -- MAY 2026 Total nonfarm payroll employment changed little in May, and "
                                  "the unemployment rate edged up to 4.4 percent")
assert "payrolls_change_k" not in r4 and r4["unemployment_rate"] == 4.4, r4  # no number in the text -> not guessed as 0
assert mo.parse_release_text("THE EMPLOYMENT SITUATION -- MAY 2026") == {} and "reference_month" not in mo.parse_ppi_release_text(
    "THE EMPLOYMENT SITUATION -- MAY 2026")
# synthetic levels: +64k payrolls, unemployment 4.1 %, AHE +0.3 % m/m, 3.5 % y/y
E_PAY = {"2026-11": 159462.0, "2026-12": 159526.0}
E_UR = {"2026-11": 4.0, "2026-12": 4.1}
E_AHE = {"2025-12": 36.85, "2026-11": 38.03, "2026-12": 38.14}
EAPI = {"status": "REQUEST_SUCCEEDED", "Results": {"series": [series("CES0000000001", E_PAY), series("LNS14000000", E_UR),
                                                              series("CES0500000003", E_AHE)]}}
ETEXT = ("<h2>THE EMPLOYMENT SITUATION -- DECEMBER 2026</h2><p>Total nonfarm payroll employment rose by 64,000 in December, and the "
         "unemployment rate changed little at 4.1 percent.</p><p>In December, average hourly earnings for all employees on private "
         "nonfarm payrolls rose by 11 cents, or 0.3 percent, to $38.14. Over the past 12 months, average hourly earnings have increased "
         "by 3.5 percent.</p>")
emp_calls = []
def eapi(body, status=200):
    def f(url, payload, timeout=30):
        emp_calls.append(payload["seriesid"])
        return status, json.dumps(body).encode()
    return f
ev, log = mo.step("empsit_2026_12", EMP, T("2027-01-08T13:29:59Z"), fetch_api=boom, fetch_text=boom, expectations={}, fetch_mirror=boom)
assert ev["outcome_status"] == "pending" and log is None
ev, log = mo.step("empsit_2026_12", EMP, T("2027-01-08T13:36:00Z"), fetch_api=eapi(EAPI), fetch_text=text(ETEXT), expectations={}, fetch_mirror=boom)
assert emp_calls[-1] == ["CES0000000001", "LNS14000000", "CES0500000003"]
assert ev["outcome_status"] == "recorded", ev.get("outcome_status_detail")
ev_v = ev["official_outcome"]["values"]
assert (ev_v["payrolls_change_k"], ev_v["unemployment_rate"], ev_v["ahe_mom_sa"], ev_v["ahe_yoy_sa"]) == (64, 4.1, 0.3, 3.5), ev_v
assert ev["official_outcome"]["cross_check"]["result"] == "match" and "soft_diffs" not in ev["official_outcome"]["cross_check"]
assert ev["official_outcome"]["official_source"]["release_text"].endswith("empsit.nr0.htm") and ev["surprise"] == "unknown"
assert ev["summary"].startswith("2026年12月 非农：新增就业 +6.4 万人（季调）、失业率 4.1%") and "CPI" not in ev["summary"], ev["summary"]
# payroll or unemployment disagreement -> conflict, outcome withheld; an AHE rounding difference is only noted
for bad in (ETEXT.replace("rose by 64,000", "rose by 74,000"), ETEXT.replace("at 4.1 percent", "at 4.2 percent")):
    evx, _ = mo.step("empsit_2026_12", EMP, T("2027-01-08T13:36:00Z"), fetch_api=eapi(EAPI), fetch_text=text(bad), expectations={}, fetch_mirror=boom)
    assert evx["outcome_status"] == "conflict" and evx["official_outcome_recorded_at"] is None and "official_outcome" not in evx
evs_, _ = mo.step("empsit_2026_12", EMP, T("2027-01-08T13:36:00Z"), fetch_api=eapi(EAPI), fetch_text=text(ETEXT.replace("by 3.5 percent", "by 3.6 percent")),
                  expectations={}, fetch_mirror=boom)
assert evs_["outcome_status"] == "recorded" and evs_["official_outcome"]["cross_check"]["soft_diffs"] == {
    "ahe_yoy_sa": {"release_text": 3.6, "api_computed": 3.5}}
# BLS blocked -> FRED mirror asked for the payroll ids; prior month only -> unavailable, then stale after 24 h
easked = []
def emirror(ref, fred_series=None):
    easked.append(fred_series)
    return mo.series_points(EAPI, mo.EMPSIT_SERIES), {"status": "ok"}
evm, logm = mo.step("empsit_2026_12", EMP, T("2027-01-08T13:40:00Z"), fetch_api=eapi({}, 403), fetch_text=text("", 403), expectations={}, fetch_mirror=emirror)
assert easked[-1] == mo.EMPSIT_FRED_SERIES and evm["outcome_status"] == "recorded" and evm["official_outcome"]["official_source"]["source_used"] == "fred_mirror"
OLDE = copy.deepcopy(EAPI)
for s in OLDE["Results"]["series"]:
    s["data"] = [d for d in s["data"] if d["period"] != "M12"]
evo, _ = mo.step("empsit_2026_12", EMP, T("2027-01-08T13:40:00Z"), fetch_api=eapi(OLDE), fetch_text=boom, expectations={},
                 fetch_mirror=lambda ref, fred_series=None: (None, {"status": "test"}))
assert evo["outcome_status"] == "official_result_unavailable" and "reference 2026-12 not available" in evo["outcome_status_detail"]
evs, _ = mo.step("empsit_2026_12", EMP, T("2027-01-09T14:00:00Z"), fetch_api=eapi(OLDE), fetch_text=boom, expectations={},
                 fetch_mirror=lambda ref, fred_series=None: (None, {"status": "test"}))
assert evs["outcome_status"] == "stale"
# checkpoints: T-1 from the 1/7 session before the release only; payroll records carry no CPI author-forecast field
r = mo.checkpoint_records("empsit_2026_12", EMP, T("2027-01-07T21:45:00Z"), market=mk("2027-01-07", 680.0), existing=[])
assert [x["checkpoint"] for x in r] == ["T-1"]
assert mo.checkpoint_records("empsit_2026_12", EMP, T("2027-01-08T13:31:00Z"), market=mk("2027-01-07", 680.0), existing=[]) == []
rt = mo.checkpoint_records("empsit_2026_12", ev, T("2027-01-08T21:45:00Z"), market=mk("2027-01-08", 683.4), existing=r)
assert [x["checkpoint"] for x in rt] == ["T"] and "author_forecast_check" not in rt[0] and "非农" in rt[0]["risk_note_zh"]
assert rt[0]["production_use"] is False and rt[0]["used_in_decision"] is False
print("PASS December payrolls: BLS Employment Situation series, real-wording parser, FRED mirror, fail-closed, T-1 from 1/7 only")
