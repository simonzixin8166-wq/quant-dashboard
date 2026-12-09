# MyAlpha View — product charter (owner-confirmed 2026-10-11; governs every change)

Every code change in this repo and in `wxc-bot` must serve this goal. If a change does not move one of the
four measures below, or breaks a principle, do not make it.

## Goal
A personal **AI investment research assistant**, not an automated trading system. Every day, in the
background and without the owner logging in or Claude writing analysis by hand, MyAlpha collects
information, checks its quality and timing, understands facts and other people's views, forms its own
explainable and falsifiable research judgments, records them append-only, re-checks them daily, scores
them when they mature, and turns verified results into reusable experience. **The owner decides and
places every order manually.**

The owner is a long-term investor: QQQM / VGT index core, QLD risk-balanced, stocks and options auxiliary.
MyAlpha protects the core discipline (DCA, staged gold buying reminders), flags risk early, and gives
evidence-based research hints on stocks and options. It never changes the owner's strategy on its own.

## Why we collect: to train MyAlpha itself (owner, 2026-10-29)
Everything MyAlpha collects — prices, macro, filings, events, forum posts, blogs, videos — exists for one
purpose: **to train the MyAlpha system so that its understanding, judgments and alerts become measurably
more intelligent and more professional over time.** Collecting without learning has no value; a source that
never improves any of the four measures below is a cost, not an asset.

"Training" here means a closed loop, not model fine-tuning and not hoarding content:
collect → understand (structured, traceable claims) → turn into testable rules / methods → verify against
real outcomes → attribute errors and feed the fixes back → keep only what is proven as reusable experience.
Progress is shown only on the evidence ladder:
Collected → Parsed → Testable → Historically tested → Shadow observed → Forward validated → Promotion eligible.
No level implies the next; Forward validated still needs the owner's explicit approval before any production
use, and training never means automatic orders or changing production thresholds.

## The four measures (report them with denominators; never substitute feature counts)
1. Does it understand information correctly? (precision / recall / abstention on frozen, unseen tests)
2. How many independent, evidence-based judgments does it form? (not restating authors; abstain when unsure)
3. How much verified experience has it accumulated? (only matured 20/60/120 NYSE-session outcomes count)
4. Is it becoming more reliable over time? (trends + error attribution)

