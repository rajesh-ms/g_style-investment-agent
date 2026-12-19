# First Research Loop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let an investor ask a margin question, verify the answer, reopen it and report an omission without a model, external feed or brokerage account.

**Architecture:** One local FastAPI process owns the financial calculation, publication decision and SQLite journal. Next.js presents the result and sends feedback through a same-origin proxy. The deterministic path is the comparison baseline for later agents, not a simulated AI answer.

**Tech Stack:** Python 3.12, FastAPI, Pydantic, SQLite, pytest, HTTPX, Next.js App Router, TypeScript, npm and Playwright.

**Spec:** [Investment research design, first milestone](../specs/2026-12-18-investment-research-design.md) · [Subsequent milestones](../../roadmap.md)

**Local checkpoints (18 December 2026):** The five tasks below were implemented and tested on `feat/m01-first-research-loop`. The independent review added checks for conflicting units and issuers, delayed receipts, whitespace-only retries and per-test database isolation. See the [README](../../../README.md) to reproduce the demo. No live source, model, publication or deployment is part of this checkpoint.

## Global Constraints

- Python 3.12, FastAPI, Pydantic, SQLite and pytest; Next.js App Router, TypeScript and Playwright for the web path.
- Synthetic inputs only. No external financial, model or brokerage calls. Use UTC-aware decision times and exact decimal arithmetic.
- Display one decimal place; calculate the percentage-point change before rounding. Zero revenue, conflicting observations or missing eligible periods prevent a comparison.
- Never refresh a past run in place. Persist eligible source rows, snapshot digest, formula version, verdict and response before returning an answer.
- Keep local state under `.local/` at the repository root. Feedback is append-only and never changes the active research version.

## Review Focus

1. Exactly at the publication cutoff, equivalent offsets must select the same data. One second earlier must not leak FY2. Task 1.
2. Two plausible observations disagree, revenue is zero, or rounding hides the change. Task 1.
3. A citation exists but points to a different number. No comparison may escape. Task 2.
4. A changed source, corrupted record or missing historical formula must not silently change the result. Task 3.
5. A retried feedback submission must not count twice or edit the answer. Task 4.

---

## Work map

| Task | Depends on | What can be demonstrated |
| --- | --- | --- |
| 1 | None | An off-network margin comparison with a decision cutoff |
| 2 | 1 | A verified answer or a precise reason for withholding it |
| 3 | 2 | Create, open and recompute a run through a local HTTP interface |
| 4 | 3 | File a correction once, without changing the original |
| 5 | 4 | Ask, inspect, flag and reopen through the browser |

Paths below are relative to the repository root. Commands assume PowerShell with a working Python 3.12 interpreter named `python`, and an npm-compatible Node installation for Task 5. Check `python --version`, `node --version` and `npm.cmd --version` before using them. Never replace a system interpreter. Install dependencies only when implementation is authorized. Use a fresh temporary database per automated test. Each checkpoint is independently reviewable; commit only with authorization.

### Task 1: Compute the margin change from eligible source documents

**Files:** Create `pyproject.toml`, `requirements-dev.lock`, `research/__init__.py`, `research/margins.py`, `fixtures/example-01.json`, `tests/test_margins.py`.

**Interfaces:** Consume the two source documents in the spec. Produce `compare(documents: tuple[Source, ...], decision_at: datetime) -> Comparison`. `Source` contains `source_id`, `issuer`, `period`, `available_at`, `unit`, `revenue` and `operating_income`. `Comparison` contains `reason`, `fy1_pct`, `fy2_pct`, `delta_pp` and four source-linked inputs for success. Failure returns a reason and no comparison numbers.

- [x] **1. Set up the test runner.** Run `python -m venv .venv`, then `.\.venv\Scripts\Activate.ps1`. Declare Python `>=3.12,<3.13` and pytest in `pyproject.toml`. Install pytest in the new environment and capture resolved versions with `python -m pip freeze | Set-Content -Encoding ascii requirements-dev.lock`. No global installation.
- [x] **2. Write the expected behavior.** Give each document unit `USD_millions` and use decimal strings for its amounts. Test `test_margin_change` using the fixture and UTC decision time from the spec:

```python
result = compare(documents, decision_at)
assert result.reason is None
assert (result.fy1_pct, result.fy2_pct, result.delta_pp) == (
    Decimal("18.0"), Decimal("20.0"), Decimal("2.0")
)
assert len(result.inputs) == 4
```

