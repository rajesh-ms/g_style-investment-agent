# Forecast Lab acceptance · December 19, 2026

Scope: local development on `feat/research-workflows`. See the
[design](superpowers/specs/2026-12-19-forecast-lab-design.md),
[plan](superpowers/plans/2026-12-19-forecast-lab.md) and
[operator guide](forecast.md). The earlier [desk checks](workflow-verification.md)
still apply. This record contains no private study results.

## What was checked

| Milestone | Evidence |
| --- | --- |
| M12 | [Private replay](../tests/test_forecast_acceptance.py) checked the pinned scripts and receipts, then refit the four controls before reading the archived predictions. Every eligible starting close, observed target and control had to match within half a cent. The missing case and pending estimates were checked separately. A changed oracle failed reconciliation. |
| M13 | [Import](../tests/test_forecast_archive.py) and [signal](../tests/test_forecast_signals.py) checks covered stale and revised inputs, missing endpoints, source rights, duplicated events and timestamp cutoffs. The [pilot](forecast-pilot.md) exercised quote, benchmark, filing fact and filing text paths. |
| M14 | [Model tests](../tests/test_forecast_models.py) covered training-only transforms, independent fits, sparse calibration, ordered estimates and failures. [Walk-forward tests](../tests/test_forecast_experiment.py) checked that changing future outcomes did not change earlier predictions. |
| M15 | [Review tests](../tests/test_forecast_review.py) exercised a live fictional review, offline replay, bounded calls, unapproved inputs, partial failures and preservation of dissent. Review never sets a price. |
| M16 | [Scoring](../tests/test_forecast_metrics.py), [journal](../tests/test_forecast_ledger.py) and [settlement](../tests/test_forecast_shadow.py) checks covered matched coverage, clock boundaries, concurrent claims, process death, holdout reuse, expiry, splits and linked corrections. |
| M17 | [CLI and HTTP](../tests/test_forecast_api.py) and [browser](../web/tests/forecast.spec.ts) checks covered preview, confirmation, progress, retry, signed errors, model and quarter selection, links to evidence, and verification without refitting. An explicit refit reproduced the saved local comparison. |

## Review and regression checks

**Standards.** The evidence importer validates dated receipts and parent
observations. The operator owns local file paths. Browser requests use catalog
IDs. The catalog cache speeds discovery only: a damaged archive still blocks a
new run. An interrupted writer can be recovered without repeating a review.

**Specification.** Holdout dates are protected across aliases and concurrent
requests. Challengers exclude substituted price endpoints even where the
compatibility controls retain them. Corrections retain original scores.
The browser distinguishes incomplete history checks from complete replay,
shows archived and refitted prices, and links misses to their original evidence.

**Mobile.** The first 390-pixel check found 200 pixels of chart overflow.
The regression now checks that the final quarter fits and that wide tables
explain horizontal scrolling and can be scrolled with the keyboard. Checked
the production build in Chromium at 320, 390 and 1,220 pixels using fictional
examples. These were emulated viewports, not physical devices or Safari.

## Follow-up review of `f71ad3e..24de294`

### Standards

The review identified four documented issues, six maintainability concerns
and one ineffective replay test. The report now pairs inputs and prices with
available source locators and shows UTC decision times. Numerical failures
are distinct from abstentions. The catalog and direct reads use one rule for
browser-visible reports. Provider retries use error types instead of message
text. The model and scorer share control IDs; the independent parity check
keeps its own expected order. The review also removed repeated case-key and
default-selection logic. The replay test now catches an actual solver call.

### Spec

Seven findings, including the numerical failure issue above. The three most
serious concerned accepting changed settlement terms or the wrong instrument,
using altered derived features, and counting aliases as separate calibration
observations. Regression tests exercise each refusal. The remaining checks
cover zero-coverage previews, documented miss attribution after prediction
and explicit observation dates for fallback prices. No new model was added.

