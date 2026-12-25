# Forecast Lab

Open `/?tool=forecast` after following the [local setup](../README.md).
Choose **Fictional quarterly rehearsal**, check the signal dates, **Preview
run** and **Confirm run**. Select a stock, model and quarter. Check the
starting and actual close, signed miss and the uncertainty in
the bear/base/bull range. A pending result has no actual or error. A fallback
close shows its observation date and is excluded from challenger scoring.
The preview counts usable rows for each input, including zero when the
entire selection lacks a requested signal. Inspect
the downside and calibration tables and **Source evidence**. Open a local
review to compare the original, opposing and challenged views. A saved URL
contains only a local receipt ID. Verification does not fit or contact a model.

These are experimental USD **price** forecasts, not trading returns. The
starting price is the closing price at the signal session. The cutoff is
22:00 UTC on the last session on or before the 18th of the quarter's final
month. Target the last session of the following calendar quarter. No interest,
dividends, fees, trades or allocations. Unlike [Outcomes](outcomes.md), a
miss is measured close to close. A lower mean absolute percentage error
(MAPE) is better. Compare the same stocks and dates against unchanged and
combined, not just the largest displayed gain. Evaluate both rising and
falling markets. A narrow band that frequently misses is not reliable.

## Operator commands

Use the project Python 3.12 environment. The default is the desk journal;
`--db` before the command or `RESEARCH_DB` selects a different file. Use
a separate practice database to try the example below.

```powershell
$env:RESEARCH_DB = ".local/forecast-practice/journal.db"
python -m research.forecast catalog
$draft = '{"action":"run","dataset_id":"example","cuts":["2026-06-18","2026-12-18"]}'
$preview = python -m research.forecast preview $draft | ConvertFrom-Json
$preview | Format-List
# Only after checking the preview:
$id = [guid]::NewGuid().ToString()
python -m research.forecast confirm $draft $preview.preview_digest $id
python -m research.forecast read $id
python -m research.forecast reproduce $id
```

Pass `@path/to/draft.json` as a single quoted argument instead of inline
JSON for large drafts. Keep the exact UUID and payload for an uncertain
retry. After a stopped writer, `interrupt <uuid>` marks the outstanding
quarterly record interrupted. It cannot interrupt a monthly submission in
the same journal. A fresh attempt needs a fresh preview and UUID.
Interrupted holdouts remain consumed. Reproduction explicitly refits frozen
inputs and compares results, excluding execution timing.

Use `import <dataset.json> [--signals <observations.json>]` for a reviewed
local export. The returned digest is the dataset ID. The archive is beside
the database under `forecast/<database-stem>/`. Back up the journal and
archive together. Do not change the bytes in place. See [evidence and
rights](forecast-archive.md) and [signal inputs](forecast-signals.md).
Neither a change of name nor a re-import makes inspected dates unseen.
Rights, provider identity and the truth of supplied timestamps still require
review. A digest detects a change, not a dishonest source.

`pilot <acceptance.json>` is a separate opt-in, read-only reconstruction
of the original exports. Run it only with local retention permission and
the [pilot directory](forecast-pilot.md). The manifest alongside the files
contains `historical` and `pending` expected counts, `abstentions` as
`[symbol,cut,end]` triples, `breaks` keyed by symbol, and `pins` mapping
`forecast.py`, `replay_year.py`, `forecast.json`, `year-review/verified.json`,
`provenance.jsonl`, `sec/log.jsonl` and `company_tickers_exchange.json` to
their SHA-256 hex digests. Neither Python file runs. The receipt logs
exposure before fitting. On success select the new dataset in the lab.
Do not publish these files or the resulting study. This fixed watchlist
excludes non-survivors and uses potentially revised price histories.

## Quarterly development comparison

```powershell
# Eight settled dates from the fictional example:
$study = python -m research.forecast develop | ConvertFrom-Json
$study.decision
$study.comparison.models.half
$study.comparison.dates
# An existing completed development run, using the same --db as its parent:
python -m research.forecast develop $id --split 2026-12-18 --details
```

`develop` returns JSON without registering a forecast or modifying the parent.
`--details` includes individual points and errors. Keep output private.
Only the raw direction curve can expose a company probability, and only
after it passes both periods. Other probability estimates and per-event
losses stay out of the detailed output. Singleton calibration bins and
single-issuer date scores are suppressed. Window Brier scores are withheld
if only one issuer contributes to a volatility band on any date.
The fallback comparison also withholds the incumbent score if subtracting
the fallback group from a band would isolate one supported issuer.
Review bounds are withheld when the review includes just one extra issuer
beyond the published matched scores on a date.
The default split is the middle signal date; `--split` sets the first date of
block two. Choose dates before inspecting outcomes. Preprocessing and training
expand by whole date, using only versions settled before the decision.

