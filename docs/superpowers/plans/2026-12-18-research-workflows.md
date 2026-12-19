# Research Workflows Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver M03–M11 on the existing local desk, including real provider and licensed-source verification.

**Architecture:** Keep Python as the evidence, policy and calculation authority. Add versioned append-only studies in the journal database; each workflow freezes the admissible inputs and model selections and re-evaluates its deterministic result on replay. Next.js shows the result, evidence, branches and refusal states.

**Tech Stack:** Python 3.12, Pydantic, FastAPI, SQLite, Next.js, TypeScript, pytest and Playwright.

**Spec:** [Approved design and stories 1–19](../specs/2026-12-18-research-workflows-design.md).

## Global Constraints

- Ask Matt 1.3.2: implement the checked-in work graph with TDD, then independent standards and spec reviews. Owner approved continuous implementation and testing; no production activation, live orders, paid provisioning or release.
- One integration branch from `04c170f`. Native integration, parallel work on independent components only. Do not change old canonical answers, receipts or URLs.
- Only fictional data in tracked files and screenshots. Private sources, owner authorization and local proxy credentials stay server-side. No redirects or remote provider override. One explicit outbound preview before model use.
- Bound each collaboration to two peer rounds, eight total calls, 90 seconds and at most two repairs within those limits. No model writes, math, raw portfolios or authority.
- Pin UTC cutoff, versions, evidence, inputs and outputs. Use exact amounts, separate verified/abstained/blocked/failed outcomes and show failure visibly. Isolated databases and archives per test.
- Run `python -m pytest` from the root in the 3.12 environment. For each step below write one named public behavioral case, run the specified file to see it fail, implement the matching behavior, rerun to green, then repeat for the next behavior. Commit only the relevant files. Each increment includes a desk journey in `web/tests/<name>.spec.ts`; run `npm.cmd --prefix web run test:e2e -- <name>.spec.ts` before closing it.

## Review Focus

1. A changed parent or invented ID must clear the answer even on reload (task 1).
2. Concurrent and stale approvals cannot replace the active prompt (task 2).
3. Sealed investigators cannot share an earlier draft or exceed shared budgets (task 3).
4. Corrections, stale bars and missing sessions must not change historical results or create triggers (tasks 4 and 6).
5. A future outcome, reused holdout or omitted failed trial cannot improve reported scores (tasks 7–9).

---

## Work map and common interfaces

Run from the approved design branch. Add `research/studies.py` for `StudyBook(journal)` and `research/desk.py` for route wiring in `research/api.py`. Each task exposes one domain module or router with public tests. All new routes start `/desk`, proxied by `web/next.config.ts`. Use strict JSON and decimal strings. Web features live in `web/app/desk/` and use existing `request` with `/api/desk`. Each study has `study_id,kind,parent_id,decision_at,snapshot_digest,status,result` and frozen server-side data. GET `/desk/studies/{id}` and POST `/desk/studies/{id}/replay` must not call a model or refresh data. Tests assert the returned outcome, not database implementation details. Workflows with independent event streams own their transactional state and expose replay through the desk.

### Task 1: M03 — Evidence-based follow-ups

**Files:** Common interfaces above, `research/provider.py`, `research/attribution.py`, `research/followup.py`, `tests/test_followup.py`, `tests/test_provider.py`, `tests/test_attribution.py`, `web/app/page.tsx`, `web/app/desk/FollowUp.tsx`, `web/tests/followup.spec.ts`.

**Interfaces:** POST `/desk/followups/preview` and `/desk/followups` with `run_id,question,mode` (`local` or `copilot`); execution additionally takes `preview_digest,submission_id`. Read the parent via `Journal.read(run_id,replay=True)`. `provider.select_tool(question, *, prompt, model, timeout)` returns a validated JSON selection with usage. `attribution.resolve_review(archive, parent, review)` checks one pinned quote.

