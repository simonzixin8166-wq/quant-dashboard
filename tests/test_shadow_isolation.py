"""Audit 2026-12-05 P1-3: shadow / research outputs never reach the scripts that produce Owner-facing action
states (today's actions, core-tier alerts, gold/DCA reminders, server actions, playbook). Static check on the
decision producers' source plus the production_use flags of the shadow outputs that exist."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DECISION = ["today_referee.py", "core_tier_alert.py", "investment_watch_engine.py", "server_action_engine.py",
            "playbook_engine.py"]
SHADOW = ["learning_loop", "system_view", "sim_tqqq_ma200", "gemini_shadow", "image_shadow", "auto_research_journal",
          "parallel_view", "author_claims", "outlook_claims", "forward_scorecard", "learning_progress",
          "drawdown_regime", "research/shadow", "macro_event_watch", "brightline"]
for f in DECISION:
    src = (ROOT / "scripts" / f).read_text(encoding="utf-8")
    code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
    hits = [s for s in SHADOW if re.search(re.escape(s), code)]
    assert not hits, f"{f} reads shadow outputs {hits}"
# official learning statistics never read the fsc-1.1 parallel view
lp = (ROOT / "scripts" / "learning_progress.py").read_text(encoding="utf-8")
assert "parallel" not in lp and "fsc-1.1" not in lp
# shadow outputs that exist say so themselves
for rel, key in (("research/learning_loop/status.json", "production_use"), ("docs/research/today_actions.json", "production_use")):
    p = ROOT / rel
    if p.exists():
        assert json.loads(p.read_text(encoding="utf-8")).get(key) is False, rel
print(f"PASS shadow isolation: {len(DECISION)} decision producers read none of {len(SHADOW)} shadow outputs; flags false")