Compatibility checks cover reopening legacy evidence without a locator,
reproducing receipts that originally ignored attribution notes, and rejecting
malformed notes before a holdout claim. Older unbound forward quotes do not
qualify under the [settlement rules](forecast.md#other-confirmed-actions).

## Repeating the checks

`pip check`, the production build and TypeScript passed. The follow-up run
with private and provider checks passed all 818 Python tests then collected.
After five additional compatibility cases, the offline run passed 815 tests
and skipped the eight opt-ins. Both runs treated warnings as errors.

All 70 Chromium tests passed on the full rerun, including 16 Forecast Lab
cases. The first run stopped on a Windows directory rename during valuation
fixture setup. The isolated browser checkout matched the working source,
tests, fixtures and dependency files. The UI detector reported no findings.

Follow the [clean setup](../README.md). For the private checks set
`RESEARCH_ACCEPTANCE_DIR` and `RESEARCH_MARKET_CHECK_DIR` to the reviewed
reference directories and `RESEARCH_FORECAST_CHECK` to the private pilot
manifest. Set `RESEARCH_MODEL_CHECK=1` only with permission to use live
Copilot calls on fictional inputs. Run from the project root:

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q -W error --tb=short
npm.cmd --prefix web run build
npm.cmd --prefix web run typecheck
npm.cmd --prefix web run test:e2e
```

## VectorBT comparison checks

Run the ordinary suite with `RESEARCH_VECTORBT_PYTHON` set to an isolated
Python executable containing VectorBT 1.2.2. The [worker cases](../tests/test_forecast_vectorbt_worker.py)
cover independent capital, fees, slippage, re-entry and the two benchmarks.
The [integration cases](../tests/test_forecast_strategies.py) cover the CLI,
source hashes, matching prices, report linkage, quarterly scores, failure
discovery and refusal of inconsistent daily results on offline replay.

To repeat the [private five-year check](../tests/test_forecast_acceptance.py),
set `RESEARCH_FIVE_YEAR_CHECK` to an untracked JSON file containing
`journal` (database path), `root` (pilot export directory), `run` (forecast
UUID) and `trial` (VectorBT UUID). It checks the pinned Nasdaq mapping, at
least ten distinct stocks, the exact twenty target dates from Q4 2021
through Q3 2026, each price error, the quarterly means and execution inputs.
Reopening the parent verifies the daily ledger without invoking VectorBT.

## M18 integrity checks

Use the original pilot manifest for `RESEARCH_FORECAST_CHECK` and the
five-year manifest above for `RESEARCH_FIVE_YEAR_CHECK`. Reimport into a
**new** local journal to apply corrected share units. An old snapshot
remains an audit of its original inputs; reopening or refitting it does not
repair a price-to-earnings multiple computed on incompatible share units.
Do not overwrite old receipts.

| Boundary | Regression evidence |
| --- | --- |
| Input | [Pilot](../tests/test_forecast_pilot.py) checks missing closes around identity changes and later, multiple, reverse or ambiguous splits. [Archive](../tests/test_forecast_archive.py) rejects unsupported signals and fictional grading keys on real evidence. |
| Comparison | [Acceptance](../tests/test_forecast_acceptance.py) checks decimal half-cent boundaries. [Ledger](../tests/test_forecast_ledger.py) checks overlapping target dates, changed inputs, concurrent claims and recovery. |
| Disclosure | [Service](../tests/test_forecast_api.py) checks shadow registration and disclosure across aliases. [Browser](../web/tests/forecast.spec.ts) checks that the evaluation label does not replace the data origin or price basis. |
| Replay | [Experiment](../tests/test_forecast_experiment.py) rebuilds the outcome join and validates saved predictions without fitting. [Strategy](../tests/test_forecast_strategies.py) tests an internally balanced account with the wrong positions and interrupted validations. |

## Limits

The private replay used historical Yahoo Finance closes and SEC filings for a
fixed watchlist. Historical selection and revised data can bias the findings.
The four completed quarters do not constitute an untouched test. Estimates
for March 31, 2027 have no actual closing price yet. No real forward trial
was established by this work.

Some comparisons lack eligible inputs. See [source coverage](forecast-source-coverage.md)
for omitted historical vintages, consensus, sector and text feeds, and
[dependency trials](forecast-dependencies.md) for external tools that were
not benchmarked successfully. An unavailable score is not zero error.
Testing does not activate a model, deploy the service or authorize trading.
See [ADR 0001](adr/0001-owner-approved-improvements.md).
