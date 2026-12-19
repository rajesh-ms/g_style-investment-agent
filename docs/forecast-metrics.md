# Forecast Lab scorecard (v1)

Call `research.forecast.metrics.summarize(cases)` after the outcome join, once
per frozen cohort. Supply one row per symbol and signal date, including rows
with no price or forecast. Do not pool rehearsals, historical runs and forward
observations. This scorer does not fit, fetch, resolve, or change a record.

## Reading the result

| Path | Meaning |
| --- | --- |
| `models[id]` | Full watchlist scorecard plus the boolean `promising` screen. |
| `periods[cut][id]` | Same scorecard for one ISO signal date, without the screen. |
| `conditions[cut]` | `rising`, `falling`, `flat` or `unknown` for that date. |
| `matched[id][control]` | Paired comparison against `flat` or `combined`, excluding self-comparisons. |
| `learning` | Miss counts, linked exemplars, regressions and proposals. |

Rates are fractions. Render null as unavailable, never zero. Display USD to
cents only after scoring. `errors(case, id)` returns `dollars` (point minus
actual), `percentage` (dollars divided by actual) and `return_error` (dollars
divided by starting close). All three are null for unscored rows. For a fall
from 100 to 80 with a forecast of 90 the errors are +10, +0.125 and +0.10.

`attempted` equals `scored + missing + pending + failed + expired + abstained`.
`reasons[status][reason]` counts exclusions. The case status takes precedence
over late labels. Resolved rows need positive finite starting and actual closes.
An absent model, invalid point or numerical failure is a failure. A failed
fit and its dependent arms carry `failed: true`. A null point without that
flag remains an abstention, including in older receipts. A valid point with
calibration withheld still scores. `coverage`
is scored / attempted, including pending attempts in the denominator. Model IDs
come from the union of predictions across dates. If a nonempty cohort has no
predictions at all, show the four mandatory controls; additional arm IDs
cannot be recovered from empty maps.

## Denominators

- `mean_dollars`, `mae_dollars`, `bias` (signed percentage), `mean_return_error`,
  `mape`, `median_ape` and `within10` (absolute percentage error ≤ 0.10) use
  scored rows. No clipping. `hypotheses` shows strict thresholds and nullable
  `met` results: MAPE below 15%, direction above 60%, within 10% above 55%.
- `confusion[actual][predicted]` counts `up`, `down` and `flat`.
  `predicted_up` and `observed_up` use all scored rows. `direction` uses
  actual moves only; unchanged predictions never earn directional credit.
  `balanced_accuracy` averages `up_recall` and `down_recall` only when both
  exist. On actual declines, `false_bull` is the fraction forecast to rise;
  `down_bias` and `down_mape` are signed and absolute mean percentage errors.
- `probability_n` counts scored rows with P(up) in [0,1]. The binary event is
  a strict rise, so flat is not up. `brier` averages squared probability errors.
  `probability_up` and `probability_accuracy` use P(up) > 0.5;
  `probability_disagreements` counts differences from the point's up flag.
  `reliability` lists occupied fifths of [0,1], inclusive on the left and
  including 1 in the last band: `lower`, `upper`, `count`, `mean_probability`,
  `hit_rate` (observed up frequency).
- `interval_n` counts scored rows with positive ordered bear/base/bull prices.
  `interval_coverage` includes both endpoints; `interval_width` is mean
  bull minus bear in USD. Neither implies a guarantee.

## Paired evidence

Each comparison uses only rows scored by both arms (`n`). `model` and
`control` contain the price and direction measures on those rows, and Brier
on the smaller common `probability_n` sample. `mape_gain` is mean control
absolute percentage error minus model absolute percentage error. Positive
differences are `wins`, negative differences `losses`, exact equality `ties`.
`periods[cut]` and `conditions[label]` repeat the comparison on each subset.
The market proxy is the sign of the equal-weight mean realized return across
resolved watchlist members with valid closes, fixed before model filtering.
It is descriptive, not an external benchmark or prediction input.

`uncertainty` weights each nonempty signal date once. `dates` counts these
blocks; `mean_gain` averages their MAPE gains. With at least four blocks,
`standard_error` is the sample standard deviation of block gains divided by
the square root of the block count. Otherwise it is null with `status` =
`insufficient independent periods`. Serial dependence may remain.

Only a challenger can be `promising`. It must beat unchanged on paired MAPE,
improve paired down recall versus combined, and be no worse on paired MAPE,
Brier and coverage versus combined. Coverage requires retaining every combined
point and probability observation: swaps cannot hide failures. Missing paired
evidence fails the screen. This is a descriptive flag, independent of the
hypotheses and date count, never release or trading authority (ADR 0001).

## Learning links

`counts[id][cause]` counts nonzero signed misses. Optional case metadata
`attributions[id] = {"cause":"timing","reference":"audit-7"}` belongs on the
matching **outcome** record. Use a model ID and a separate documented finding.
The experiment joins it only after predicting. Supported causes are `missing_evidence`,
`incorrect_evidence`, `timing`, `model`, `review`, `execution` and `unresolved`.
Unknown or unreferenced causes stay unresolved. No cause follows from an
error's size or sign.

`exemplars` retains the largest absolute percentage miss per model and cause
(first in input order for ties). Each has `symbol`, `cut`, `end`, `model`,
`percentage`, `cause` and `reference`. Join those identifiers to the same
run's case for prices and evidence. `regressions` retains every paired loss
with `control` and signed `mape_gain`. `proposals` lists `model`, `cause`,
`version` and `proposal` for independent investigation or evaluation only.
