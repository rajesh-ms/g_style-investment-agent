# Monthly stock selection and paper evaluation

**Status:** Approved December 19, 2026 for autonomous local implementation
through M23. M18 repaired the [Forecast Lab contracts](2026-12-19-forecast-lab-design.md).

## Purpose and boundaries

Can one investor pick a portfolio whose return after costs improves on both
a simpler rule and an equally weighted portfolio of eligible stocks? Keep
this question separate from predicting a single stock's next-quarter price.
The monthly study explicitly tests the ranking protocol from the local
stock-prediction/backtesting analysis. Its example settings below are
proposed defaults, not observed results.

Preserve prior studies and URLs. No change to active research, owner policy,
trading authority, or brokerage connections. No automatic orders, model
activation, paid subscriptions or publication of private observations.
[ADR 0001](../../adr/0001-owner-approved-improvements.md) still applies.
An unsuccessful test is a valid result. Never substitute a fictional test,
revised series or retrospectively selected list for live evidence.

## Approaches

Changing the existing single-winner simulator would break its cash and
execution assumptions. Reusing the quarterly VectorBT trades would preserve
its independent cash allocations and price-only target. Instead, add a
separate monthly experiment to the existing Python research service, CLI,
SQLite journal and Next.js desk. Share session dates, evidence conventions,
numerical tools and immutable record identifiers. Make ranking, execution
and evaluation independently replayable. Keep the optional VectorBT adapter
for the comparisons it already supports.

## M19 · What could have been selected?

At 18:00 America/New_York on the last exchange session each month, build
an immutable snapshot. Use verified exchange sessions including early
closes and refuse unsupported calendar dates. Ingest reviewed, versioned
local exports with retention rights, source locators, raw digests, effective
dates, publication and retrieval times. Both availability and retrieval
must be within the cutoff. Revisions are linked observations. Use permanent
security and issuer IDs, effective-dated links, listings, classifications,
share classes, exits, actions and recoveries. Record dataset coverage
including inactive names. A current symbol list cannot establish it.
Preserve delisted, acquired and bankrupt selections in the ledger.

Screen then-listed U.S. exchange common stocks with as-traded close >= $5
and complete windows. Select the most liquid eligible class per issuer,
then the 500 highest trailing 60-session median daily dollar volumes
(as-traded close times volume); break ties by ascending permanent ID.
Keep inclusion and exclusion reasons, input times, versions and membership
counts. No future outcome or subsequent absence can affect inclusion.
If not enough qualify, withhold that month's full-scale result. A smaller
practice or reconstruction universe must be labeled and separately pinned.
Do not infer missing terminal payouts; report exposed weight and bracket
uncertain recovery with predeclared bounds. No verdict if bounds change it.

## M20 · Which stocks rank highest?

For entry month m use compound total returns for m−12 through m−2, total
return in m−1, sample standard deviation of 60 daily total returns and
the liquidity measure above. Transform to within-date percentiles in [0,1]
using average ranks for ties. Separate outcome storage: gross stock total
return from next session open to next rebalance open minus the mean gross
return of that exact original cohort. Include distributions and corporate
actions once. No training, tuning or validation using a cohort until all
original outcomes and the mean are available by decision time. Withhold
incomplete cohorts, never shrink them. Retain every score before joining
outcomes. Rank high to low, breaking ties by permanent ID.

Compare momentum alone, ridge (mean squared loss plus penalties 0.001,
0.01 or 0.1; intercept unpenalized), and deterministic squared-error
boosting (depth 2 or 3, 50 or 150 trees, learning rate 0.05). Both fits
use the same four inputs, with each completed month weighted equally.
Freeze all remaining settings. Expanding monthly refits use only mature
cohorts. Split by decision month into initial fit, validation, development
and locked evaluation. Predeclare calendar bounds before running; the
report's example years already inspected are development-only. Select
settings by mean validation net excess over equal weight, then select the
leader and strongest simpler comparator on development; ties favor the
simpler model. If momentum wins, advance neither fitted model.

## M21 · What could the account actually do?

Start each contest with $100,000 cash per account. Target equal weights
in the top 50, with an equal-weight 500 control on the same dates and
terms. Show a broad investable total-return index separately for context.
No borrowing, shorting or interest. Keep a shared cash ledger per account.
Reconcile one control and one momentum rebalance by hand before fitted
models are compared. Carry holdings and trade only the difference from
target. Size whole shares at the prior known close adjusted for overnight
actions, cap each order at 0.1% of trailing median daily dollar volume
and cap buys at 101% of that close. Reserve maximum modeled fees before
allocating cash pro rata and rounding down. Never fund opening buys from
simultaneous sales. Retry only cash-deferred buys once at the following
session after proceeds become available; cancel other unfilled amounts.