Use only completed `run` receipts with at least two signal dates. Real
comparisons require a separately designated training panel with reviewed
`as_of` evidence, `purpose: "development"` on the dataset and stable
`instrument` and `issuer` identifiers per row. Exclude all previous test
companies and reserved periods. A ticker or current list of companies cannot
establish historical membership. Reconstructions, reservations, claimed
holdouts and shadow receipts are not new development evidence. Check
membership, exact-session closes, nontrading days, corporate actions and
historical filing versions independently before relying on real comparisons.
The command does not acquire or certify that data.

For a real run set `RESEARCH_FORECAST_CLAIMS` to the private, complete
SQLite trial ledger (`trials.year`, `issuers.cik`, `issuers.ticker`).
It is opened read-only. Use a consistent SEC CIK string for each issuer.
The preflight rejects previously tested issuers and tickers, spent target
years and the protocol's excluded 2021–26 targets. Earlier training dates
are not evaluation dates. A declared identity break between the signal
and target excludes that outcome from scoring and subsequent fits.
This preflight neither attests to ledger completeness nor reserves new data.

### Reading the comparison

- The opt-in v2 manifest preserves the standard v1 service and saved receipts.
  For starting price S, blend B and volatility multiplier D, `incumbent` clips
  B×D to 65–135% of S. `half` clips B×(1+D)/2. `after_cap` averages B and
  the clipped incumbent. `protected` clips S/2+D×(B−S/2). A missing blend
  withholds the alternatives. `omit_*` keeps half unchanged and assigns
  one quarter to each remaining component. All still require the full blend.
- `comparison` and `blocks` give matched price errors as fractions, rise/fall
  recall, same-date ordering with half credit for ties, equal-budget hits and
  concentration. `discount_reversals` counts strict rank changes before
  clipping. `cross_group` isolates pairs across volatility groups, while
  `rounded_ordering` repeats the comparison at ten decimal places.
  `interval` reports coverage, lower and upper misses, width relative
  to the starting price and the `score` defined under `ranges`.
  `omissions` gives each removal's loss minus the incumbent's
  and the number of differences erased by clipping. A positive
  `floor_contribution` favors `half`. The window
  controls compare four mature dates with expanding history. Feedback uses
  half the signed error from exactly two issuances earlier; both feedback
  controls default to zero adjustment when that lag is missing.
- `transfer` compares learned interpolation weights with fixed and expanding
  volatility medians. Mark all rows of additional training issuers with
  `extension: true` for a comparison against the original panel on common
  dates, holding the base forecasts fixed. These issuers train but never
  score. An issuer cannot switch roles across dates or share classes.
  The first four settled prediction
  dates define the anchor. The latest four dates' volatility mix is a proxy
  for the target mix. Require at least four mature dates and four effective
  issuers before weight capping. If the group was unstable before the
  latest four dates, require more effective issuers than that earlier group.
  Within each group, split earlier settled
  dates in half. Require overlapping interquartile ranges for both gross
  returns and fixed-reference minus blend percentage losses. This is a
  conservative development heuristic, not proof of stability. The group
  results also show realized quartiles and weighted versus incumbent error.
  Unsupported rows retain the incumbent
  and are also compared with an unchanged-price fallback. `validation` shows
  the mean absolute miss when using past losses to estimate later MAPE.
- `ranges` compares today's shared 80% range (`blend`) with `scaled` on the
  same rows. `scaled` keeps the blend's price and sizes the range by each
  stock's own volatility: past misses are divided by
  volatility^0.75 × √(sessions / 252), then multiplied back for the new stock.
  A stock with no volatility reading, or one below 0.001, is withheld. `score`
  is the width plus ten times any miss, over the starting price; lower is
  better. `by_date` and `uncertainty` give the gain per date, counting each date
  equally. A positive gain favors `scaled`. `sensitivity` removes one issuer or
  date at a time. Single-issuer dates stay visible here because these are price
  ranges, which `--details` already lists, not probabilities. A private check on
  real prices found more even coverage but missed the bar set beforehand, so
  `scaled` remains an unproven candidate. Its rise probability is not compared
  here.
