# Forecast Lab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bring the quarterly pilot into the research desk, test new signals, models and independent reviews, and preserve honest comparisons even when the controls win.

**Architecture:** A private immutable dataset feeds a deterministic Python experiment. FastAPI and the CLI share a journal-backed service; Next.js displays saved predictions, linked reviews and later outcomes. Prediction, grading and release authority remain separate.

**Tech Stack:** Python 3.12, NumPy, FastAPI, Pydantic, SQLite, lxml, Next.js, TypeScript, pytest, Playwright.

**Spec:** [Approved M12–M17 design](../specs/2026-12-19-forecast-lab-design.md)

**Local acceptance:** [December 19, 2026 verification](../../forecast-verification.md).
The checklist tracks delivered behavior and verification, not literal test
names. M12 and M13 share a commit because importing and revalidating the
pilot both depend on the signal implementation. Publication is separate.

## Global Constraints

- Use Ask Matt's implementation and TDD workflow at the approved public numerical, import, CLI, HTTP, provider and browser boundaries. Review standards and specifications independently.
- No production activation, brokerage, upload of private records, subscriptions or cloud work. Tracked examples are fictional. Rehearsal and historical imports never become prospective evidence.
- Frozen version 1 JSON. UTC instants, date-only historical filings strictly before signal day. Predict on signal day after close, target next calendar quarter's last session. Keep labels separate until scoring. Display USD to cents, compute with unrounded data.
- Use CPU, no model file deserialization. Store timing separately from deterministic results. Verify exact IDs, versions and digests. Use only local paths from operator CLI settings and only server catalog IDs in web requests.
- Each task's tests below are individual red → green cycles at the indicated interfaces, not bulk test generation. Run commands with the project Python environment; commit only owned files. Do not push or merge.

## Review Focus

1. Later revisions, late publications and issuer identity breaks must not leak into a signal or its training window.
2. A weak or sparse arm cannot win by hiding failures, excluding declines or learning calibration from the current target.
3. Parallel confirmation, alias imports and crashes must not expose holdout labels twice or let predicted results be edited.
4. A stale browser draft, untrusted text or a cross-run reference must not change a prediction or send unexpected evidence.
5. Missing/altered archives and an unverified clock must fail closed; offline replay cannot make a model call.

---

## Shared contracts

Modules below are in `research/forecast/`. Public boundaries exchange finite JSON dictionaries. A dataset is `{version:1, name, mode, sources, rows, outcomes}`. `mode` is `fictional`, `reconstruction` or `as_of`. `sources` contains versioned provenance records. Every member/signal row, including abstentions, has `{symbol,cut,end,price,features,evidence,reason}`. Dates are ISO days, price positive number or null for missing, features flat numbers/null, evidence a list of `{id,label,value,source}` with optional metadata; reason null or a safe string. Outcomes are separate records `{symbol,cut,end,actual,available_at}`; only reconstruction may have unknown timestamp. Additional provenance keys are allowed. No `y` or `actual` in a feature row.

An eligible training observation is that same row plus `y` (simple return). A model result is `{point,probability,bear,base,bull,n,reason}` with prices in USD, nulls for unsupported quantities and `n` calibration count. A scored case is `{symbol,cut,end,price,actual,status,reason,predictions}` with `predictions` keyed by model ID. Status is `resolved`, `pending`, `missing`, `failed`, `expired` or `abstained`. Use `flat`, `technical`, `sec`, `combined` as immutable control IDs. Score only eligible observations, retain every attempted row. Freeze any extra schema fields in operator docs.

Review decisions: reserve terminal holdout dates before tuning, lock the candidate before unsealing and consume once. Use 50% unchanged plus equal parts boosted tree, expanded ridge and autoregression, withholding the blend when incomplete. Use P(up)>0.5 for probability calls, count exact flat separately, and show false-bull rate, signed percentage bias and MAPE on actual declines. Require improved down recall, no worse matched MAPE, Brier and coverage versus combined, and better MAPE than flat to flag a promising result, never automatic release. Compare single, sealed and challenged review quality using the same budget. Display oracle, refit and challengers side by side; no oracle data enters a fit.

### Task 1: M12 — dates, dataset and pilot

**Files:** `research/market_calendar.py`, `research/forecast/{__init__,dates,pilot,archive,example}.py`, `tests/test_forecast_{dates,pilot,archive}.py`, `requirements-dev.lock`, `pyproject.toml`.

**Interfaces:** `dates.window(cut: str) -> dict` with end, cutoff, next_open and deadline; `pilot.load_pilot(root: Path, breaks: dict[str,list[str]]) -> dict` returns a reconstruction. `archive.save(root: Path, data: dict) -> str`, `archive.load(root: Path, identity: str) -> dict`, `example.dataset() -> dict`. No published script imports.

