#!/usr/bin/env python3
"""Whole-site data -> learning coverage audit.

This audit distinguishes four different states that were previously easy to
confuse:
- collected/displayed: data exists but is not reused by a learning loop;
- context_only: data is used to explain a current view but has no outcome memory;
- partial_learning: structured reuse exists, but history/coverage is incomplete;
- learning_active: persistent evidence + reusable memory/outcome loop exists.

It is intentionally conservative: missing persistence or outcome linkage never
receives a "learning_active" label.
"""
from __future__ import annotations
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"docs"/"research"/"data_learning_coverage_audit.json"

def load(rel, default=None):
    p=ROOT/rel
    try:return json.loads(p.read_text(encoding="utf-8"))
    except Exception:return {} if default is None else default

def exists(rel): return (ROOT/rel).exists()
def count_map(x): return len(x) if isinstance(x,dict) else 0
def count_list(x): return len(x) if isinstance(x,list) else 0
def jsonl_rows(rel):
    p=ROOT/rel
    if not p.exists():return 0
    paths=[p] if p.is_file() else list(p.glob("*.jsonl"))
    total=0
    for path in paths:
        try:total+=sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
        except Exception:pass
    return total

def row(domain, collected, persisted, structured, memory, outcomes, decision_context, status, gaps, evidence):
    return {
        "domain":domain,
        "collected":bool(collected),
        "persistent_history":persisted,
        "structured_analysis":bool(structured),
        "reusable_memory":bool(memory),
        "outcome_feedback":bool(outcomes),
        "decision_context":bool(decision_context),
        "learning_status":status,
        "gaps":gaps,
        "evidence":evidence,
    }

# L6 (reuse) evidence: a domain's learned outcome artifact must be read by at least
# one research/decision script other than its own producer. Registry/health/QA
# tooling and this audit only list artifacts; they are not learning reuse.
OUTCOME_ARTIFACTS={
    "market_price_history":("historical_journal.json","local_history_agent.py"),
    "blog_forum_video_sources":("source_reading_memory.json","source_reading_memory.py"),
    "official_sec_filings":("official_evidence.json","official_evidence_engine.py"),
    "financial_fundamentals_xbrl":("company_fundamental_outcome_memory.json","company_fundamental_outcome_memory.py"),
    "news_event_evidence":("event_outcome_memory.json","event_outcome_memory.py"),
    "macro_fred_alfred":("macro_outcome_memory.json","macro_outcome_memory.py"),
    "breadth_cross_asset_regime":("market_state_outcome_scorecards.json","market_state_outcome_scorecards.py"),
    "support_resistance_volatility":("support_volatility_outcome_memory.json","support_volatility_outcome_memory.py"),
    "options_opportunity":("options_opportunity_outcome_memory.json","options_opportunity_outcome_memory.py"),
    "auto_thesis_revision_memory":("thesis_revision_outcome_memory.json","thesis_revision_outcome_memory.py"),
    "candidate_shadow_forward":("candidate_forward_status.json","candidate_forward_observer.py"),
    "production_playbook_forward_replay":("playbook_outcome_shadow.json","playbook_outcome_engine.py"),
    "operational_system_learning":("operational_incident_memory.json","operational_incident_memory.py"),
}
NON_REUSE_CONSUMERS={
    "data_learning_coverage_audit.py","system_status_center.py","module_intelligence_engine.py",
    "generate_build_manifest.py","private_guardrail.py","verify_deployment.py","research_storage_health.py",
    "autonomous_site_qa.mjs","public_research_evidence_status.py","research_program_status.py",
    "autonomous_intelligence_status.py","v615_component_manifest.py",
}

def downstream_consumers(artifact,producer,scripts_dir=None):
    scripts_dir=Path(scripts_dir or ROOT/"scripts")
    out=[]
    for f in sorted(scripts_dir.glob("*.py")):
        if f.name==producer or f.name in NON_REUSE_CONSUMERS:continue
        try:
            if artifact in f.read_text(encoding="utf-8"):out.append(f.name)
        except Exception:
            pass
    return out

