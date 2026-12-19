# Reproduce a strategy simulation

Open `/?tool=backtest`. This is historical simulation only. It does not
place orders, measure live performance, recommend a strategy or grant
release authority. No model or provider is called. Use a separate test
journal and the fictional `example-eod` import from [Market](market.md)
for **Load fictional example**. There is no default investment rule.
An empty catalog prompts you to import a reviewed feed. If the catalog
cannot be verified, check the local archive and reload. You can still
browse trial history while new experiments are disabled.

## From evidence to a locked result

1. Choose a reviewed as-of feed and separate benchmark symbol. Supply
   the first training session, first holdout session and last session.
   Both intervals must contain a rebalance with its following open. Use
   historical XNYS dates (at most 756 sessions total) and UTC instants
   such as `2025-01-31T21:00:00Z`.
2. For each of up to 12 distinct members supply entry session, time the
   membership became known and source. Optional exits specify session,
   notice time before the open, source and either ordinary removal or a
   delisting with a cash recovery per share (zero allowed). One membership
   interval per symbol. A fixed basket starts together with no exits and
   is an illustration, not a point-in-time universe.
3. Supply comparable operating margin changes in **percentage points**,
   each with a symbol, period end, publication instant and source locator.
   A correction is a new row. Same-period, same-instant duplicates are
   ambiguous. At most 500 observations. The dates, completeness, identity
   and comparability of these external observations and roster are the
   supplier's assertions, not verified filings. Keep private inputs local.
4. **Freeze intervals** records the dataset and source hashes before
   tuning. No experiment in this journal may overlap those dates, even
   under another name or feed. Reopen a frozen experiment from history to
   try variants. Frozen receipts and history omit members first disclosed
   or entering in the holdout, their observations, and exits first disclosed
   or taking effect in the holdout. The supplier may already know the
   data; this is a journal exposure guard,
   not a guarantee of blindness outside the workflow.
5. Name and version the rule. Select comparisons, ranking, timing and
   cash terms. **Preview trial** logs the variant and shows funding,
   decisions and fill dates without publishing results. Confirm to run,
   or reject with a reason. Changed terms require a new version. Reopen a
   completed training result and **Lock this rule** to end tuning.
6. **Preview holdout** takes no replacement rule. Confirming consumes
   the interval once, even if price or settlement checks fail. Each run
   starts fresh in cash. Subsequent exploration of that interval is
   labeled **Already seen**, not a new holdout. Replay rechecks the saved
   evidence without a new trial. `/?tool=backtest&record=<id>` opens a
   receipt; follow its parent links to reconstruct the experiment.

## Cash rotation v1

Use the last XNYS session of the week or month, at its actual close or
22:00 UTC. A rebalance only occurs if the next session is inside the same
partition. A decision omits undisclosed members entirely, even if an exit
notice arrived first. Membership disclosed exactly at the cutoff counts.
Show pending entries within the partition and known departures through
the next open as exclusions. Members never disclosed to any decision in
the interval do not contribute price checks or market pins. Take the
latest eligible period and then its latest revision available **at or
before** the cutoff.
Missing signals are excluded. Apply the inclusive minimum or maximum
before ranking highest or lowest, breaking ties by ascending symbol ID.
If none qualify, rotate to cash. A late exit notice before the fill cancels
that entry, without promoting a replacement using later information.

Use the original same-session publication of each as-traded USD open and
close. The interval pin ends at 23:59:59.999999 UTC on its last session;
if it includes later corrections, retrieve revision 1 from the same
manifest. Daily bars document historical fills after the fact; they are
not signal inputs. Missing or delayed evidence blocks the simulation.
The M06 export requires a complete symbol-by-session grid. Do not invent
prices for discontinued securities to fill missing rows. Delisting
recoveries are supplied exit events, never inferred from stale closes.

Before each open, apply announced splits to carried shares, then credit
dividends per resulting share in cash on the effective session. This
simplifies separate ex and payment dates. Fractional split entitlements
and actions not published before the effective open block results.
Settle delistings at cash recovery without a trade fee. Otherwise sell
departures and displaced holdings before buying the winner. Retain an
unchanged winner without reinvesting residual cash. No leverage, shorts,
interest, taxes or settlement lag. The benchmark uses identical starting
cash and costs, buying once at the first scheduled open and holding.

With `s = adverse basis points / 10000`, sell at `open × (1 − s)` and
buy at `open × (1 + s)`. Size buys by flooring `(cash − fixed fee) /
effective buy price` to whole shares, minimum zero. No fee on unfilled
buys. Settle aggregate consideration and dividends to cents, half up,
then apply the fee. Slippage in the ledger is the total unrounded USD
impact already included in consideration. Block negative cash, amounts
above supported precision and fills exceeding total daily volume. This
does not model opening auction depth; sizing at the opening print and
immediate reuse of proceeds are simplifying assumptions. Mark remaining
shares at the final close without an assumed liquidation fee.

## Independent fictional ledger

The HTTP tests import fabricated bars with a $10 open for A, $25 for
INDEX and $100 starting cash each. At the January 31, 2025 close A wins
a tie over B. With no slippage and a $1 fee on February 3, A buys 9 shares,
leaves $9 and ends at $117 on a $12 mark. INDEX buys 3, leaves $24 and
ends at $99. With **100 bp slippage** and corporate actions instead:

| Session | Event | Cash movement | Shares after | Cash after |
| --- | --- | ---: | ---: | ---: |
| Feb 3 | Buy A: 9 × $10.10 + $1; no purchase-day dividend | −91.90 | 9 | 8.10 |
| Feb 4 | Split 2 for 1 | 0.00 | 18 | 8.10 |
| Feb 4 | Dividend: 18 × $0.30 | +5.40 | 18 | 13.50 |
| Feb 5 | Delist: 18 × $4 | +72.00 | 0 | 85.50 |
| Feb 5 | **Alternative** ordinary exit: 18 × $4.95 − $1 | +88.10 | 0 | 101.60 |

Separately INDEX pays 3 × $25.25 + $1, leaving $23.25. Its $3 dividend
and 3 × $25 closing mark produce **$101.25**. The later revision to a $40
opening price changes neither account.

## Local HTTP journal

Under `/desk/backtests`, POST `/freeze` with `dataset`, `/preview` with
`experiment_id`, `interval` (`training`, `holdout` or `seen`) and `rule`
except on holdout. POST the base path with `preview_id` and `preview_digest`
(the preview's `snapshot_digest`), or `/reject` with those fields and
`reason`. POST `/lock` with `trial_id`. Include a fresh UUID `submission_id`
on each write; retry the same payload with the same ID. GET the base path
for history, GET `/{id}` or POST `/{id}/replay` for a verified receipt.
See `tests/test_backtest.py` for full typed payloads.

SQLite serializes state transitions and appends linked, digest-checked
receipts with server UTC time. Validation refusals keep reasons and input
fingerprints; failed simulations publish no partial balance. Integrity
errors fail closed. This assumes a trusted local clock and database, not
protection against an administrator replacing both data and audit history.
