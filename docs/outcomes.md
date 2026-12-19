# Forecast and setup outcomes (M09)

Open `/?tool=outcomes`, `/?tool=outcomes&setup=<study_id>` for an M08 trigger,
or `/?tool=outcomes&record=<outcome_id>` to reopen a receipt. Local research
only. A simulated fill or a voluntarily reported observation is not an order.

## M11 interface

`from research import outcomes` then `outcomes.summary(book, market_root)`
returns a JSON-ready dict. Pass the same StudyBook (with setups installed)
and archive Path as `outcomes.install(router, book, market_root)`. No model,
network, owner action or event append. A failed replay or a server clock
earlier than the last receipt raises
`research.journal.IntegrityError`; report unavailable, not zero.

Top-level keys **forward**, **historical**, **simulated** each contain:

```json
{
  "total": 0, "pending": 0, "expired": 0, "abstained": 0, "resolved": 0,
  "coverage": null, "brier": null, "calibration": [],
  "setup_count": 0, "expectancy": null, "process_failed": 0,
  "mean_net_return": null, "mean_benchmark_return": null, "mean_excess_return": null,
  "mean_cost_bps": null, "first_session": null, "last_session": null
}
```

Counts are integers. Coverage = resolved / total, including pending,
abstained and expired registrations. Scores, rates and means are decimal
strings (fractions, not percentages, except basis points), null without a
denominator. Calibration entries are `{band, count, mean_probability, hit_rate}`.
Returns, costs, Brier, calibration and ISO date span cover resolved forecasts;
expectancy covers only resolved linked simulated fills. Process failures count
across all registrations. No identifiers, symbols, notes, personal observations,
source metadata or per-record fields are included. One registration counts once;
later linked corrections never replace the originally scored result.

Only prospective records registered and scored with the real server clock
qualify for `forward`. `historical` means explicit historical simulation.
`simulated` isolates prospective clock rehearsals. Never pool these groups
or infer significance, policy change or release permission from their scores.

## Desk contract

Install on the `/desk` router after `setups.install`. An optional keyword
`clock` is a zero-argument callable returning an aware UTC datetime **for
isolated tests only**. The aggregate helper always evaluates expiry against
the server clock. The router uses its configured clock.

`GET /desk/outcomes` returns `{records, summary}`; each navigation row
contains `outcome_id, symbol, horizon_session, cohort, status`. The summary
alone is the M11 projection. Use `GET /desk/outcomes/{outcome_id}` or
`POST /desk/outcomes/{outcome_id}/replay` to reverify the history. The digest
identifies the last event, not the time-dependent status. Replay replaces
the displayed projection and refreshes the scorecard even if the digest
matches. A receipt
includes `inputs`, `registered_at`, `initial_digest`, `provider`, optional
`setup_digest`, `cohort`, `status`, `sequence`, `digest`, `history`, and
when applicable `reason`, `score`, and `actual_net_return`. Keep receipts,
the archive and the SQLite database private.

For **every** action, POST the draft to `/desk/outcomes/preview` (200).
Inspect the returned normalized `inputs`, parent digest and proposed result.
POST those input fields at the top level to `/desk/outcomes` with the returned
`preview_digest` and a fresh UUID `submission_id` (201). Retry the identical
body for the original receipt. A new review needs a new ID. Unknown fields,
including client registration times and scores, are refused (422). Conflicts,
unverifiable history, invalid windows and changed evidence block confirmation
(409). No automated orders or programmatic changes to research behavior.

Fictional registration (`Load fictional example` in the desk):

```json
{
  "action": "register", "mode": "historical", "feed_id": "example-eod",
  "symbol": "EXAMPLE-02", "benchmark": "EXAMPLE-INDEX",
  "probability": "0.8", "target_usd": "114", "cost_bps": "10",
  "start_session": "2025-05-07", "horizon_session": "2025-05-09",
  "deadline": "2025-05-09T22:00:00Z", "process": "reviewed",
  "rule": "open-close-v1", "tie_policy": "hit", "missing_policy": "expire",
  "setup_id": null
}
```

Subsequent drafts use that receipt's UUID:

- `{"action":"resolve","outcome_id":"<uuid>","feed_id":"example-eod"}`
  scores once. The hypothetical open is 110, the close 115 and the index
  unchanged at 212. The event occurs; Brier = (0.8 − 1)² = 0.04.
