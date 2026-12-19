# Forecast Lab: next-quarter prices and evidence of improvement

**Status:** Owner approved M12–M17 for implementation, December 19, 2026.
Approval covers local development and isolated tests only.

Read the [architecture](2026-12-18-investment-research-design.md), [roadmap](../../roadmap.md),
[outcome rules](../../outcomes.md), [market evidence contract](../../market.md)
and [owner decision](../../adr/0001-owner-approved-improvements.md).

## Purpose

One investor wants to see a next-quarter estimate, how far it could miss,
what supports or contradicts it and whether it improved on a simple baseline.
Detect upward bias and missed declines explicitly. The desk currently
*records* forecasts; it does not implement
the model that generated those private estimates.

Bring reproducible modeling and evaluation into the desk. Preserve the old
predictions and their assumptions. A working experiment that loses to an
unchanged price must say so. Neither a successful build nor a better score
means a model should be activated or money invested.

## Approaches

1. Extend the standalone analysis. Quick to test, but its private paths,
   after-the-fact selection and separate reports do not provide a reusable
   forecasting workflow.
2. Ask an agent ensemble to set prices. Flexible with prose, but harder to
   reproduce, vulnerable to remembered results and difficult to score fairly.
3. **Recommended: a numerical Forecast Lab with independent evidence review.**
   Use the existing Python service, SQLite journal and Next.js desk. Freeze
   dated inputs, compare models, and let bullish and bearish reviewers test
   the evidence separately. This requires more work on data and evaluation,
   but makes errors and the contribution of each change inspectable.

This is one project, M12–M17 below. Existing M01–M11 behavior and saved links
remain intact. Neither the private script nor its installed environment is a
runtime dependency. Python 3.12 remains the target. Pin and test numerical
dependencies separately if necessary so existing local workflows still run.

## M12 · Reproduce the current forecasts

- Offer a deterministic fictional rehearsal and an opt-in private import.
  Import the existing local market histories, filing facts, source receipts,
  issuer mapping and review information, without importing Python programs,
  executing supplied content or rewriting earlier reports. Preserve original
  bytes locally when permitted. A dataset version identifies the evidence,
  membership, exclusions, calendar, feature policy and share basis.
- Preserve the original four controls: unchanged starting close, technical
  ridge, SEC ridge and combined ridge. The pilot technical set is 63-session
  momentum, distance to the 200-close average, momentum from the first to the
  231st subsequent observation in a 252-close window, annualized volatility
  of 63 log returns and simple 14-change RSI. Financial inputs are year-on-year
  revenue growth, net margin, equity/assets, annualized net income/assets,
  annualized cash from operations/assets and cash/assets. Preserve the pilot
  window, scale, missing flags, clipping, intercept and penalty in a versioned
  compatibility model. Corrections belong to new candidates, never that model.
- The inventoried local `forecast.py` and `replay_year.py` from the pilot
  are read-only references. Pin their source digests in the private acceptance
  manifest along with the original raw input and result digests. Their
  compatibility rules include 252 valid closes within 256 observations,
  at least two usable ratios, a 450-day period-age limit, pre-cutoff filings
  and explicit identity-break exclusions. Aggregate eligible quarterly
  observations starting in 2016. In each expanding training window, use the
  training medians for imputation, clip features at the 2.5th and 97.5th
  training percentiles, standardize and append missing flags. Clip simple
  price returns to ±65% for fitting. Use a ridge penalty of 0.08 times
  training count, unpenalized intercept and ±35% prediction cap. Never clip
  observed evaluation returns. Preserve the pilot's observation-date
  fallbacks only in labeled compatibility research.