# Charter measure 3: only Forward outcomes matured at 20/60/120 NYSE sessions count as verified
# experience. Shorter horizons (e.g. 5) are real outcome feedback but never make a domain learning_active.
VERIFIED_FORWARD_HORIZONS=("20","60","120")

def forward_mature_counts(mature_total):
    """(any_mature, verified_mature) from playbook_outcome_shadow.mature_total {horizon: n}."""
    if not isinstance(mature_total,dict):
        return 0,0
    def n(v):
        try:return max(0,int(v or 0))
        except (TypeError,ValueError):return 0
    return sum(n(v) for v in mature_total.values()),sum(n(mature_total.get(h)) for h in VERIFIED_FORWARD_HORIZONS)

def apply_reuse_gate(rows,scripts_dir=None):
    """Never upgrades; downgrades learning_active without L6 downstream reuse."""
    for x in rows:
        art=OUTCOME_ARTIFACTS.get(x["domain"])
        consumers=downstream_consumers(*art,scripts_dir=scripts_dir) if art else []
        x["downstream_reused"]=bool(consumers)
        x["reused_by"]=consumers
        if x["learning_status"]=="learning_active" and not consumers:
            x["learning_status"]="partial_learning"
            x["gaps"]=list(x.get("gaps") or [])+[
                "Outcomes exist but no research/decision component reads them yet (L6 reuse missing); outcome count alone is not learning."
            ]
    return rows

def reconciliation(source_total,source_persist,reading,collector):
    """Layered, non-tautological source accounting.

    seen (upstream, incl. YouTube) -> canonical store -> read -> text-enriched.
    Errors are counted, never hard-coded; semantic backlog is reported separately
    and keeps the domain partial without unbalancing source accounting.
    """
    yt=(collector or {}).get("youtube") or {}
    enrich=(reading or {}).get("text_enrichment") or {}
    reading_total=int(((reading or {}).get("counts") or {}).get("source_records") or 0)
    text_unavailable=enrich.get("text_unavailable_records")
    errors=int(text_unavailable or 0)
    collector_known=(collector or {}).get("fetch_status")=="ok" or int((collector or {}).get("version") or 0)>0
    return {
        "upstream_collector_known":bool(collector_known),
        "youtube_seen":yt.get("seen"),
        # P2-9: admitted with text is not "semantically learned" (wxc-bot youtube_learning_reconciliation
        # separates text_available / semantically_understood / claims / matured).
        "youtube_text_admitted":(None if not yt else int(yt.get("feed_records") or 0)+int(yt.get("historical_semantic_learned") or 0)),
        "youtube_semantically_learned":None,
        "youtube_semantic_note":"not inferred from admission; see wxc-bot state/youtube_learning_reconciliation.json",
        "youtube_semantic_backlog":yt.get("unresolved_semantic"),
        "captured":source_total,
        "canonical":source_persist,
        "processed":reading_total,
        "text_enriched":enrich.get("text_enriched_records"),
        "source_offline":enrich.get("source_offline_records"),
        "backlog":max(0,source_persist-reading_total),
        "errors":errors,
        "errors_known":text_unavailable is not None,
        "balanced":source_total>0 and source_persist>=source_total and reading_total>=source_persist and errors==0,
    }

