# Own-volatility forecast range Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Compare a range sized by each stock's own volatility with today's shared range, on up to 25 years of signal dates.

**Architecture:** Add a `scaled` arm to the opt-in development window, reusing the existing sampling and calibration helpers. Score both ranges on identical rows in the development report. Extend the bounded calendar table.

**Tech Stack:** Python 3.12, NumPy and pytest.

**Spec:** [2026-12-25-own-volatility-range-design.md](../specs/2026-12-25-own-volatility-range-design.md)

## Global Constraints

- Fictional fixtures only. No real prices, tickers or figures in tracked files.
- v1 forecasts on saved datasets, the v1 manifest, receipts and replay stay identical.
- Unit: `vol ** 0.75 * sqrt(sessions / 252)`. A reading below 0.001 counts as none. Minimum history: 20 cases, 4 target dates.
- No automatic activation. No result authorizes a release.

## Review Focus

1. Zero volatility: withheld and left out of the pool, not a division error or a range that swamps every other stock's.
2. Extreme volatility: a withheld range with a reason, not an overflow.
3. Past cases without a volatility reading: left out, and not counted toward the minimum.
4. A blend withheld for a stale start: `scaled` is withheld with the same reason.
5. One date or issuer supplying the whole gain, or a volatility group whose coverage gets worse: no positive verdict.

### Task 1: Calendar back to 2000

**Files:** `research/market_calendar.py`, `tests/test_forecast_dates.py`, `tests/test_forecast_development.py`, `tests/test_monthly_universe.py`, `docs/market.md`, `docs/outcomes.md`

**Interfaces:** `day()`, `close()` and `sessions()` accept 2000-01-01 onward. Signatures are unchanged.

- [x] Red: `window("2001-12-18")["end"] == "2002-03-28"`; closed on 2001-09-11 to 14, 2004-06-11, 2007-01-02 and 2012-10-29 to 30; 13:00 closes on 2002-07-05 and 2003-12-26; `day("1999-12-31")` still raises.
- [x] Pin the sessions per year for 2000–2012: 252, 248, 252, 252, 252, 252, 251, 251, 253, 252, 252, 252, 250.
- [x] Move the two tests that rely on the first covered dates to 2000: `test_calendar_warmup_has_no_lag_before_coverage` and `test_liquidity_needs_only_60_supported_sessions`.
- [x] Green: add the 2000–2012 entries. Run `python -m pytest -q tests/test_forecast_dates.py tests/test_forecast_development.py`; expect zero failures.

### Task 2: The `scaled` arm

**Files:** `research/forecast/models.py`, `tests/test_forecast_development.py`

**Interfaces:** `development_window` adds `predictions["scaled"]` to every row and `details["scaled"]`. `manifest(development=True)["models"]["scaled"]` describes it. Private helpers `_sample` and `_calibrate` take an optional unit; without one their results are unchanged.

- [x] Red: with past misses of −1.15 to 1.15 units in steps of 0.1, expect `110 * exp(±0.92 * unit)` around a blend of 110, and log widths in the ratio `4 ** 0.75` for volatilities of 0.8 and 0.2. The point equals the blend's.
- [x] Red: missing volatility and a withheld blend both withhold `scaled`. Too little usable history keeps the point and withholds the range. Cover zero and extreme volatility.
- [x] Green, then run the development tests and the v1 model tests; expect zero failures.

### Task 3: Score the ranges

**Files:** `research/forecast/metrics.py`, `research/forecast/development.py`, `tests/test_forecast_development.py`, `docs/forecast.md`

**Interfaces:** `_interval(rows, name)` adds `score`. Each summary gains `ranges` with `n`, `models`, `by_volatility`, `by_date`, `uncertainty` and `sensitivity`. `decision(blocks)` gains `scaled_range`: true, false or null.

- [x] Red: a 95–105 range on a 100 start scores 0.6 for actuals of 110 and 90.
- [x] Red: `scaled_range` is true only when both periods improve without any one date or issuer and coverage is at least as close to 80% in every volatility group; null with one date, one issuer or missing rows.
- [x] Green, document the fields, then run `python -m pytest -q`; expect zero failures.
- [x] Run `python -m research.forecast develop` on the fictional practice data. Privately, confirm the arm reproduces the research calculation on real prices.
- [x] Review the whole change against this plan and the spec.