- [x] Test `test_calendar` (2026-12-18 → 2027-03-31, second-session deadline 2027-04-02 22 UTC); `test_unchanged_after_revision` and `test_corrupt_archive` require identical earlier rows and rejected byte changes. Pilot tests cover exclusions, dates and raw source checksums.
- [x] Run `python -m pytest tests/test_forecast_dates.py tests/test_forecast_pilot.py tests/test_forecast_archive.py -q` per file; expect missing behavior before implementation.
- [x] Implement the verified 2027 exchange schedule, source receipts, local content-addressed archives and frozen compatibility features. Preserve the documented 2016 start, pre-cutoff rule, identity-break sidecar, 252/256 rule and missing reasons. Pin NumPy in the lock. Fictional data spans multiple years with both outcomes and future targets.
- [x] Repeat targeted commands; expect pass. Validate private parity with task 8, never from fixture outputs at fit time.
- [x] Commit calendar, imports, rehearsal and tests.

### Task 2: M13 — feature families

**Files:** `research/forecast/signals.py`, `tests/test_forecast_signals.py`, `docs/forecast-signals.md`.

**Interfaces:** `signals.enrich(data: dict, observations: list[dict]) -> dict` returns a new dataset. `signals.technical(prices: list[float], benchmark: list[float]) -> dict` returns candidate features. Each family uses `fund_`, `tech_`, `macro_` or `text_` prefix. Document the dated observation JSON schema for the CLI.

- [x] Test `test_frozen_release` (a later revision leaves the original signal unchanged), `test_absent_is_not_neutral`, duplicates, inverted guidance basis, pre-release consensus and wrong sector or split.
- [x] Run `python -m pytest tests/test_forecast_signals.py -q`, expect missing behavior.
- [x] Implement freshness and rights gates, matched EPS surprise and P/E, cash-flow trend, comparable guidance change, relative momentum, volatility change, drawdown, trend reversal, rate change, inflation, spread and deduplicated lexicon sentiment, risk-section changes and novelty. Preserve dated evidence IDs, missing reasons and provenance. Include benchmark and four lagged monthly returns `lag1` through `lag4` when available.
- [x] Repeat tests; expect pass, including missing or stale inputs for every family.
- [x] Commit signals, operator examples and tests.

### Task 3: M14 — controls, candidates and calibrated ranges

**Files:** `research/forecast/models.py`, `tests/test_forecast_models.py`.

**Interfaces:** `models.predict(train: list[dict], test: list[dict], history: list[dict]) -> list[dict]` returns one predictions mapping per test row, same order. `history` contains settled prior scored cases only. `models.manifest() -> dict` returns versions and parameters. Input features from tasks 1–2: `mom,trend,long,vol,rsi`, `growth,margin,capital,roa,flow,liquidity` plus the prefixes and lags above.

- [x] Test `test_constant_label` (constant 10% training returns ⇒ combined 110 on 100), `test_calibration_requires_past` and mutation of a future outcome. Require nontrivial tree and autoregression, ordered bands and explicit sparse refusal.
- [x] Run `python -m pytest tests/test_forecast_models.py -q`, expect red.
- [x] Fit exact compatibility ridge and each incremental family with ridge; compare an all-family model, deterministic squared-error boosted regression trees, lagged-return autoregression, independent training-only bias correction and conservative combination with the unchanged control. Use fixed parameters documented in the manifest. Calibrate each candidate from pooled out-of-sample residuals with at least 20 settled observations across four dates, or explicitly withhold. No tuning against the inspected test year.
- [x] Repeat tests; expect pass and no changes to the earlier training predictions when labels change later.
- [x] Commit models and tests.

### Task 4: M15 — independent challenge and reply

**Files:** `research/forecast/review.py`, `tests/test_forecast_review.py`, `docs/forecast-review.md`.

**Interfaces:** `review.preview(row: dict, mode: str) -> dict`, `review.run(row: dict, mode: str, preview_digest: str) -> dict`, `review.verify(row: dict, receipt: dict) -> None`. Mode `none`, `local` or `copilot`; row is one feature row without outcomes, optional fictional `rubric` with expected support and contradiction IDs.

- [x] Test `test_review_keeps_numbers_fixed`, `test_no_unapproved_context`, unsupported IDs, expired deadline and interruption. An authorized opt-in test exercises real fictional review.
- [x] Run `python -m pytest tests/test_forecast_review.py -q`, expect red.
- [x] Implement sealed bull/bear views, challenge, reply, dissent and a separate frozen grader. Only server-defined factors and opaque IDs may reach `research.provider.call_tool`. Enforce eight calls, two rounds, two repairs and a 90 second total deadline. Report failures, usage and unknown cost. Confirmation binds to the exact preview.
- [x] Repeat tests; expect pass and replay with unavailable bridge. Preserve ungraded real evidence.
- [x] Commit review protocol and tests.

### Task 5: M16 — scoring and audit

**Files:** `research/forecast/metrics.py`, `tests/test_forecast_metrics.py`.