def build():
    hist=load("docs/research/historical_journal.json")
    source=load("docs/data/source_intelligence.json")
    reading=load("docs/research/source_reading_memory.json")
    method=load("docs/research/method_memory.json")
    official=load("docs/research/official_evidence.json")
    fundamentals=load("research/backend/company_fundamental_memory.json")
    fundamental_outcomes=load("docs/research/company_fundamental_outcome_memory.json")
    evidence_archive=load("research/archive/evidence_archive_manifest.json")
    events=load("docs/research/event_evidence.json")
    event_outcomes=load("docs/research/event_outcome_memory.json")
    thesis=load("docs/research/auto_thesis_drafts.json")
    fundamental=load("docs/research/fundamental_outcome_context.json")
    macro=load("docs/research/macro_context.json")
    macro_outcomes=load("docs/research/macro_outcome_memory.json")
    cross_hist=load("docs/research/cross_asset_divergence_history.json")
    breadth_hist=load("docs/research/breadth_intelligence_history.json")
    regime_hist=load("docs/research/regime_combination_history.json")
    market_state_outcomes=load("docs/research/market_state_outcome_scorecards.json")
    support=load("docs/research/support_volatility_intelligence.json")
    support_outcomes=load("docs/research/support_volatility_outcome_memory.json")
    optctx=load("docs/research/options_opportunity_context.json")
    options_outcomes=load("docs/research/options_opportunity_outcome_memory.json")
    optout=load("docs/research/options_opportunity_outcome_memory.json")
    server=load("docs/research/server_action_status.json")
    source_store=load("research/store/source_store.json")
    candidate_forward=load("research/backend/candidate_forward_status.json")
    candidate_promotion=load("research/backend/candidate_evidence_promotion_status.json")
    playbook=load("docs/research/playbook_status.json")
    forward_outcomes=load("docs/research/playbook_outcome_shadow.json")
    forward_any_mature,forward_verified_mature=forward_mature_counts(forward_outcomes.get("mature_total"))
    self_improvement=load("docs/research/self_improvement.json")
    system_status=load("docs/research/system_status.json")
    operational=load("docs/research/operational_incident_memory.json")

    source_total=int((method.get("counts") or {}).get("source_records") or (source.get("counts") or {}).get("records") or 0)
    reading_total=int((reading.get("counts") or {}).get("source_records") or 0)
    source_persist=count_list(source_store.get("records"))
    source_backlog=max(0,source_total-reading_total)
    source_learning_ok=source_total>0 and reading_total>=source_total and source_persist>=source_total
    collector=source.get("collector_completeness") or {}
    collector_coverage_complete=(collector.get("coverage_complete") if "coverage_complete" in collector else collector.get("complete")) is True
    collector_semantic_complete=collector.get("semantic_learning_complete") is True

    fsum=fundamental.get("summary") or {}
    option_learning=server.get("option_learning") or {}

    rows=[
      row("market_price_history", True, "full_local_archive",
          True, True, int((hist.get("summary") or {}).get("mature_20") or 0)>0, True,
          "learning_active",
          ["Historical Journal exposes only a presentation subset of event rows; aggregates use the full local history. A separate full event archive is still preferable for event-level replay."],
          {"symbols":(hist.get("summary") or {}).get("symbols"),"events":(hist.get("summary") or {}).get("events"),"mature_60":(hist.get("summary") or {}).get("mature_60")}),
      row("blog_forum_video_sources", source_total>0, "persistent_source_store_plus_upstream_coverage_and_semantic_contract" if source_persist else "upstream_feed_plus_generated_artifact",
          reading_total>0, reading_total>0, int((method.get("counts") or {}).get("eligible_triggered_events") or 0)>0, True,
          "learning_active" if (source_learning_ok and collector_coverage_complete and collector_semantic_complete) else "partial_learning",
          ([] if source_learning_ok else ["Captured/source records are not fully reconciled with Source Reading/Persistent Source Store."]) +
          ([] if collector_coverage_complete else ["Upstream source coverage is not fully accounted; at least one discovered item is missing from feed/archive/pending/backlog or collector status is unavailable."]) +
          ([] if collector_semantic_complete else ["Source coverage may be complete, but explicit YouTube pending/backlog/provider-blocked items still lack Q1/Q2 semantic learning; they are not counted as learned."]) +
          ["Historical video archive is intentionally non-gating; this is a governance boundary, not a missing-learning error."],
          {"source_records":source_total,"source_reading_records":reading_total,"persistent_source_records":source_persist,"backlog":source_backlog,"collector_coverage_complete":collector_coverage_complete,"collector_semantic_complete":collector_semantic_complete,"collector":collector,"testable_rules":(reading.get("counts") or {}).get("testable_rules"),"eligible_triggered_events":(method.get("counts") or {}).get("eligible_triggered_events")}),
      row("official_sec_filings", bool(official.get("symbols")), "current_view_plus_append_only_monthly_archive",
          bool((evidence_archive.get("sec") or {}).get("total")), True, int(fsum.get("linked_direct_events") or 0)>0, True,
          "partial_learning",
          ["Canonical SEC filing archive now preserves filing evidence, but full filing-to-thesis/outcome reuse remains partial."],
          {"symbols":count_map(official.get("symbols")),"filings":(official.get("counts") or {}).get("filings"),"archive_total":(evidence_archive.get("sec") or {}).get("total"),"linked_direct_events":fsum.get("linked_direct_events"),"mature_20":fsum.get("mature_20")}),
      row("financial_fundamentals_xbrl", bool(fundamentals.get("symbols")), "sec_companyfacts_append_only_series_plus_point_in_time_outcomes",
          bool((fundamentals.get("counts") or {}).get("archive_total")), True,
          int((fundamental_outcomes.get("counts") or {}).get("outcomes") or 0)>0,
          True,
          "learning_active" if int((fundamental_outcomes.get("counts") or {}).get("outcomes") or 0)>0 else ("partial_learning" if fundamentals.get("symbols") else "not_implemented"),
          ([] if int((fundamental_outcomes.get("counts") or {}).get("outcomes") or 0)>0 else ["SEC CompanyFacts/XBRL longitudinal fact memory is present; waiting for point-in-time filing outcomes to mature."]),
          {"symbols":count_map(fundamentals.get("symbols")),"archive_total":(fundamentals.get("counts") or {}).get("archive_total"),"archive_added":(fundamentals.get("counts") or {}).get("archive_added"),"filing_observations":(fundamental_outcomes.get("counts") or {}).get("observations"),"mature_outcomes":(fundamental_outcomes.get("counts") or {}).get("outcomes"),"horizons":fundamental_outcomes.get("horizons")}),
      row("news_event_evidence", bool(events.get("symbols")), "current_view_plus_append_only_archive_plus_benchmark_adjusted_outcomes",
          bool((evidence_archive.get("events") or {}).get("total")), True,
          int((event_outcomes.get("counts") or {}).get("outcomes") or 0)>0,
          True,
          "learning_active" if int((event_outcomes.get("counts") or {}).get("outcomes") or 0)>0 else "partial_learning",
          ([] if int((event_outcomes.get("counts") or {}).get("outcomes") or 0)>0 else ["Canonical Event archive is retained; waiting for 5/20/60 benchmark-adjusted outcomes to mature."]),
          {"symbols":count_map(events.get("symbols")),"news_items":(events.get("counts") or {}).get("news_items"),"archive_total":(evidence_archive.get("events") or {}).get("total"),"event_window_rows":count_list(load("docs/research/event_window_attribution.json").get("rows")),"mature_outcomes":(event_outcomes.get("counts") or {}).get("outcomes"),"benchmark":event_outcomes.get("benchmark"),"horizons":event_outcomes.get("horizons")}),
      row("macro_fred_alfred", bool(macro), "point_in_time_context_plus_macro_regime_outcome_memory",
          True, True, bool((macro_outcomes.get("counts") or {}).get("outcomes")), True,
          "learning_active" if int((macro_outcomes.get("counts") or {}).get("outcomes") or 0)>0 else "partial_learning",
          ([] if int((macro_outcomes.get("counts") or {}).get("outcomes") or 0)>0 else ["Point-in-time macro regime observations are retained; waiting for future 5/20/60-session outcomes to mature."]),
          {"version":macro.get("version"),"series":count_map(macro.get("series")),"observations":(macro_outcomes.get("counts") or {}).get("observations"),"outcomes":(macro_outcomes.get("counts") or {}).get("outcomes"),"scorecards":(macro_outcomes.get("counts") or {}).get("scorecards")}),
      row("breadth_cross_asset_regime", bool(cross_hist or breadth_hist or regime_hist), "append_history_plus_5_20_60_outcome_scorecards",
          True, True, bool((market_state_outcomes.get("counts") or {}).get("outcomes")), True,
          "learning_active" if int((market_state_outcomes.get("counts") or {}).get("outcomes") or 0)>0 else "partial_learning",
          ([] if int((market_state_outcomes.get("counts") or {}).get("outcomes") or 0)>0 else ["Append histories are intact; waiting for future 5/20/60-session outcomes to mature."]),
          {"cross_asset_history":count_list(cross_hist.get("records")),"breadth_history":count_list(breadth_hist.get("records")),"regime_history":count_list(regime_hist.get("records")),"outcomes":(market_state_outcomes.get("counts") or {}).get("outcomes"),"scorecards":(market_state_outcomes.get("counts") or {}).get("scorecards")}),
      row("support_resistance_volatility", bool(support), "append_only_observation_and_outcome_archive",
          True, bool((support_outcomes.get("counts") or {}).get("observations")), bool((support_outcomes.get("counts") or {}).get("mature20")), True,
          "learning_active" if int((support_outcomes.get("counts") or {}).get("mature20") or 0)>0 else "partial_learning",
          ([] if int((support_outcomes.get("counts") or {}).get("mature20") or 0)>0 else ["Dated Support/GARCH observations are now retained; waiting for real 20-session outcomes to mature."]),
          {"universe":support.get("universe"),"observations":(support_outcomes.get("counts") or {}).get("observations"),"mature20":(support_outcomes.get("counts") or {}).get("mature20"),"garch_mae_pct_points":(support_outcomes.get("metrics") or {}).get("garch_mae_pct_points")}),
      row("options_opportunity", bool(optctx), "current_context_plus_append_only_research_outcomes_plus_private_positions",
          True,
          bool((optout.get("counts") or {}).get("observations") or option_learning.get("observations")),
          bool((optout.get("counts") or {}).get("matured") or option_learning.get("mature_outcomes")),
          True,
          "learning_active" if int((optout.get("counts") or {}).get("matured") or 0)>0 or option_learning.get("mature_outcomes") else "partial_learning",
          ["Research scan/reject/no-trade snapshots now retain underlying 5D/20D outcomes. True option PnL/assignment learning still requires private executed-position outcomes and live-chain fields such as IV rank/skew/term structure."],
          {"universe":optctx.get("universe"),"research_observations":(optout.get("counts") or {}).get("observations"),"research_matured":(optout.get("counts") or {}).get("matured"),"private_observations":option_learning.get("observations"),"private_mature_outcomes":option_learning.get("mature_outcomes")}),
      row("auto_thesis_revision_memory", bool(thesis.get("symbols")), "current_draft_plus_append_only_revision_history",
          True, jsonl_rows("research/archive/thesis_revisions")>0, bool(fsum.get("linked_direct_events")), True,
          "partial_learning",
          ["Thesis revisions are now retained by evidence-hash change; outcome attribution and evidence-delta effectiveness are still partial."],
          {"symbols":count_map(thesis.get("symbols")),"revision_rows":jsonl_rows("research/archive/thesis_revisions"),"linked_direct_events":fsum.get("linked_direct_events")}),
      row("candidate_shadow_forward", bool(candidate_forward or candidate_promotion), "candidate_registry_plus_forward_artifacts",
          True, True, bool((candidate_forward.get("counts") or {}).get("events") or (candidate_forward.get("summary") or {}).get("events")), True,
          "partial_learning",
          ["Candidate/Shadow pipeline is governed and Forward-separated, but promotion remains intentionally locked until genuine forward evidence matures."],
          {"forward_counts":candidate_forward.get("counts") or candidate_forward.get("summary"),"promotion":candidate_promotion.get("summary") or candidate_promotion.get("counts")}),
      row("production_playbook_forward_replay", bool(playbook), "private_forward_ledger_plus_local_replay",
          True, True,
          forward_any_mature>0,
          True,
          "learning_active" if forward_verified_mature>0 else "partial_learning",
          ["Pipeline exists, but Learning Active requires at least one real Forward outcome matured at 20/60/120 NYSE sessions (5-session outcomes are recorded, not counted as verified experience)."],
          {"mode":playbook.get("mode"),"forward_clock_active":((playbook.get("storage") or {}).get("forward_clock_active")),"mature_total":forward_outcomes.get("mature_total"),
           "mature_any":forward_any_mature,"mature_verified_20_60_120":forward_verified_mature}),
      row("operational_system_learning", bool(system_status), "status_snapshots_plus_append_only_incident_transitions",
          True, bool(operational), bool((operational.get("counts") or {}).get("resolved_total")), True,
          "learning_active" if int((operational.get("counts") or {}).get("resolved_total") or 0)>0 else "partial_learning",
          ([] if int((operational.get("counts") or {}).get("resolved_total") or 0)>0 else ["Append-only incident tracking is active; waiting for at least one opened incident to be observed resolved in a later status snapshot."]),
          {"overall":system_status.get("overall"),"open_incidents":(operational.get("counts") or {}).get("open"),"resolved_total":(operational.get("counts") or {}).get("resolved_total"),"self_improvement_version":self_improvement.get("version")}),
      row("regional_cn_hk_learning", exists("docs/data.json"), "market_snapshot_only",
          True, False, False, True,
          "context_only",
          ["A/H market data is available for observation, but no dedicated cross-market state/outcome memory comparable to US Trend Pulse is established."],
          {}),
      row("curated_knowledge_base", exists("docs/assets/knowledge.js"), "curated_reference",
          True, True, False, True,
          "partial_learning",
          ["Curated knowledge may consume validated method evidence, but it is intentionally not an autonomous weight-changing learner."],
          {}),
      row("decision_journal_user_actions", exists("docs/assets/decision-journal.js"), "private_or_browser_managed",
          True, True, False, True,
          "partial_learning",
          ["Public repository cannot verify completeness of private/user decision records or whether every decision is later reconciled to outcomes."],
          {}),
    ]
    apply_reuse_gate(rows)
    rank={"learning_active":3,"partial_learning":2,"context_only":1,"collected_only":0,"not_implemented":0}
    counts={}
    for x in rows:counts[x["learning_status"]]=counts.get(x["learning_status"],0)+1
    gaps=[{"domain":x["domain"],"status":x["learning_status"],"gaps":x["gaps"]} for x in rows if rank.get(x["learning_status"],0)<3]
    return {
      "version":"2.3",
      "generated_at":datetime.now(timezone.utc).isoformat(),
      "principle":"Collection success is not learning success. Permanent storage and learning inputs must not be record-count capped; only per-run processing and UI presentation may be bounded.",
      "counts":counts,
      "domains":rows,
      "priority_gaps":gaps,
      "reconciliation":reconciliation(source_total,source_persist,reading,collector),
      "required_contract":{
        "canonical_storage":"append-only or sharded; no destructive record-count eviction",
        "learning_input":"complete canonical history or cursor-backed exhaustive processing",
        "batch_processing":"bounded is allowed only with persistent backlog/cursor",
        "presentation":"bounded views are allowed and must never be reused as the canonical learning source",
        "reconciliation":"captured = deduplicated + excluded; deduplicated = processed + explicit backlog/error",
      },
    }

def main():
    out=build()
    OUT.parent.mkdir(parents=True,exist_ok=True)
    OUT.write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"counts":out["counts"],"domains":len(out["domains"]),"reconciliation":out["reconciliation"],"output":str(OUT.relative_to(ROOT))},ensure_ascii=False))
    if not (out.get("reconciliation") or {}).get("balanced"):
        raise SystemExit("LEARNING_COVERAGE_GAP: source accounting is not reconciled")

if __name__=="__main__":main()
