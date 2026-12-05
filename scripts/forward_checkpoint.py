#!/usr/bin/env python3
"""External checkpoint of the public append-only learning ledgers (audit 2026-12-05, P0-2).

The public ledgers live in this repository; anyone with write access could rewrite a past line and commit it,
and the in-run append-only check would then compare against the rewritten HEAD. This step closes that gap:

  verify  read the latest checkpoint from the PRIVATE hash-chained ledger (myalpha-ledger-private, stream
          "forward_checkpoint", via scripts/private_ledger.py) and check that the first n lines of every
          public ledger still hash to what was recorded. Any mismatch or shrink -> FAIL: an ::error annotation,
          status "tamper_suspected", exit 1 (Daily marks the module failed; nothing is repaired automatically).
  record  append one checkpoint per session: for each ledger, line count and sha256 of its full content.

Public output: research/audit/forward_checkpoint_status.json (counts, hashes, verdict; no private data).
Without the private ledger token the step reports "not_configured" and records nothing (never a silent pass).
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import private_ledger as pl  # noqa: E402
import trading_calendar as tc  # noqa: E402

LEDGERS = (
    "research/archive/forward_observations.jsonl",
    "research/archive/forward_observations_promoted.jsonl",
    "research/archive/forward_outcomes.jsonl",
    "research/archive/learning_progress_history.jsonl",
    "research/archive/system_views.jsonl",
    "research/archive/system_view_outcomes.jsonl",
)
STREAM = "forward_checkpoint"
STATUS = ROOT / "research" / "audit" / "forward_checkpoint_status.json"
VERSION = "forward-checkpoint-1.0"


def lines_of(rel: str, root: Path | None = None) -> list[str]:
    p = (root or ROOT) / rel
    return [x for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def prefix_sha(lines: list[str], n: int) -> str:
    return hashlib.sha256(("\n".join(lines[:n]) + "\n").encode("utf-8")).hexdigest() if n else "0" * 64


def snapshot(root: Path | None = None) -> dict:
    out = {}
    for rel in LEDGERS:
        ls = lines_of(rel, root)
        out[rel] = {"lines": len(ls), "sha256": prefix_sha(ls, len(ls))}
    return out


def verify(previous: dict | None, root: Path | None = None) -> tuple[bool, list]:
    """Every ledger must still start with exactly the lines the last checkpoint saw."""
    if not previous:
        return True, []
    problems = []
    for rel, meta in (previous.get("ledgers") or {}).items():
        ls = lines_of(rel, root)
        n = int(meta.get("lines") or 0)
        if len(ls) < n:
            problems.append({"ledger": rel, "reason": "shrank", "was": n, "now": len(ls)})
        elif prefix_sha(ls, n) != meta.get("sha256"):
            problems.append({"ledger": rel, "reason": "prior_lines_changed", "lines": n})
    return not problems, problems


def latest_checkpoint(ledger) -> dict | None:
    heads, _ = ledger._heads()
    meta = (heads.get("streams") or {}).get(STREAM) or {}
    path = meta.get("last_path")
    if not path:
        return None
    text, _ = ledger.read_text(path)
    rows = [json.loads(x) for x in text.splitlines() if x.strip()]
    return rows[-1] if rows else None


def main(now: datetime | None = None, ledger=None) -> int:
    now = now or datetime.now(timezone.utc)
    session = tc.expected_latest_completed_session(now).isoformat()
    ledger = ledger if ledger is not None else pl.PrivateGitHubLedger.from_env()
    snap = snapshot()
    status = {"version": VERSION, "generated_at": now.replace(microsecond=0).isoformat(), "session": session,
              "ledgers": snap, "production_use": False}
    if ledger is None:
        status.update(verdict="not_configured", note="MYALPHA_LEDGER_TOKEN missing: nothing verified or recorded")
        print("::warning title=Forward checkpoint::not configured (no private ledger token)")
        rc = 0
    else:
        prev = latest_checkpoint(ledger)
        ok, problems = verify(prev)
        status["previous_session"] = (prev or {}).get("session")
        if not ok:
            status.update(verdict="tamper_suspected", problems=problems)
            print(f"::error title=Forward checkpoint::TAMPER_SUSPECTED {json.dumps(problems, ensure_ascii=False)}")
            rc = 1
        else:
            rec = {"record_id": f"{STREAM}|{session}", "session": session, "engine": VERSION,
                   "recorded_at": status["generated_at"], "ledgers": snap}
            res = ledger.append_many(STREAM, [rec], session)
            status.update(verdict="ok", appended=res.appended, chain_head=res.head_hash, chain_count=res.record_count)
            print(f"::notice title=Forward checkpoint::ok previous={status['previous_session']} appended={res.appended} "
                  f"chain={res.record_count}")
            rc = 0
    out = STATUS
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(status, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
