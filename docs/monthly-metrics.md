# Monthly selection scorecards (M22)

`research.monthly.metrics` scores frozen rankings and execution results.
Returns, weights and drawdowns are decimal fractions. Missing evidence is
`null`; a measured zero is `0`. No function selects a replacement rule.

## Ranking evidence

`quality(ranking, members, returns, top)` joins by permanent ID. Coverage is
the fraction of original members with both a finite score and a finite gross
outcome. An empty roster has unknown coverage. Missing names, duplicate
rankings or incomplete outcomes withhold the cohort's return diagnostics.

`rho` is Spearman correlation of scores with outcomes, using average ranks
for ties. A constant series has no correlation. For selection, keep the
original ranking's tie order. `deciles` lists ten equal-weight gross returns,
best scores first: zero-based position `i` belongs to `floor(10*i/n)`.
Empty buckets and an unavailable top count give nulls. `top_return` averages
the first `top` names. `value_weight_return` requires a positive dated market
cap for every member and weights the whole cohort, not just the selections.

## Account evidence

`summary(periods, *, starting_equity=100000)` expects one chronological row
per consecutive decision month. Missing, repeated or reversed months prevent a multi-month result.
An incomplete account or missing net return withholds account statistics.
Ranking evidence remains separate: each field needs all months, including
each decile separately. Coverage is the mean monthly fraction. `mean_rho`,
`sd_rho` and `positive_fraction` use the mean, sample standard deviation
and fraction strictly above zero.

- Compound monthly net returns for `total_return`. Annualize the growth
  factor to `12 / months` for CAGR. `worst_month` is the lowest net return.
  Volatility is sample monthly deviation times √12. Zero-rate Sharpe is
  12 times the monthly mean divided by annual volatility; zero volatility
  makes Sharpe undefined. Beta uses paired monthly covariance divided by
  index variance, requiring a complete, varying index series. Match the
  account's marks: start at the first opening, then use the previous
  month-end close. End at the last close or the final liquidation open.
  Ranking diagnostics retain their separate open-to-open horizon.
- Historical contests start at $100,000. For a continuing paper month, pass
  the account's registered equity before the first session as `starting_equity`.
  It sets the initial peak and the first calendar year's return basis. A fall
  to zero counts as a 100% drawdown. If the period **starts** at zero or
  lacks a valid positive basis, account statistics are null; ranking evidence
  remains available.
- `max_drawdown` is the largest positive loss from a running peak.
  `recovery_days` counts calendar days from its first
  trough until equity first regains the peak; null if unrecovered or no loss.
  `annual` maps each observed calendar year to its last equity divided by
  the previous year's last equity, minus one. Include partial years and
  assign terminal liquidation to its actual session. Missing or unordered
  daily marks withhold these path statistics. Execution checks exchange
  session coverage and reconciliation; a sparse path alone cannot prove it.
- `sector_concentration` is the largest sector weight across the last
  closes of the periods. The final period uses the close before liquidation,
  even when the next open leaves the account entirely in cash.
  `contributor_concentration` is the largest absolute cumulative security
  P&L divided by the sum of absolute cumulative P&Ls. No attribution or a
  zero denominator gives null. Orders, turnover, cash, costs, gross returns
  and exposures remain in the original period rows.

## Locked comparison

`judge(candidate, simpler, benchmark, stresses, invalid=...)` requires the
same ordered, consecutive `cut` dates in all three accounts. No intersecting
subsets. `mean_gain` is candidate minus simpler; `mean_excess` is candidate
minus executed equal weight. Both use arithmetic means of monthly net
differences. For momentum, pass equal weight as both controls. `regimes`
groups gains by the candidate row's index regime known at the cutoff.

`intervals` has string keys `"3"`, `"6"` and `"12"`. Each value is
`[lower, upper]` or null unless at least two full blocks fit (6, 12 or
24 months respectively). For each length, use NumPy seed 22 for 10,000
resamples. Draw overlapping consecutive blocks uniformly with replacement,
without wrapping, and truncate the last draw to the original sample length.
Report the 2.5th and 97.5th percentiles of the resampled mean gains.

The first applicable decision wins:

1. `invalid`: the caller flags leakage, irreconcilable accounts, impossible
   fills or material unresolved payouts, including conflicting recovery
   scenarios. Unpaired or incomplete accounts otherwise give `inconclusive`.
2. `reject`: mean gain ≤ 0.0005, mean excess ≤ 0, or candidate drawdown
   exceeds simpler drawdown by more than 0.05. A 5-point tie is allowed.
3. `inconclusive`: missing drawdown, any missing or ≤ 0.0005 lower bound,
   unknown regime, either regime empty or its gain nonpositive, or missing
   or nonpositive paired gains under `double_cost` then `delay`. Other
   stress variants are diagnostic. Incomplete original coverage also blocks
   advancement. The caller must mark unresolved original outcomes incomplete
   even if the account reconciles.
4. `paper`: eligible only for paper observation. This grants no release
   approval or trading authority ([ADR 0001](adr/0001-owner-approved-improvements.md)).