## Principles (non-negotiable)
- Trustworthy, traceable data: source, as_of, first_seen, hashes; missing data → explicit `unavailable`.
- Zero new paid APIs / data / services unless the owner approves in advance.
- Third-party content (owner, 2026-11-09): obtain it through compliant channels only (official RSS/API, public pages
  per the site's rules at low frequency, transcripts, filings, owner forwards/saves). Full text may be kept long-term
  ONLY in private repos for personal, non-commercial learning and backtesting, never published; public repos and
  Pages keep short excerpts, locators and hashes. Never circumvent access controls or paywalls (no proxy/IP rotation,
  UA spoofing, captcha solving, login-cookie scraping, or caches/archives of blocked content).
- No automatic orders, no broker order API, no changes to production thresholds or the owner's allocation.
- Private positions stay private and per account; never merged, never published.
- Unverified claims stay shadow (`production_use=false`); author self-reported trades are only
  "compatible with market data", never "verified".
- Historical reconstruction ≠ genuine forward; dev set ≠ frozen test; engineering QA PASS ≠ learning PASS.
- Learning stays **UNPROVEN / FINAL=NO** until matured outcomes and reliable understanding prove otherwise.

## Front end: clear results, jargon in the back end (owner, 2026-11-21)
The owner is not a finance professional. The site must answer at a glance: is there anything to do today, what,
and why.
- The front page shows plain-language results first: today's actions (≤3, or "nothing to do today"), a one-line
  hold summary, and folded watch items. Technical and financial terms (drawdown math, recall, CI, evidence ladder,
  shadow, MAE…) stay in the back end and in expanded details, translated into plain Chinese on the page.
- Two things are never cut for brevity. First, a one-sentence risk or uncertainty note when it matters. Second,
  the evidence: it is folded behind the card, never deleted, and stays traceable.
- Keep data and pages lean. Every artifact, module and tab must say which decision it serves; duplicates are
  merged, and unused ones are retired or kept back-end only. Removals are listed for the owner and approved first.
- Monthly review checks goal drift (does each change move the four measures?) and new redundancy.
- A full site redesign follows once the data and module cleanup is done (after S4-3 and the inventory).

## Working rules
- Small PRs → CI → merge → production verification; report progress on Issue #133 with PR / SHA /
  Actions run / evidence. Reuse existing pipelines (Daily, research-close, Guardian, QA) before adding new ones.
- The long-term plan is #133 comment 6107376896 (milestones M1–M4); latest execution orders follow it.
- Manual trigger for instructions (owner decision #133 6184936851): the hourly #133 instruction watcher is off;
  nothing polls #133 for instructions on a schedule. One exception (owner, 2026-11-24, option B): a weekly deep
  review runs on its own every Sunday 10:17 Beijing time. It checks the system's reasoning quality, reports the
  four measures against last week, names the largest gaps to the goal with concrete proposals, and opens small
  fix PRs; anything needing an Owner decision is listed, never done.
- Primary sources first (owner, 2026-11-24): when Claude or any model searches the web for facts, query in English
  and prefer first-hand sources (SEC filings, Fed/BLS/FRED, company IR, exchange data, Reuters, Bloomberg, WSJ,
  CNBC original reports); Chinese re-compilations (财联社, 华尔街见闻, 36氪 …) are leads to verify, not evidence.
  Summarise for the Owner in Chinese and cite the primary link. System understanding (Gemini) labels only the
  text MyAlpha already holds and never web-searches; if web search is ever added, the same rule applies.
- Act like an agent, not a ticket queue (owner, 2026-11-24): when work shows the system drifting from the goal or
  missing an obvious next step, say so at once with a proposal; do not wait to be asked.
- Find and fix problems on its own (owner, 2026-11-27): MyAlpha should detect its own errors and fix them in the
  back end, then report the result; the Owner should not have to find or hand-fix routine problems. Allowed without
  asking first: changes that are evaluation-gated, reversible and away from trading, e.g. understanding prompts and
  example library, data-quality guards, and bug fixes with tests. Each runs in shadow first, is promoted only if
  its measured scores do not drop, and can be rolled back with one setting; results go into the weekly review.
  Still Owner-approved first: trading rules, thresholds, positions, allocation, Secrets, cron, permissions,
  repository variables, paid services, and promoting any system view into production use.
  Understanding self-improvement loop (December): auto-collected hard cases (Gemini vs ce5 disagreement, failed
  quote checks, contradictions) -> automatic re-check -> optional 1-minute Owner thumbs on 3-5 items a week ->
  verified examples library used as in-context examples -> weekly eval on dev + newly audited items -> shadow week
  -> promote or roll back.
- Merging (owner, 2026-11-27: "尽可能减少人工参与"): Claude merges its own low-risk PRs once every required check is
  green, then verifies production the next run and reports on #133 and in the weekly review. Low-risk = bug fixes
  with tests, understanding prompts / example library (shadow first), data-quality guards, sim and research
  back-end scripts, docs and tests, and (owner, 2026-12-09) workflow edits that only add or change manual-dispatch
  inputs or the env they pass, without touching schedules, triggers, secrets, permissions or the run order. The Owner
  still merges: other changes under `.github/workflows` (schedules, triggers, run flow, secrets use, permissions),
  the privacy canary / guardrail / publication rules, anything touching trading rules, alert
  thresholds, positions or allocation, switching the homepage default, and charter (CLAUDE.md) edits. Any doubt
  -> Owner merges. A red check never merges; a bad merge is reverted and logged in lessons_learned.
- Learning loop (owner, 2026-11-24): the next milestone is a daily back-end loop on free Gemini: look (what changed)
  -> think (falsifiable system views, abstain when unsure) -> check (score matured views, attribute errors) ->
  summarise (only verified lessons kept; improvement proposals go to the Owner). Plan: Claude project
  claude/agent_loop_plan_2026-11-24.md.
- No duplicate sessions: after posting an acknowledgement, re-read #133. If an earlier Claude acknowledgement
  already cites the same instruction id, stop immediately (no PR, no further comments). Before starting, also
  check open PRs in both repos for in-flight work on the same item.
- Routine health is watched by Actions, not Claude: Daily Guardian sends one Telegram alert per session when it
  gives up; the weekly change summary (Learning Quality Weekly) is written/sent only when a field changed.