- [x] **3. Exercise the edge cases.** `test_cutoff` expects `missing_period` at `2026-02-01T14:59:59Z`, success at `15:00:00Z` and at `10:00:00-05:00`. `test_undefined_margin` expects `zero_revenue` for a zero denominator and `conflicting_facts` for distinct eligible FY2 operating incomes. `test_round_delta_last` uses revenues of `100` and incomes `18.04` and `18.06`; expect a displayed change of `0.0`, not `0.1`.
- [x] **4. Run red:** `python -m pytest tests/test_margins.py -q` must fail on the missing domain implementation, not test-runner setup.
- [x] **5. Implement `compare` in `research/margins.py`.** Reject naive times. Filter by `available_at <= decision_at` before checking conflicts. Use `100 × operating_income / revenue`; subtract exact ratios before quantizing to `0.1` with half-up rounding. Normalize negative zero. Record `source_id` and field locator on every input.
- [x] **6. Run green:** `python -m pytest tests/test_margins.py -q` passes all four behaviors. Review checkpoint: `Compute an as-of margin comparison`.

### Task 2: Verify citations independently of the calculation

**Files:** Create `research/verification.py` and `tests/test_verification.py`.

**Interfaces:** Consume Task 1's `Comparison` and separately preserved eligible source documents. Produce `verify(comparison: Comparison, sources: tuple[Source, ...]) -> Answer`. An `Answer` has `status`, `reason`, `summary`, `citations` and optional `metrics`. Use `verified`, `abstained` and `blocked` as distinct verdicts.

- [x] **1. Write `test_publication` and `test_incorrect_evidence`.** For the normal case expect `verified`, `delta_pp == "2.0"`, `No cause established from these figures.` and exactly `sample:FY1#/revenue`, `sample:FY1#/operating_income`, `sample:FY2#/revenue`, `sample:FY2#/operating_income` as the set of locators. Parameterize deletion of a locator, swapped periods, altered units and a changed source value. For each:

```python
answer = verify(comparison, altered_sources)
assert (answer.status, answer.reason) == ("blocked", "invalid_evidence")
assert answer.metrics is None and not answer.citations
assert "20.0" not in answer.summary
```

- [x] **2. Run red:** `python -m pytest tests/test_verification.py -q` fails because `verify` is missing.
- [x] **3. Implement `verify` in `research/verification.py`.** For a Task 1 failure return `abstained` with its reason. Otherwise resolve all required source fields independently by document ID and field. Check issuer, period, availability, unit and amount, reject duplicated or missing references and check the published figures against the source amounts. Do not accept model-written numbers or explanations.
- [x] **4. Run green:** `python -m pytest -q` passes the calculation and verification suites. Review checkpoint: `Block unsupported financial claims`.

### Task 3: Save, reopen and replay a research run

**Files:** Create `research/journal.py`, `research/api.py`, `tests/test_runs.py`; update `pyproject.toml` and `requirements-dev.lock`.

**Interfaces:** Consume `compare` and `verify`. Produce `create_app(db_path: Path, source_path: Path) -> FastAPI` and `research.api:app`. Serve `POST /runs` with `{intent:"margin_change", decision_at:<ISO timestamp>}`, `GET /runs/{id}` and `POST /runs/{id}/replay` for the `show_calculation` intent. A successful create returns `201` and `{run_id, decision_at, snapshot_digest, formula_version, answer}`. Read returns `200` and the saved run. Verified replay returns `200` with the same run plus `replay_status:"matched"` and calculation inputs.

- [x] **1. Declare and install FastAPI, Pydantic, Uvicorn and HTTPX in the same environment.** Refresh the lock as in Task 1. Check that a new environment can install `requirements-dev.lock` and `python -m pip check` succeeds.
- [x] **2. Write `test_persist_and_replay` using a temporary fixture copy and FastAPI TestClient.** Post the default cutoff, save the response, replace the current fixture's FY2 income with `30`, then open a new application instance against the same database:

```python
assert reopened.get(f"/runs/{run_id}").json() == original
replay = reopened.post(f"/runs/{run_id}/replay").json()
assert replay["replay_status"] == "matched"
assert replay["answer"] == original["answer"]
assert replay["formula_version"] == "operating-margin/v1"
```

- [x] **3. Write `test_integrity_and_time`.** Expect `409` and no metrics when the frozen source digest differs, the saved result differs from recomputation, or the formula version is unknown. Assert `404` for a missing run, `422` for a naive timestamp or unknown intent, and `201` with `abstained` before FY2. Neither the response nor stored source set of that early run may contain FY2 values.
- [x] **4. Run red:** `python -m pytest tests/test_runs.py -q` fails on the missing application.
- [x] **5. Implement persistence and routes.** Use SQLite transactions and unique run IDs. Persist canonical JSON of eligible source documents sorted by source ID, normalized UTC cutoff, SHA-256 digest of the input manifest, version, citations and answer. Resolve the database relative to the repo, default `.local/research.sqlite3`; allow a test database via `RESEARCH_DB`. Replay from saved documents only, recompute with the pinned version and compare the whole answer. Never republish a mismatched answer as verified.
- [x] **6. Run green:** `python -m pytest -q` passes after restart simulation, source substitution and tampering. Review checkpoint: `Persist and verify historical runs`.