- `scenarios` compares an equal-date pool, volatility quartiles and a seeded
  quantile forest. Ordinary and inverse-weighted medians change only the
  price decision. The original probabilities score the full distribution
  (CRPS), rises and losses of at least half (Brier). `probability` separately
  compares monotone rise curves with settled training frequency and reports
  bounds on possible completions. These are not confidence intervals.
  `attribution` separates the change from the median rule and the change
  from the distribution in both orders. Positive values mean lower loss.
  A distribution win requires lower CRPS in both periods. Downside verdicts
  require events on at least two dates and at least one non-event per period.
- `decision` is a development screen. It checks both periods separately;
  no period with missing dates can establish improvement. `null` means
  insufficient evidence. Each removal must reduce MAPE without increasing
  return error. The midpoint and feedback must meet this test against both
  controls with identical coverage. Gains for these changes must also
  survive removing any one issuer or date. Unchanged fallback must reduce both
  errors on unsupported rows. `scaled_range` needs a lower score in both
  periods, by forecast and by date, that survives removing any one issuer or
  date, and coverage no further from 80% in any volatility group. No result
  authorizes activation or a trade.

Before proposing replacement, freeze a candidate and compare on two unused
years, each with 100 distinct new issuers, four dates, at least 380/400
identical matches, at least 10% relative MAPE improvement over the matched
blend, no loss to unchanged and lower MAPE than the incumbent. Require
median absolute percentage and mean absolute return errors no worse than
unchanged for general price accuracy. [Owner approval](adr/0001-owner-approved-improvements.md)
remains separate.

### Monitoring quarterly evidence

Run `python -m research.forecast monitor` against the same local journal
after each new completed development run or on a local schedule. Use
`python -m research.forecast --db PATH monitor` for another journal.
`--practice` checks fictional receipts only. Real checks require reviewed
development receipts; the monitor never registers or resolves forecasts.
It selects the most recent eligible signal date, then the latest completion.
Supply a new completed run when new settlements arrive: snapshots do not
update in place. A timer cannot collect or approve evidence.

Read the JSON status, not just the exit code. `no_evidence` means no
eligible run; `pending` means outcomes remain open. Investigate missing
evidence, an overdue quarter, higher half-penalty MAPE than the incumbent
on the latest scored date, or a positive lower bound on excess raw Brier
loss versus the recorded rise frequency. These are review flags, not
statistical significance tests or release decisions.

## Other confirmed actions

These use the same `preview` and `confirm` operations. Only `run` and
`review` can be initiated by a browser; file intake and experiment locks
are operator decisions.

- `review`: `parent_id`, `symbol`, `cut` and `mode` (`none`, `local`,
  `copilot`). Check all [permitted requests](forecast-review.md) first.
  Only scoped derived context may leave the machine. Never send real
  evidence without the right to do so. No numerical result can be changed.
  In `catalog`, `status` describes the receipt. A completed review receipt
  also gives the review outcome in `review_status`, which can be `failed`
  even when the receipt is `completed`.
- `reserve`: supply `dataset_id` and the sorted, contiguous terminal
  `cuts` before tuning. The model manifest and snapshot are locked with the dates.
  The previous signal's target often falls inside the holdout. A development
  run exposing that target blocks the reservation, and vice versa, even
  under another dataset name. An interrupted reservation can be replaced
  after recovery. Starting the evaluation consumes it even if the fit fails.
  `holdout` uses the identical selection and `parent_id` of the reservation.
  Research reconstructions cannot be reserved. Treat the separate journal as
  a local safeguard, not independent proof against an administrator.
- `reject`: supply the run selection and a non-sensitive `reason` to
  record a rejected variant. No forecast is produced.
- `shadow`: `dataset_id` and one signal in `cuts`. Requires an eligible
  reviewed as-of dataset, registration from the cutoff until strictly before
  the next session's open, and no target data in the journal. A simulated
  test clock never creates forward evidence. At least one member needs
  a pending forecast. Until group resolution, a separate run cannot reveal
  that cohort's scores by reopening the period through another dataset.
- `intake`: `parent_id` of a shadow and `observations` for one or more
  pending issuers after the target close. Submit each once by 22:00 UTC
  on the second trading day after the target. Never use a preview as proof
  of receipt. `resolve` confirms the entire group with the same parent
  and the remaining `observations` (or `[]` when already supplied).
  Missing observations expire after the deadline; timely intake is retained.
  `correct` uses the original resolution ID as `parent_id`, a `reason`
  and a new set of observations for the resolved members. The original
  remains available and the correction is not a second trial.