Process splits, cash entitlements, merger proceeds and delisting payouts
once. Record partial fills, halts, limits, rejected orders, delay, cash,
fees, spread and impact relative to the ideal opening auction. Never
double-count modeled slippage. Use explicit fill and cost assumptions
($1 per fill and 5 bp adverse slippage as the initial scenario), label
estimates where auction evidence is absent, and stress the assumptions.
No fee on zero trades. Mark holdings daily; reconcile cash plus holdings
independently. Use the next rebalance open for the terminal mark and model
liquidation with identical costs and fill constraints for all accounts.
Disclose any unliquidated exposure and withhold incomplete comparisons.

## M22 · Did the more complex rule help?

Save gross and net return, traded and unfilled notional, turnover, cash,
costs, exposures, daily drawdown and recovery, growth, annualized volatility,
Sharpe (zero cash rate), beta, sector and contributor concentration, worst
months and calendar-year results. Report monthly Spearman correlations
(mean, dispersion, positive fraction), decile returns, top-50 returns and
coverage; unavailable metrics are not zero. Include a value-weight diagnostic
only with dated capitalization evidence. Save all settings, rejected and
failed attempts, selections and evidence in an append-only trial history.
Freeze the rule and paired comparator before consuming locked dates once,
across aliases, retries and concurrent callers, even if the trial fails.

Use paired monthly net differences, 10,000 deterministic resamples of
consecutive 3-, 6- and 12-month blocks with replacement, truncated to sample
length; report 2.5th and 97.5th percentiles. Report insufficient evidence
where no meaningful interval exists. Stress doubled costs, one-session
delays, the most liquid half, shifted starts and removing the best month.
Group by trailing 12-month broad-index total return known at the cutoff
(positive vs nonpositive). On development only, repeatedly shuffle training
labels within dates, rerun fitted selection against real outcomes and
unchanged momentum, and flag persistent advantage for investigation.

Apply the first matching decision: invalidate for leakage, irreconcilable
cash, impossible fills or material unresolved payouts; reject for mean
improvement <= 5 bp, nonpositive mean net excess over equal weight, or
extra drawdown > 5 percentage points. Inconclusive if any lower bound is
missing or <= 5 bp, a regime is empty or nonpositive, or a preset cost or
delay stress fails to improve. Otherwise advance to paper observation only.
No post-hoc substitution of a stress variant or winner.

## M23 · Can the result be observed prospectively?

Provide a local operator workflow and saved, read-only desk reports for
universe, monthly rankings, account paths, evidence, trial history and
verdict. Keep fictional rehearsals, historical reconstruction, locked
research and prospective paper records visibly separate. Bind a real
registration to the frozen policy, approved observations, previous account,
scores, intended orders and server receipt time after the cutoff and before
the opening auction. Disallow prior exposure to execution data, duplicate
months, backdating and simulated clocks in the real ledger. Register the
predeclared controls separately from promotion of any fitted candidate.
Record observed auction evidence, simulated fills, misses, costs and
outcomes only as they arrive. Resolve the complete group, retain pending
or unresolved exposures, and link corrections without overwriting originals.
Reproduce from the journal without model or network calls.

## Boundary decisions after builder review

- Require verifiable contemporaneous capture, including the original
  retrieval instant, for historical as-of eligibility. A subsequently
  purchased or downloaded history with only publication dates is a
  reconstruction. Keep original capture time and local import time separate.
  Previously inspected periods cannot become a fresh evaluation.
- At each selection cutoff, omit the entire trailing cohort from selection
  if its next opening price or any outcome is still pending. Do not expose
  later performance from that cohort until selection is locked. Allow
  subsequent model refits to use completed cohorts only under the frozen
  rule. Start each new contest in cash and charge opening costs.
- If a full roster cannot be built, leave existing holdings in place,
  continue action and valuation accounting and mark the contest incomplete.
  Never skip that month, splice across the gap or declare an improvement.
  Restart with a new study if continuity cannot be recovered.
- Run recovery scenarios for the affected account and its comparators.
  Any change of verdict invalidates the test. Agreement permits a bounded
  diagnostic only; do not invent training labels or advance while an
  original constituent's outcome is unresolved.
- Apply 5 bp, confidence bounds, extra drawdown, regime and stress checks
  to the paired **simpler** comparator. Equal weight separately requires
  positive mean net excess. Momentum must also be compared with equal
  weight; it does not win by default.
- A prior monthly label can still be pending at the next registration.
  Carry the actual paper holdings and cash through the last close if fully
  reconciled. Freeze the new intent before the shared exit/entry auction;
  exclude the pending label. A missed registration or missing indispensable
  execution evidence breaks continuity; retain the incomplete account,
  disallow backfills, and require a new study for any fresh start.

## Acceptance and external evidence

Use fictional fixtures for tracked tests, including a 500-name universe,
multi-month rebalance, tied classes, disappearing names, amendments,
unfunded buys, splits, dividends, cost reversal, incomplete cohorts and
time boundaries. Verify through dataset intake, ranking, ledger, locked
evaluation, paper registration/settlement, CLI and browser replay. Preserve
the existing private five-year study; report any differences in a new run.
Keep real exports outside Git. Record actual source coverage and blockers
when historical constituent files or observation rights are missing.
Only fresh, genuinely observed future months qualify for forward results;
do not claim them based on a simulation.