### Task 4: Accept feedback exactly once

**Files:** Update `research/api.py` and `research/journal.py`; create `tests/test_feedback.py`.

**Interfaces:** `POST /runs/{id}/feedback` consumes `{submission_id, category, note}` with a client-generated UUID, `category` in `incorrect_fact`, `missing_evidence`, `presentation` and a trimmed 1–500 character note. Return `{feedback_id, run_id, status:"received"}`. `GET /runs/{id}/feedback` returns that run's receipts only.

- [x] **1. Write `test_feedback_retry`.** Submit the same payload twice for the same run and assert:

```python
assert (first.status_code, retry.status_code) == (201, 200)
assert first.json() == retry.json()
assert client.get(feedback_url).json() == [first.json()]
assert client.get(run_url).json() == original
```

- [x] **2. Write `test_feedback_isolation`.** A changed note under the same submission ID returns `409`, a blank note `422`, and an unknown run `404`. Reopening the database retains the receipt but a second run has no receipts. No note appears in a replayed answer.
- [x] **3. Run red:** `python -m pytest tests/test_feedback.py -q` fails because the new routes do not exist.
- [x] **4. Implement the routes and transactional insert.** Enforce a unique `(run_id, submission_id)` in SQLite; compare normalized payload on retry. Store note and receipt locally, with no prompt mutation, release endpoint or automatic correction.
- [x] **5. Run green:** `python -m pytest -q` passes. Review checkpoint: `Collect feedback without changing past answers`.

### Task 5: Demonstrate the complete user journey in a browser

**Files:** Create `web/package.json`, `web/package-lock.json`, `web/tsconfig.json`, `web/next.config.ts`, `web/app/layout.tsx`, `web/app/page.tsx`, `web/app/globals.css`, `web/playwright.config.ts` and `web/tests/research.spec.ts`; update `README.md`.

**Interfaces:** The browser uses `/api/runs` and its child paths via a same-origin rewrite to the local backend on port `8000`. Store the current run in `?run=<id>` so reloading opens the saved run, not a new analysis.

- [x] **1. Set up a minimal Next.js TypeScript app with npm scripts `dev`, `build`, `test:e2e`.** Use a supported local Node runtime and commit-ready lockfile. Playwright launches both loopback servers with an isolated temporary `RESEARCH_DB`, no remote assets or fonts. Install Chromium before the offline check.
- [x] **2. Write `research.spec.ts`.** With the fixture cutoff, submit “How did operating margin change?” and assert `Synthetic demo`, `18.0%`, `20.0%`, `+2.0 percentage points` and the no-cause notice. Click **Show calculation** and verify both divisions and all four source locators. Report a missing explanation; reload the URL and verify the same ID and one receipt.
- [x] **3. Add the negative path.** With `2026-02-01T14:59:59Z`, submitting the question hides prior metrics and explains the unavailable period. An unsupported question says `This demo supports operating margin only.` and creates no run. If replay responds `409`, show `Replay could not be verified.` without presenting new metrics.
- [x] **4. Run red:** `npm.cmd --prefix web run test:e2e` starts both processes and fails on missing UI behavior.
- [x] **5. Implement the screen.** Use the spec's sketch, labeled UTC cutoff, keyboard-accessible question, sources and feedback controls. Allow only the displayed question, ignoring case, whitespace and trailing `?`; use the replay button for follow-ups. Reuse the submission ID on retries. Never calculate numbers in the browser or send notes to a model.
- [x] **6. Verify from a clean dependency install:** `npm.cmd --prefix web ci`, `python -m pytest -q`, `npm.cmd --prefix web run build`, then `npm.cmd --prefix web run test:e2e`. All exit zero. Document setup and the two local start commands in `README.md`; verify no database, account data or environment file appears in Git. Review checkpoint: `Demonstrate the offline research and feedback loop`.

## Exit decision

Review the full change against the [spec](../specs/2026-12-18-investment-research-design.md). Keep the synthetic case as a regression test. Stop before connecting a live source or model. Passing M01 establishes arithmetic, evidence, replay and feedback mechanics only; it says nothing about forecasting skill or investment performance.