- `{"action":"correct","outcome_id":"<uuid>","feed_id":"revised-example","reason":"Close revised"}`
  appends a changed comparison using a different reviewed feed, original
  provider, symbols, dates and terms, as of correction receipt time. A reason
  is required. Both results remain visible. A correction cannot rescore a
  pending, expired or abstained forecast.
- `{"action":"observe","outcome_id":"<uuid>","actual_net_return":"-0.02"}`
  adds one optional self-report after resolution. It neither establishes a
  fill nor contributes to metrics. No broker or account details are needed.

## Timing, trust and refusals

- Use distinct symbols in one reviewed [as-of feed](market.md). Pin both
  at the last completed XNYS session before registration (historical: before
  the start date at 00:00 UTC). Both endpoints must be sessions, at most
  366 calendar days apart. Deadline: horizon close through seven days later.
  A [linked setup](setups.md) must verify, already be triggered at the prior
  session and match symbol and initial feed. Only its next open can be used.
- `historical` requires a closed horizon. It stays pending until the investor
  explicitly reviews and confirms resolution on the registered feed. Apply
  the earlier of server receipt and deadline as the publication cutoff.
- `prospective` requires a start date strictly after the UTC registration
  date and no already catalogued as-of observations reaching the window
  for either symbol. Import the later reviewed export under a new ID from
  the same provider. **Confirm evidence intake by the deadline**, inclusive.
  The archive records publication times, not a trusted local import time.
  A file on disk or a preview alone is not an intake receipt. Without
  on-time intake, the forecast reads as expired after the deadline. Reads
  never append events. There is no background scheduler.
- A prospective resolution preview withholds scores. It lists the other
  eligible registrations in `also_resolving` with their IDs, selected feeds,
  parent digests and evidence digests. Confirmation admits evidence for **all**
  pending forecasts on the same clock whose horizons have closed, deadlines
  have not passed and matched evidence is available. This includes forecasts
  never individually previewed. Neither historical simulations nor forecasts
  on the other clock are included.
- For each forecast use the first complete eligible as-of feed in ascending
  feed ID order from its registered provider, covering both symbols and the
  full window. Choosing a different or incomplete feed cannot displace it.
  If the selected evidence or eligible group changes before confirmation,
  review again. Confirming once appends the whole group atomically, with a
  separate pinned receipt per forecast. For example, a hit and miss at 0.8
  count together: mean Brier = (0.04 + 0.64) / 2 = 0.34. Later imports cannot
  change either receipt. Replaying verifies the original group from its
  pins, not the current catalog. Earlier individual receipts still replay.
- Before the horizon or before all matched prices are available, resolution
  is refused. Missing evidence at the deadline expires; a corporate action
  in either window causes abstention. No skipping, adjusted fills or later
  closes. The latest revision published by the cutoff wins. Unavailable or
  altered archived sources block verification of the ledger.
- Confirmations serialize in SQLite. Sequence numbers, the SQLite sequence
  high-water mark, UTC times, previous
  event digest, per-record parent, evidence and calculation are checked on
  replay. Clock regression behind a recorded receipt blocks both the desk
  and Learning. A truncated event stream is unavailable, not pending.
  This assumes a trusted local clock, intact journal and honest reviewed
  imports, not protection against an administrator changing or concealing
  inputs. XNYS coverage currently ends in 2026.

## Reading the figures

Use unsigned decimal strings (up to six decimal places) for probability
0–1, positive USD target and round-trip cost from 0 to below 10,000 bps.
`process` is the investor's frozen self-assessment (`reviewed` or `failed`),
independent of profitability. A close equal to the target counts as a hit.
Calibration uses five 0.2-wide bands, left-inclusive with 1 in the last
band. Net return = exit close / start open − 1 − bps / 10,000. The matched
benchmark has zero costs. Equal returns are a tie. Compute with exact
rationals and display up to twelve decimal places in the API.

Setup expectancy is the arithmetic mean net return of eligible simulated
fills. Adverse and favorable excursions use the window low and high relative
to the opening price. Drawdown is the minimum signed decline from the running
peak of entry and subsequent closes. These path metrics are before costs;
daily data cannot establish intraday ordering. Descriptive results only.