- Make predictions after the final exchange close on or before the 18th of
  March, June, September or December. Target the final scheduled session of
  the following calendar quarter. Fix these dates before inspecting any
  symbol. Include the 2027 exchange calendar, verified against the exchange's
  published [schedule](https://www.nyse.com/markets/hours-calendars), with
  early closes, exceptional closures and refusal beyond verified coverage.
- Predict the USD closing price on a consistent split-adjusted share basis,
  excluding dividends. Show the basis. For a new forward observation fix the
  starting units, translate the eventual close for verified intervening splits,
  and abstain on an unresolved split, spin-off, merger or identity break.
  Never infer a tradable open or investment profit from this estimate.
- Compare fresh compatibility output against the archived four-quarter
  predictions and the pending March 2027 estimates in a separate acceptance
  process. Compare every eligible symbol/date and exclusion, not just totals.
  Record differences to the cent. Explicitly separate any corrected selection
  rules from legacy parity. Frozen outputs are test oracles, never features.
  The private acceptance manifest pins the exact original counts, exclusions
  and reasons for the four target quarters and pending estimates. Identify
  exclusions from the frozen oracle, not ticker conditions in production
  code. Require matching eligibility and less than half a cent difference
  on each control, starting and actual price. Block unexplained differences.

## M13 · Add signals with dated evidence

Every observation needs a stable instrument or series ID, value and unit,
period, source and locator, version, observed availability, retrieval,
rights and digest. Use an explicit UTC cutoff, revision chain and freshness
policy per family. A release after the cutoff cannot change an earlier row.
Date-only filings are usable from the following day in historical research;
never manufacture exact availability. Store source references for derived
features, missing reasons, applicable units and the lag used.

| Family | Work and minimum evidence |
| --- | --- |
| Fundamentals | Add earnings surprises against consensus recorded before the release, valuation multiples using contemporaneous price and compatible reported earnings, comparable cash-flow trends, and guidance revisions against prior guidance for the same period and basis. Flag missing consensus, invalid ratios, sector-specific tags and incomparable periods. |
| Technical | Add sector-relative strength using dated sector membership, benchmark-relative momentum, changes in realized volatility, drawdown and trend reversals. Adjust for splits exactly once. No substitution of adjacent prices for a required endpoint. |
| Macro | Use rate levels and changes, inflation releases and credit spreads; retain publication and revision times. Require the eligible vintage, not today's revised series labeled with an earlier observation date. |
| Text and events | Ingest dated, permitted news, earnings transcripts and changes to comparable filing risk sections. Deduplicate repeated coverage. Record sentiment method, score, source IDs, novelty and contradictory evidence. Distinguish an unavailable feed from a neutral observation. |

Provide documented, validated local import paths for **each** family, including
as-published economic vintages and consensus snapshots. Use permitted public
or owner-authorized providers where available. Freeze versions before running;
the browser never supplies file paths, code, credentials or provider URLs.
Report actual coverage and test both eligible and refused inputs per family.
A fictional test demonstrates mechanics, not real data access. No new paid
service, entitlement acceptance, cloud resources or public data redistribution.

Real historical acceptance requires the existing price, SEC and benchmark
evidence. Exercise the new technical and accounting features on these inputs
and the text path on dated filings. Attempt each additional source within
existing permissions. For a missing or unentitled source prove its importer
and calculation with a dated fictional input, record the specific gap and
exclude the unsupported feature from real estimates. This tests software
only; provider coverage and the real-signal comparison remain unverified
until an eligible export is supplied. Never infer historical consensus from
today's estimates, or reuse a current transcript for an earlier signal.

Separate three uses of evidence:

- **Reconstruction:** fixed current watchlist, potentially revised prices or
  unverified historical availability. Clearly label survivorship and missing
  vintages. Keep this analysis in an isolated research dataset, outside the
  M06 as-of catalog, verified valuation and forward ledger.
- **As-of research:** reviewed rights, source vintages and dated membership
  including exits. Enforce the existing availability and integrity gates.
  Never turn an inspected period into an unseen test by changing its name.
- **Forward shadow:** log an immutable prediction at real server receipt time,
  before the outcome and before any target evidence has been ingested. Only
  this cohort can establish prospective behavior. Fictional and clock-shifted
  rehearsals stay separate.

For forward shadow use an after-close UTC cutoff at 22:00 on the signal
session. A qualifying registration must occur at or after this cutoff but
strictly before 09:30 New York time on the next verified session. Require
eligible as-of evidence through the cutoff. Late runs remain research only;
a prior local report cannot be promoted retrospectively. Lock the evidence
intake deadline at 22:00 UTC on the second session after the target close.
Missing on-time intake expires the record. The owner must confirm the whole
eligible cohort; no individual score is visible before that confirmation.

## M14 · Competing models and uncertainty

Run the four controls alongside a gradient-boosted tree, a time-series
model and a conservative combination. Include a training-only correction
for systematic directional bias and test it separately. A suggested first
time-series model is a regularized autoregression of lagged returns; a
constant or moving average alone does not count. Evaluate each added feature
family alone and in combination with an expanded-feature ridge on identical
eligible cases. Record model
identity, exact parameters, data and library versions, training interval,
seed, runtime and failures. Use a local CPU by default.

Each candidate yields a point estimate, probability of an increase and
bear/base/bull prices (10th/50th/90th percentiles). Calibrate only with
previously settled out-of-sample predictions. Label the calibration sample
and any pooled estimate. Withhold unsupported outputs individually, including
when calibration is sparse. Require positive ordered prices and probabilities
in [0, 1]. Show observed interval coverage and width; do not present the
middle range as a guarantee. Report the point forecast's sign and the
probability-based classification separately if they disagree.

## M15 · Independent bullish and bearish review

Give two reviewers the same immutable, cutoff-filtered evidence and different
questions. Seal their first assessments before a targeted challenge and
reply. Show referenced factors, opposing evidence, missing observations,
what would change each view and unresolved dissent. Keep an explicit
no-review comparison and matched single, sealed and challenged assessments.
A local rules-based check works offline and is labeled
as such. Offer a real opt-in Copilot path using the existing fixed adapter,
outbound preview, scoped evidence IDs and explicit confirmation. Enforce
the existing ceiling of eight calls, two peer rounds, two repairs and
90 seconds per review. Never transmit credentials, private notes, holdings
or unapproved documents. Treat source text as data, never instructions.

Reviewers cannot change prices, score labels, eligibility or allocations.
Measure review quality (unsupported claims, missed contradictory evidence,
abstentions, disagreement, time, tokens and cost) separately. Unavailable
cost stays unknown. An LLM's knowledge of later events makes retrospective
reviews unsuitable as proof of forecast accuracy. Preserve failed reviews,
and make replay independent of network access.

Use a frozen rubric with independently authored expected supporting and
contradictory evidence IDs for fictional grading cases. Validate references
and their eligibility deterministically. On real evidence distinguish
mechanical checks from semantic assessment; unannotated claims and omissions
stay ungraded until a separate human review, never inferred from subsequent
price performance or reviewer agreement.

## M16 · Evaluation and learning

Freeze the eligible universe, target, feature and model versions, training
policy, comparison rules and exclusions in an append-only experiment record
before fitting. Walk forward by whole dates across all issuers. Admit a
training outcome only after its horizon and its availability precede the
signal. Fit all transforms, imputers, tuning, probability calibration and
combination weights inside prior windows. Purge overlaps across fold
boundaries. Never select a row by the eventual availability of a good
outcome. Separate the prediction phase from the outcome join.

For each model and period report attempted, scored, missing, pending,
failed, expired and abstained counts with reasons. Compare on matched
symbol/date pairs and show per-model coverage too. The full watchlist and
the common-case comparison must both be inspectable. Report:

- Signed dollar error = forecast minus actual, absolute dollar error, mean
  and median absolute percentage error with **actual close** as denominator,
  and return error normalized by **starting close** under a separate label.
- Direction accuracy, predicted versus observed upward frequency, confusion
  counts, rising and falling recall, balanced accuracy, within-10% rate,
  downside error, Brier score, reliability by probability band and interval
  coverage. Exact flat moves form a separate class; never credit an unchanged
  forecast with a directional call. Show null for an absent denominator.
- Matched gains and losses versus unchanged and the previous combined model,
  by date and market condition. Report uncertainty by date blocks, or
  insufficient independent periods. Never count simultaneous names as
  independent time trials. Keep the proposed targets (mean absolute percentage
  error relative to actual price below 15%,
  direction above 60%, within 10% above 55%) as visible hypotheses, not
  shipping requirements. Do not optimize against the already examined year.

Use a predeclared, untouched chronological holdout separate from development,
reserved before feature selection, tuning or calibration. Lock the candidate
before access and consume the holdout atomically. Log failed,
interrupted and rejected variants. Prevent repeat claims through dataset
aliases, changes of model name, retries or concurrency. If no truly unseen
history is available, say so. Demonstrate isolation with fictional data and
leave actual future tests pending. Lock shadow submissions separately from
simulations, resolve an entire eligible cohort together at a fixed deadline
and preserve original scores through corrections. Do not overwrite or silently
reinterpret M09's open-to-close outcomes as price-forecast errors.

Attribute misses to missing/incorrect evidence, timing, model or review
limitations, execution or unresolved causes. Preserve linked regression
examples and propose versioned candidates for independent evaluation. A
release requires separate exact owner approval under ADR 0001. No automatic
activation, risk policy changes, brokerage access or orders.

## M17 · Delivery and acceptance

Add a Forecast Lab workspace beside Outcomes and Learning. Support a local
CLI and the same service through FastAPI. Select a dataset/version and
cutoff, see a preview of inputs, gaps, cost and permitted outbound content,
confirm a run, inspect progress, and reopen it by URL. Show a searchable
stock list, model and quarter filters, price bands, actual versus predicted
chart, signed misses, downside breakdown, model comparison and source links.
Keep historical, simulated, pending and forward results visibly distinct.
Expose learning summaries and links back to the relevant evidence.

Use the journal's versioning, digest and idempotency conventions. Do not fit
models or call providers while opening a receipt. Verify saved evidence,
model identity and reproducible calculations offline. A separate explicit
reproduction command can refit and compare. Reject stale previews, changed
payloads reusing an ID, lost lineage and tampered evidence. Preserve partial
and failed runs with a safe retry path. Clear stale results when the selection
changes or verification fails. Preserve existing keyboard and mobile flows.

### Dependency review

Evaluate named tools **individually** against the [roadmap gates](../../roadmap.md).
Record the control, incremental benefit, cost, limitations and adopt/defer
decision. OpenBB can cross-check technical series and provide permitted
inputs; EdgarTools can extract comparable filing passages. Compare LangGraph
with the native review protocol, vectorbt with the hand-checked simulation
where applicable, and DuckDB/Parquet with the existing storage path for
larger workloads. Workflow, storage and simulation tools are not predictive
models. Neither the original diagram nor repository popularity establishes
an improvement. Record unidentified candidates as unevaluated, not tested.

### Evidence for the owner

1. Fresh installs, test-first numerical and API cases, complete Python suite,
   production web build, TypeScript and Playwright, plus desktop and narrow
   keyboard walkthroughs. Use fictional data in tracked examples and public
   tests. Test leakage by changing future prices, filings, macro revisions
   and later text while requiring earlier predictions to remain unchanged.
2. Opt-in private replay of the existing ten-year research inputs, matched
   four-quarter comparisons and new March 2027 candidate estimates alongside
   preserved originals. Verify the expected missing case explicitly and
   reconcile every eligible baseline and actual independently. Include
   source coverage, reduction or persistence of upward bias, measured results
   by model and any failed data/provider checks. Keep real results local.
3. Independent specification and standards review, regression fixes and a
   dated acceptance record. Reproduce interruption, duplicate submission,
   tampering, consumed holdouts, insufficient evidence and offline replay.
   Separate verified software behavior from unproven investment performance.

**Builder choices:** module boundaries, job storage, operator commands,
feature formulas beyond the frozen compatibility model, calibration sample
floors, reproducibility tolerances and libraries. Specify them in the
implementation plan before testing. Keep methodology versioned and auditable.