- [ ] Red: `test_followup_survives_restart` asserts `child["parent_id"] == run_id` and `replayed == child` after disabling model access. Run `python -m pytest tests/test_followup.py -q`; expect missing route.
- [ ] Save immutable study, request identity, normalized claims and validated selection. Reject replay corruption, mismatched preview, cross-run retry and invented tool fields. Keep figures when explanation is absent. Verify supported and missing passage, prompt injection, unsupported question, timeout, offline and real proxy transport.
- [ ] Green: `python -m pytest tests/test_followup.py tests/test_provider.py tests/test_attribution.py -q` and browser preview/reopen/409 checks pass. Commit `Answer grounded questions about saved research`.

### Task 2: M04 — Correction lab (after 1)

**Files:** `research/lab.py`, `research/owner.py`, `tests/test_lab.py`, `web/app/desk/Lab.tsx`, `web/tests/lab.spec.ts`.

**Interfaces:** `active_prompt(journal) -> str` for new follow-ups. `/desk/lab` review, candidate and evaluation routes plus owner-only decisions outside the model surface.

- [ ] Red: `test_stale_approval` checks `response.status_code == 409` with unchanged baseline. Run `python -m pytest tests/test_lab.py -q`; expect missing approval contract.
- [ ] Tie receipts to claims, independently verify the isolated pricing correction, freeze grading partitions and compare actual prompt outputs including positive controls, usage and regressions. Use atomic version-bound decisions, revision, silence, rejection, activation, rollback and restart tests in isolated journals only.
- [ ] Green: rerun the file and lab browser tests; verify old answers after prompt switch. Commit `Evaluate corrections and guard prompt releases`.

### Task 3: M05 — Peer comparison (after 1)

**Files:** `research/comparison.py`, `research/peers.py`, `tests/test_comparison.py`, `web/app/desk/Comparison.tsx`, `web/tests/comparison.spec.ts`, fictional archives.

**Interfaces:** `/desk/comparisons`, three reviewed set IDs, cutoff, scenarios and protocol. Return aligned figures, typed exchange, dissent, reversals and usage. Reuse the protocol runner in M11.

- [ ] Red: `test_material_dissent` asserts `winner is None` for 12 vs 11 with a disputed −2 pp shock; `python -m pytest tests/test_comparison.py -q` fails before the comparison exists.
- [ ] Add distinct imported issuers, mismatch and tie checks, sealed roles, linked messages, retries, deadline/repair exhaustion and a matched single-model comparison. Show sources and unavailable dimensions.
- [ ] Green: rerun comparison and browser tests including the one-point tie and cross-run refusal. Commit `Compare aligned filings with bounded dissent`.

### Task 4: M06 — Prices and valuation (after 3)

**Files:** `research/market.py`, `research/valuation.py`, `tests/test_market.py`, `tests/test_valuation.py`, `web/app/desk/Valuation.tsx`, `web/tests/valuation.spec.ts`.

**Interfaces:** Reviewed local price import, dated `bars` with feed, session, available instant, OHLCV and action references; `/desk/valuations` pins that evidence with explicit annual assumptions.

- [ ] Red: `test_constant_cash_flow` asserts `value_per_share == "100.00"` for annual 100, rate 10%, growth 0, debt 0 and 10 shares. Run `python -m pytest tests/test_valuation.py -q`; expect missing valuation.
- [ ] Add historical eligibility, expiry and license checks, branch shocks with explicit sensitivities, base/downside factors and break-even. Verify missing inputs, share basis, stale sessions and rate ≤ growth. Record a private licensed-source check separately.
- [ ] Green: rerun market, valuation and browser tests, and verify a genuine permitted export before declaring acceptance. Commit `Pin market evidence and stress cash flows`.

### Task 5: M07 — Portfolio fit (after 4)

**Files:** `research/portfolio.py`, `tests/test_portfolio.py`, `web/app/desk/Portfolio.tsx`, `web/tests/portfolio.spec.ts`.

**Interfaces:** `/desk/portfolios` accepts a local portfolio, reviewed policy, candidate allocations, funding and downside assumptions. Return comparable alternatives with veto reasons.

- [ ] Red: `test_cap_beats_rank` asserts `before == "12"` and `after == "17"` and veto at 15%. Run `python -m pytest tests/test_portfolio.py -q`; expect missing portfolio evaluation.
- [ ] Implement the full story 11–12 fixture, dated look-through, no change, cash and risk ledger, equal cap, double counting, missing policy, stale holdings, uncovered funds and ties.
- [ ] Green: rerun the file and browser journey including a rejected allocation. Commit `Apply portfolio policy before ranking`.

