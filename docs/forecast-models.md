# Quarterly forecast models · version 1

`research.forecast.models.predict(train, test, history)` returns one mapping
per test row, in input order. `manifest()` returns a fresh JSON dictionary
with model IDs, parameters and Python/NumPy versions. The experiment records
the dataset, eligible windows, failures and timing separately. No model uses
random sampling, a saved executable model or a network service.

## Inputs and timing

Pass eligible, split-consistent rows with `symbol`, ISO days `cut` and `end`,
positive USD `price` and a flat `features` mapping of finite numbers or nulls.
Only training rows carry `y`, a simple return (`0.10` means 10%). Test rows
contain no outcomes. Pass unique, settled out-of-sample cases from earlier
forecasts as `history`, with `end`, `actual` and `predictions` keyed by ID.
If present, `status` must be `resolved` for a case to contribute.

The caller owns vintage, identity, eligibility and holdout checks. The model
also requires `end < cut` and any supplied UTC `available_at` strictly before
22:00 UTC on signal day. Unknown availability is for reconstruction only.
Each cut gets its own training window. No test row determines feature
selection, transforms, weights, tree splits or calibration.

The experiment scores each target once. Its inclusive UTC `through` day
limits both target sessions and known outcome availability. Without it,
coverage extends to the latest signal, target supplied or outcome intake.
An absent target beyond coverage is pending; one already due is missing.
A reconstruction with unknown outcome timing uses the target session, not
the date someone imported the archive.

For reviewed `as_of` closes, follow the supplied outcome's `supersedes`
chain. Scoring uses the last revision in coverage (`outcome_source` names
the receipt if it differs from the supplied one). Its later revisions'
notes do not carry back. Each fit and its calibration use only the last
revision whose entire chain was retrieved strictly before that cut's
22:00 UTC deadline. A null revision withdraws the close. Holdouts freeze
that boundary at the first selected cut.

## Window counts

The existing `windows` fields `training`, `latest` and `calibration` describe
settled history **before** model filters. In new runs, `windows[i].models[id]`
reports `training` (rows fitted), `earliest` and `latest` (their target
dates, null for no fit), and `calibration` (usable ratios for that model's
points, counted once per window, even below the probability threshold).
No point means zero calibration cases.

Controls can fit on fallback closes. Challengers require scheduled endpoints;
AR also requires complete lags. `corrected` fits its scale on eligible prior
strict combined ratios and calibrates on its own residuals. `flat` and
`blend` fit no parameters directly. Failed or unavailable fits contribute
no training rows. Older receipts without `models` replay with the original
outcome joins and window fields; no sample counts are inferred for them.

## Points

All fitted returns use training labels clipped to ±0.65. Point returns are
capped at ±0.35. Observed outcomes are never capped. `flat` keeps the starting
close, even when there is no settled training window. Ineligible rows with a
reason or an invalid starting close get no point from any arm.

| ID | Inputs and fit |
| --- | --- |
| `technical` | Ridge on `mom`, `trend`, `long`, `vol`, `rsi`. |
| `sec` | Ridge on `growth`, `margin`, `capital`, `roa`, `flow`, `liquidity`. |
| `combined` | Technical then SEC columns, in the orders above. |
| `expanded` | Combined plus all training-supported `fund_`, `tech_`, `macro_`, `text_` columns in sorted order. |
| `plus_F`, `without_F` | Add family F to combined or remove F from expanded. F is `fund`, `tech`, `macro` or `text`. Withhold both comparisons if the family has no observed training value. |
| `tree` | Squared-error boosting on the expanded design, starting at the training mean. Fit 16 depth-two residual trees at rate 0.15, with at least two observations per leaf. |
| `ar` | Pooled ridge on the four ordered monthly returns `lag1` through `lag4`. Require two complete training rows and all four test lags. |
| `corrected` | Multiply the combined point by the mean prior actual/combined ratio, then apply the return cap. Require the same history floor as calibration. |
| `blend` | Half unchanged and one sixth each expanded, tree and AR. Withhold if any component is missing. Correction does not enter the blend. |

The shared design uses training medians, 2.5th/97.5th training percentiles,
then the clipped training mean and population standard deviation (floor
0.00001). Append unscaled missing indicators. Ignore columns never observed
in training. Ridge penalizes all coefficients except the intercept by
0.08 times the fitted row count. Tree thresholds use lower training quantiles
at multiples of 1/32. Each node takes the largest positive reduction in
squared error, breaking ties by column then threshold. Leaves predict the
mean training residual. Training and test rows share routing, never labels.

## Reading a result

Each ID returns `{point, probability, bear, base, bull, n, reason}`. Prices
are unrounded USD. `n` counts usable pooled cases for that ID, not independent
time periods. Each case contributes its positive actual/point ratio. Require
20 cases across four distinct target dates. Scale the current point by the
10th, 50th and 90th percentiles of those ratios (linear interpolation).
`probability` is the fraction of scaled historical outcomes strictly above
the current starting close. Ties are not increases. Classify up only above
0.5; the point's sign may differ. The central range is not a guarantee.

Sparse calibration keeps the point and sets probability and bands to null
with a reason. A missing point withholds the whole result and reports `n=0`.
An unrepresentable band is null without erasing the other quantities.
`corrected` uses its own past points for calibration, separate from the
combined errors used to adjust its point. No historical score activates a
candidate or authorizes a trade.
