# Quarterly development comparison Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Diagnose where an upward forecast disappears and evaluate a fixed half-dollar discount on the same eligible rows.

**Architecture:** Add an opt-in development path to the walk-forward evaluator before it joins outcomes. Keep the default policy, service, receipts and approval process unchanged. Compare each change against the same reference using an operator command.

**Tech Stack:** Python 3.12, NumPy and pytest.

**Spec:** Quarterly forecast research report, sections 3–5 (local `research/notes/final_report_quarterly-forecast-next-tests-ddb720.md`), `docs/forecast-models.md` and ADR 0001. This plan records the Ask Matt implementation and two-axis review workflow.

## Global Constraints

Fictional fixtures only. Do not alter historical trials or consume reserved names or years. No automatic activation, provider access, claims of empirical gains or changes to v1 replay. Fit only from earlier settled observations; never use the next close or future revision to choose a forecast.

## Review Focus

1. Strict null versus omitted forecast inputs, valid session horizon and number boundaries.
2. Identity changes, stale inputs, fallback sessions and revised labels never contaminate fitting.
3. Dollar midpoint before versus after the price floor; same-row price and direction comparisons.
4. Equal call counts with ties, absent classes, pending outcomes and insufficient calibration dates.
5. Opt-in isolation, protected holdouts and calendar coverage.

### Task 1: Development-only walk-forward comparison

**Files:** `research/forecast/{models,experiment,metrics,development,__main__}.py`, focused development modules and tests, `research/market_calendar.py`, calendar boundary tests, `docs/forecast.md`.

**Interfaces:** `models.manifest(development=True)`, `experiment.evaluate(..., development=True)`, matched study summary and `python -m research.forecast develop`. No change to normal results.

- [ ] Verify the published calendar. Test the old end boundary fails for September 2027, then implement the 2028 schedule. Check holiday, early closes and bounded failure.
- [ ] Red/green the fictional $100 → $110 example. With multiplier 0.82 expect 90.20, 99.20 and 100.10; at 0.5 expect pre-cap 82.50 versus post-cap 87.50. Test invalid inputs and missing volatility.
- [ ] Red/green the strict window and opt-in manifest. Freeze the reference median, expose raw and capped ratios, require all blend components, preserve withheld reasons, compare fixed omissions. Verify future labels cannot affect earlier points.
- [ ] Red/green the matched scorecard. Support date-level separation, tie attribution, volatility-only controls, equal-budget direction, support and scenario diagnostics, and delayed review. Distinguish development checks from independent qualification. Withhold unsupported conclusions.
- [ ] Red/green CLI integration. Use only practice or development snapshots. Verify coverage, abstentions and unchanged replay. Run a fictional comparison, then `python -m pytest -q`; expect zero failures.
- [ ] Review against the initial branch commit for spec and standards. Commit the scoped implementation locally; no push, release or merge.

### Task 2: Finish the audited research comparison and ship the code

**Files:** `research/forecast/{experiment,models,transfer,metrics,development,scenarios,monitor,__main__}.py`, `tests/test_forecast_{development,monitor}.py`, `docs/forecast.md`.

**Interfaces:** Same opt-in comparison and CLI as task 1. `monitor` checks completed development receipts locally. The follow-up requests publication to GitHub after verification, not activation.

- [ ] Red/green `test_training_extension_holds_underlying_points_and_control_dates_fixed`: `assert len(changed["cases"]) == 14` while eight issuers still train. Reject changing roles and training-only evaluation dates.
- [ ] Red/green withheld training counts, indeterminate single-date sensitivity and unsupported probability detail. Preserve aggregate calibration diagnostics.
- [ ] Red/green same-date ordering reversals, removal loss differences and clipped differences. Require both blocks and both window controls before a positive verdict.
- [ ] Red/green volatility-group stability using earlier settled dates only, with incumbent fallback. Compare realized distributions and paired losses by period.
- [ ] Red/green distribution versus median attribution on identical cases and withhold sparse downside conclusions. Verify automatic detection of deteriorating or incomplete evidence without consuming protected results.
- [ ] Run `python -m pytest -q`, check the private inventory for eligible independent cohorts, run the CLI and perform Ask Matt spec and standards reviews. Publish the scoped code for GitHub review; do not release a model on practice data.