**Interfaces:** `metrics.summarize(cases: list[dict]) -> dict` includes `models`, `periods`, `matched`, `learning`; each model has `attempted`, `scored`, `mape`, `direction`, `down_recall`, `within10`, `brier`, with all rates as fractions. `metrics.errors(case: dict, model: str) -> dict` returns `dollars`, `percentage`, `return_error`.

- [x] Test 100→80 with prediction 90: +10 USD, +0.125, +0.10. Test flat direction, one-sided periods, unpaired failures, expired outcomes, pending rows and null calibration.
- [x] Run `python -m pytest tests/test_forecast_metrics.py -q`, expect red.
- [x] Implement the complete M16 scorecard including per-model statuses, paired comparisons, rising/falling conditions, date-block uncertainty, regression cases and hypotheses. Put unexplained misses in unresolved; do not infer causality.
- [x] Repeat tests; expect pass with no denominator drift.
- [x] Commit scorecards and tests.

### Task 6: M16 — experiment integrity, holdouts and forward resolution

**Files:** `research/forecast/{experiment,ledger,shadow}.py`, `tests/test_forecast_{experiment,ledger,shadow}.py`.

**Interfaces:** `experiment.evaluate(data: dict, cuts: list[str]) -> dict` produces `cases`, `summary`, `manifest`, with all issuers attempted and outcome join after prediction. `ledger.Ledger(journal)` owns append-only operations, recovery, verified reads and exclusive test dates. `shadow` owns eligibility and resolution. Do not change M09 outcome semantics.

- [x] Test duplicate and interrupted submissions; aliases and concurrent holdout claims; a later price mutation leaves earlier forecasts identical; the next open is exclusive; 2-for-1 split at 55 translates to 110; late evidence expires and corrections preserve scores.
- [x] Run `python -m pytest tests/test_forecast_experiment.py tests/test_forecast_ledger.py tests/test_forecast_shadow.py -q`, expect red by slice.
- [x] Freeze policy, snapshot and schedule before work. Exclude immature labels, withhold all target observations until prediction, run calibration warm-up and compute outcomes. Use transactionally linked, digest-checked events; track rejected, interrupted and failed variants. Reserve and consume whole date blocks once across aliases. Only timely as-of records on real clocks can be forward; require group confirmation with no score preview.
- [x] Repeat tests; expect pass through restart, loss of source, clock regression and tampering.
- [x] Commit execution and audit paths.

### Task 7: M17 — service, CLI and browser

**Files:** `research/forecast/{service,api,__main__}.py`, `research/desk.py`, `web/app/page.tsx`, `web/app/desk/Forecast*`, `tests/test_forecast_api.py`, `web/tests/forecast.spec.ts`, `docs/forecast.md`, `README.md`.

**Interfaces:** `/?tool=forecast&record=<uuid>`. `GET /desk/forecast`, `POST /desk/forecast/preview`, `POST /desk/forecast`, `GET /desk/forecast/{id}`, `POST /desk/forecast/{id}/replay`. Use a digest and UUID for every confirmed action. `python -m research.forecast` uses the same service for catalog, import, preview, confirmation, review, verification, reproduction and results.

- [x] Test a fictional preview, save and reopen, stale selections, changed evidence, missing records, interruption and identical retry. Browser tests cover keyboard navigation, model filters, actual vs forecast, bands, evidence, comparison, dissent and clearing stale results at phone width.
- [x] Run `python -m pytest tests/test_forecast_api.py -q` and `npm.cmd --prefix web run test:e2e -- forecast.spec.ts`, expect missing routes and workspace.
- [x] Implement operator imports and shared service, work progress, replay without fitting, separate refit, CLI and accessible desk with all M17 controls. Preserve current routes and historic receipts.
- [x] Repeat targeted tests and `npm.cmd --prefix web run typecheck`; expect pass.
- [x] Commit integrated desk and operator guide.

### Task 8: M17 — evidence and delivery

**Files:** `tests/test_forecast_acceptance.py`, `docs/forecast-verification.md`, `docs/roadmap.md`. Acceptance may consume private files only through opt-in operator configuration.

- [x] Test private import, fresh refit, original source digests, all matched forecasts and missing case plus all pending estimates. Test a changed oracle is detected independently of training.
- [x] Run `python -m pytest tests/test_forecast_acceptance.py -q` with private opt-in, expect missing parity checks initially.
- [x] Reconcile controls within half a cent to archived prices and compare all candidate errors, coverage and bias. Record per-source and per-tool trials and adoption choices, unavailable data and unknown performance separately. Preserve private reports outside Git.
- [x] Run clean installs, `python -m pip check`, `python -m pytest -q -W error`, `npm.cmd --prefix web run build`, `npm.cmd --prefix web run typecheck` and `npm.cmd --prefix web run test:e2e`; require green with explicit opt-ins. Check desktop and mobile journeys and complete independent standards and spec reviews before handoff.
- [x] Commit acceptance evidence, operator limits and completed checklist. Keep release and deployment separate.
