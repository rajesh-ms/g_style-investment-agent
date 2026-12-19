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

## Repeating the checks

The clean Python and web installs succeeded. `pip check` found no broken
requirements. All 783 Python tests passed with warnings treated as errors
and no skips, including the opt-in checks below. The production build and
TypeScript check passed. All 69 Chromium tests passed, including 15 Forecast
Lab cases. The isolated browser checkout matched the working source, tests,
fixtures and dependency files. The UI detector reported no findings.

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