For each settlement supply `symbol`, target `session`, `basis: "as_traded"`,
`close` in positive USD, `action` (`none`, `split`, or unresolved action),
`split` (one or the cumulative new/old ratio), `available_at` in UTC
and a `source` ID. Unresolved actions abstain. For forward intake, resolution
and correction, include the registered `instrument` (the symbol when the
registration has no separate instrument), `version`, `locator` and the true
flags `reviewed`, `use` and `retain`. Set `sha256` to
`research.studies.fingerprint(quote)` on the complete quote **before** adding
`sha256`. Recompute it for a correction. This checks the submitted terms,
including the split ratio, not the publisher's authenticity. Unbound forward
quotes do not qualify. There is no background scheduler or automatic registration.

After verification, **Source evidence** shows the scored actual in starting
share units, the session, availability and source ID from the resolution or
earlier intake. A $55 close after a 2-for-1 split appears as $110. The report
shows a locator only when `reviewed`, `use` and `retain` are true. Use
display-safe IDs and locators. Corrections cite their own observations.
Reports omit raw settlement inputs and correction notes. If a saved
settlement fails validation, opening or replaying the report returns HTTP 409.

## Compare a saved reconstruction in VectorBT

VectorBT is an optional local comparison, separate from the M10 simulator.
Use a trusted, separate Python 3.12 environment with `vectorbt==1.2.2`.
Set `RESEARCH_VECTORBT_PYTHON` to its absolute Python executable. Run the
following from the **main** project environment. Substitute a completed
historical run ID and symbols from its frozen Yahoo export. The symbols
below are fictional.

```powershell
python -m research.forecast --db $db vectorbt $runId --quotes $yahooDir --symbols ALFA BRAVO --benchmark INDEX
python -m research.forecast --db $db trials $runId
python -m research.forecast --db $db read $trialId
```

Each `vectorbt` invocation with a verified parent reserves one trial ID
before checking the basket or quotes. `trials` lists rejected inputs and
failed executions as well as completed comparisons. It also marks an
abandoned validation interrupted once its writer has stopped. The journal
omits quote paths, invalid symbol strings and raw errors. A retry gets a
new ID. Use `interrupt` for an execution only after its writer stops.
Reopen the **parent** URL in
Forecast Lab for the basket chart, strategy comparison, quarter-by-quarter
error and returns. Below it the existing model and stock pickers cover the
full forecast panel. Opening a record never starts the worker. Back up the
journal with its `forecast/<database-stem>/strategies/` snapshots.

Only consecutive, completed pilot reconstruction quarters with every
requested prediction and exact signal and target prices qualify. Raw chart
bytes must match the dataset receipts. The worker receives only prices,
dates, symbols, trading assumptions and binary positions. Offline replay
of v1 and v2 receipts rebuilds eligibility, positions, trading sessions,
quarter starts and costs from the parent forecast and the rules below.
It checks every stored price for validity and matches target closes and
in-window signal closes to the parent. The first signal predates the
execution snapshot, so only the original comparison checks its close
against the raw quotes. Replay checks each fill and daily balance against
an independent ledger without reopening those quotes or refitting models.

Start with $100,000 in independent, equal cash allocations. Each quarter,
hold a stock if the forecast exceeds its signal close; otherwise hold cash.
Execute changes at the first open of the target quarter. Leave continuing
positions alone. The last mark is the final close, without liquidation.
Charge $1 per fill and 5 basis points adverse slippage. The two controls
buy the basket or the benchmark once under the same cost rules. Fractional
split-adjusted units, no dividends, interest, taxes or other trading costs.
These are price returns, not total returns. The unchanged price model is a
forecast baseline only. CAGR uses four quarters per year; maximum drawdown
includes the initial balance and all daily closing marks.

Forecast errors compare predicted and actual target closes. They cover a
longer interval than the simulated holding period because the signal precedes
the quarter by about two weeks. Do not compound overlapping forecast returns.
A fixed survivor panel and revised source histories cannot establish live
performance. No allocation, order or production change is authorized.

## How to judge the experiment

See [models](forecast-models.md), [metrics](forecast-metrics.md),
[source coverage](forecast-source-coverage.md), [dependency decisions](forecast-dependencies.md)
and the [approved design](superpowers/specs/2026-12-19-forecast-lab-design.md).
The software may correctly conclude that no candidate beats an unchanged
price. Even a promising challenger requires new evidence and a separate
[owner decision](adr/0001-owner-approved-improvements.md).