### Task 6: M08 — Setup tracking (after 4)

**Files:** `research/setups.py`, `tests/test_setups.py`, `web/app/desk/Setups.tsx`, `web/tests/setups.spec.ts`.

**Interfaces:** `/desk/setups` stores reviewed conditions, tracks pinned eligible sessions and returns an immutable state timeline and chart series.

- [ ] Red: `test_setup_boundary` asserts `state == "triggered"` at 110 and 1,000; `python -m pytest tests/test_setups.py -q` fails on missing evaluator.
- [ ] Implement close ≤90 invalidation, trigger, then third-session expiry, terminal immutability and gap/feed/staleness refusal. Provide a dated chart and accessible table.
- [ ] Green: rerun setup and browser tests against each path and restart. Commit `Replay conditional setups without orders`.

### Task 7: M09 — Outcomes (after 6)

**Files:** `research/outcomes.py`, `tests/test_outcomes.py`, `web/app/desk/Outcomes.tsx`, `web/tests/outcomes.spec.ts`.

**Interfaces:** `/desk/outcomes` handles dated registration, resolution and linked corrections. Freeze windows and distinguish prospective, historical, simulated fill and voluntary observations.

- [ ] Red: `test_forecast_clock` asserts no premature resolution and `brier == "0.04"` for probability 0.8 with event true. Run `python -m pytest tests/test_outcomes.py -q`; expect missing outcome workflow.
- [ ] Implement monotonic server registration, immutable deadline and fixed matching benchmark dates, costs, missing and tied results, calibration, excursions, expectancy, drawdown, coverage and process verdict.
- [ ] Green: rerun outcomes and browser tests with pending, expired, abstained and resolved records. Commit `Score registered forecasts and setups`.

### Task 8: M10 — Strategy lab (after 5 and 6)

**Files:** `research/backtest.py`, `tests/test_backtest.py`, `web/app/desk/Backtest.tsx`, `web/tests/backtest.spec.ts`.

**Interfaces:** `/desk/backtests` previews a typed rule and ledger, then locks trials and holdout consumption. Use dated universes, signals, action events, prices and benchmark.

- [ ] Red: `test_next_open` asserts `shares == 9` and `cash == "9.00"` from 100 cash at a 10 open with a 1 fixed fee. Run `python -m pytest tests/test_backtest.py -q`; expect missing simulation.
- [ ] Match hand-checked ledgers including dividends, splits, exits and delistings. Exercise ranking/ties, late revisions, missing opens, fees/slippage, ambiguity, rejection history and one-use holdouts.
- [ ] Green: rerun simulation and browser tests including an already seen holdout. Commit `Audit strategy variants against an untouched interval`.

### Task 9: M11 — Learning review (after 2, 3 and 7)

**Files:** `research/learning.py`, `tests/test_learning.py`, `web/app/desk/Learning.tsx`, `web/tests/learning.spec.ts`, `README.md`, `docs/roadmap.md`.

**Interfaces:** `/desk/learning` runs matched trials and summarizes case-level evidence and separate shadow outcomes; only M04 may propose/activate candidates.

- [ ] Red: `test_failed_trials_count` asserts `attempts == 8` for two repetitions of four protocols with failures included. Run `python -m pytest tests/test_learning.py -q`; expect missing learning review.
- [ ] Implement failure attribution, controlled protocol comparisons, frozen grading, trial order, calls, usage, cost unknowns, regressions, coverage and pending shadow cases. Test a lucky error and no automatic activation.
- [ ] Green: rerun learning and browser tests. Commit `Review learning and regressions across workflows`.
- [ ] Verify `python -m pip check`, `python -m pytest -q -W error` with private checks configured; `npm.cmd --prefix web ci`, `npm.cmd --prefix web run build`, `npm.cmd --prefix web run typecheck`, `npm.cmd --prefix web run test:e2e`. Expect zero failures. Inspect desktop and narrow journeys, complete independent reviews and verify only fictional evidence is tracked. Record external gaps separately; never infer acceptance from a skipped test.
