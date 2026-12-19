# Monthly paper account

`research.monthly.execution` simulates one shared cash balance per account.
It has no brokerage, network or journal access. Use the same terms for each
portfolio and its controls. All examples below are fictional.

## Registration and carry

1. Start a contest with `initial()` ($100,000). At each cutoff save the state,
   snapshot, ordered target IDs, assumptions and `intent(state, snapshot, targets)`.
   Intent reads no execution bars. It returns starting equity and the differences
   between current holdings and equal-dollar targets rounded down to whole shares.
   `requested` is the difference before the liquidity cap; `quantity` is the
   capped size before cash allocation. Buy limits use 101% of the known close.
   This cutoff preview stays on file even if overnight actions change the
   number of tradable shares.
2. Replay `execute(state, snapshot, targets, bars, **terms)` with those frozen
   inputs and separately received `bars[session][id]`. The daily path starts
   with the first close and stops at the last close **before** `end`. Carry
   the returned `state`, including the marks, liquidity and sectors of names
   that leave the roster. The next account period owns the shared auction.
3. Only the final period uses `liquidate=True`. It adds the `end` open, applies
   overnight actions and attempts to sell under the same constraints. It
   never uses the exit close. Unsold shares stay in the account.

`targets=None` or an incomplete roster suspends rebalancing and makes the
period incomplete. Actions and marks continue. An explicit empty list targets
cash. An incomplete period is not a new starting point for a paper record.

## Auction assumptions

- Cap each order at 0.1% of trailing median daily dollar volume at the
  reference close. `liquidity_by_id` supplies the decision-time median even
  for holdings that left the roster. Only final liquidation uses
  `exit_liquidity`, measured at the last pre-exit close. If a supplied map
  omits an ID, the trade is blocked and the period is incomplete. A reported
  zero is a known zero cap. Neither case prevents a delisting payout.
  Legacy snapshots without the relevant map use the previous lookup.
- At the original auction, divide the known close by the overnight split
  factor and subtract the dividend per resulting share. Multiply holdings
  by the split factor. Only then round down the equal-dollar target and
  the dollar-volume cap at that reference. Trade the whole-share difference
  within the cap. Use the same calculation with a zero target for liquidation.
  A $200 target at a $300 close can buy one share after a 2-for-1 split.
- A delay shifts submission by `delay` sessions. Later splits adjust pending
  units; splits and dividends adjust the reference, buy limit and ideal open.
  Neither a delay nor a cash retry sizes a new target from later quotes.
- Credit actions on pre-auction holdings, split first, then cash per resulting
  share. The `actions` entries show total dividend dollars and terminal proceeds.
  No dividend goes to a new buyer at that open. Fractional split entitlements
  remain marked; only whole units trade. No cash-in-lieu price is inferred.
- Reserve one fee per possible buy. Scale all buys by the same fraction of
  their combined maximum spend and round down. Only pre-trade cash is
  available. A sale must cover its own fee. Retry cash-deferred units once
  on the following session within the period. Volume, halt, limit and missing
  quote failures cancel only the submitted portion. A terminal event also
  cancels any deferred units for that ID.
- Use reported auction shares as the fill ceiling. Without auction volume,
  daily volume is an upper bound and `estimated=true` flags the assumption.
  This does not establish actual auction capacity. Reject halts, exhausted
  volume and buys whose modeled price exceeds the limit. A missing required
  quote makes the period incomplete.
- `orders` records each attempt's session, ID, side, requested and filled
  (`quantity`) shares, deferred shares, status, price, fee and shortfall.
  No fill means zero fee and null fill price. Defaults are $1 per fill and
  5 bp adverse slippage, combined spread and impact. There is no interest.

## Reading the ledger

Cash uses modeled fill prices. The separate contribution calculation uses
observed opening prices less fees and slippage, plus distributions, proceeds
and changes in marked holdings. Contributions by ID must sum to the dollar
change in equity. `costs` includes fees and slippage once. `gross_return`
adds those costs back to net P&L on the same fills. `cost_drag_bps` is
`(gross_return - net_return) × 10,000`, or null without starting equity.
`shortfall` compares
filled units with their action-adjusted original auction, including delay
and realized costs. It is null if a filled order lacks that benchmark.
Do not subtract shortfall again.

`traded` sums absolute fill dollars. `unfilled` values canceled units at
reference prices without counting a deferral twice. Turnover divides traded
dollars by starting equity. `sectors` uses holdings and equity at the last
close before `end`. `cash_weight` uses ending cash and equity, including any
final liquidation, so these weights can describe different instants.
`unresolved_weight` measures affected dollars relative to starting equity,
counting each ID once. Read `issues` alongside `complete`.

A missing mark carries the last action-adjusted mark provisionally. An
unknown terminal payout freezes the claim in `state.unresolved`; it cannot
be traded. `recovery=0` or `recovery=1` runs a diagnostic at zero or the
last adjusted mark. Both preserve the evidence gap and flag the assumption.
`unknown_recovery` is true for missing payouts, including carried claims
and assumed recoveries. An observed zero recovery is a resolved loss.
No scenario supplies a label.

## Hand checks

- **Control:** $1,030 buys 51 A at $10.005 and 25 B at $20.01 plus two
  $1 fees. Cash is $17.495. Closing at $11 and $18 gives $1,028.495:
  $1 gross gain less $2.505 costs.
- **Momentum rotation:** $42 plus 100 A at $10 targets B at $20. With zero
  slippage and $1 fees, only 50 A sell. The first auction funds two B from
  $42. The next buys 24 more from $500. That leaves $19, 50 A and 26 B,
  or $1,039, down exactly three fees.
- **Zero B volume:** In the same rotation, cancel the two submitted B and
  retry only the 50 deferred B. The $541 available buys 26 B, leaving $20
  after the fee. No further retry is allowed.
