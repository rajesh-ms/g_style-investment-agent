# Own-volatility forecast range: design

**Status:** Development candidate. Not approved for release. Written during an
autonomous improvement session; the owner has not reviewed this design.

Read the [forecast guide](../../forecast.md), [model details](../../forecast-models.md)
and [owner decision](../../adr/0001-owner-approved-improvements.md).

## Problem

Every stock gets the same percentage range today. The range comes from one pool
of past misses, so a calm utility and a volatile chip maker with the same
starting price are given the same dollar width. The stated 80% range is then too
wide for calm stocks and too narrow for volatile ones, even when its average
coverage looks right.

## Change

Add one opt-in development arm, `scaled`. It keeps the blend's price and changes
only the range and rise probability around it.

- One unit for a stock is `volatility^0.75 × sqrt(sessions to target / 252)`,
  using its own annualized 63-session volatility at the signal date.
- Divide each settled out-of-sample miss, `log(actual / blend)`, by that past
  stock's unit. Take the 10%, 50% and 90% points of the pool.
- Multiply those points by the new stock's unit to set its range. The rise
  probability is the share of past misses that would end above the start.
- The minimum stays 20 settled cases on four target dates.
- A reading below 0.001 means the price never moved, so it counts as no reading.
- A stock with no volatility reading gets no `scaled` forecast. A past case
  without one is left out of the pool. Neither is guessed.

Report it beside today's range on identical rows: coverage, misses below and
above, relative width and the interval score, overall and by volatility group.
The interval score is the width plus ten times any miss, divided by the starting
price. Lower is better. A favorable verdict needs a lower score in both periods
that no single date or issuer supplies, and coverage no further from 80% in any
volatility group.

Extend the exchange calendar from 2013 back to 2000, so the evaluator can walk
through 25 years of signal dates.

## Approaches

1. **Chosen: scale past misses by a fixed power of volatility.** One constant,
   no fitting step and nothing that can fail to converge.
2. Fit the power from settled history. Adapts by itself, but adds an iterative
   fit and scored the same.
3. Pool misses within volatility groups. Simple, but the range jumps at group
   edges and each pool is a third of the size.

## Limits

- Saved v1 datasets, receipts and replay do not change. A fresh import whose
  price window starts before 2013 can now fill signals that used to be withheld,
  so a new v1 run on that import can differ.
- Sessions to the target come from the final calendar. A signal shortly before
  an unplanned closure, such as September 2001, gets a range up to 3% narrower
  than the schedule known that day would give.
- A private check on real prices found more even coverage, but the improvement
  missed the bar set before the test. The candidate is unproven. Its price and
  rise probability showed no improvement.
- That check is a reconstruction in which surviving companies are
  over-represented. It is not the independent evidence the forecast guide
  requires before a replacement.
- Calm markets can turn suddenly. A range set from recent volatility is narrow
  just before a crash.
