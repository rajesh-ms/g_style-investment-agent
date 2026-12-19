# Monthly evidence and eligibility

`research.monthly.universe.Market(data)` reads a normalized, reviewed JSON
object in memory. Keep the source export, its SHA-256 over the original bytes,
the rights review and the local import time in the private archive. Neither a
normalized row digest nor a later import timestamp proves original capture.
The tracked fixtures are fictional. No historical coverage or prospective
observation is established by this example.

## Version 1

Use nonblank strings without surrounding whitespace, JSON booleans, and finite
JSON numbers (not booleans or numeric strings). Dates are `YYYY-MM-DD` exchange
sessions in the project's bounded XNYS calendar. Timestamps are UTC, for
example `2024-11-29T18:00:00Z` or `2024-11-29T18:00:00+00:00`, optionally
with up to six fractional second digits. A publication or retrieval can fall
on a closure; an observation's `session` cannot.

| Dataset fields | Type and meaning |
| --- | --- |
| `version` | Integer `1` |
| `mode` | String: `fictional`, `as_of` or `reconstruction` |
| `name`, `source`, `locator`, `release` | Strings identifying the dataset and source version |
| `reviewed`, `use`, `retain` | Booleans, all `true` |
| `inactive_covered` | Boolean attesting that the source covers inactive securities; `false` withholds a complete roster |
| `listings`, `bars` | Arrays of observations; input order does not determine precedence |

Each observation has a permanent security `id` (string), effective `session`,
`available_at` (publication), `retrieved_at` (original receipt, no earlier
than publication), `revision` (integer) and `digest` (string). Compute
`research.studies.fingerprint(row_without_digest)` over **all** other fields
as supplied, including timestamp spelling. Within each array and `(id, session)`,
start at revision 1 with absent or null `supersedes`. Each later revision
increments by one, names its predecessor's digest in `supersedes`, and cannot
move either timestamp backward. Corrections are full observations, not patches.
Invalid chains, duplicate originals, unrecognized observation fields and
unsupported sessions reject the import.

**Listings** carry the latest effective state forward until the next change.
Supply `issuer` (permanent issuer ID), `symbol` and `sector` as strings, and
`listed`, `common`, `us_exchange` as booleans. Optional `market_cap` is a
positive USD number or null; omission means unknown, not zero. The provider
must date cap changes and explicitly record removals. A current symbol list
cannot demonstrate inactive coverage.

**Bars** use positive USD `open` and `close` and nonnegative `volume` in
shares, all as traded. Supply one observation per session, not adjusted
history. A closing mark cannot be published before the scheduled close,
including on early-close days.

| Optional bar field | Type and assumption |
| --- | --- |
| `auction_volume` | Nonnegative shares no greater than reported session volume, or null; absent means no auction-volume evidence |
| `split` | Positive new/old share ratio, default 1 |
| `dividend` | Nonnegative USD per resulting share, default 0 |
| `halted` | Boolean, default false; an explicit halt is distinct from an absent bar |
| `terminal` | `delist`, `merger`, `bankruptcy` or null |
| `recovery` | Nonnegative cash USD per resulting share on a terminal event; zero is known, null or absent is unresolved |

An explicit halt or terminal event may replace prices and volume; without a
close it cannot be published before the session open. The optional `INDEX`
ID is reserved for total-return index levels, with no listing, split,
distribution or terminal payout. Its volume may be omitted.

## Decision and settlement

`window(cut)` requires the last exchange session of a month. `cutoff` is
18:00 New York time, even on an early close. `first` and `end` are the first
sessions of the next two months. `days` includes **both**. `bars(first, end,
through)` returns session → ID → observation, including empty session maps.
It selects the highest revision published and received by the inclusive UTC
bound. Omitting `through` requests the latest version; use an explicit bound
for dated decisions.

For account replay, `execution_bars(snapshot)` returns the same mapping from
`first` through `end`, but freezes each session at **its own 18:00 New York
time** (22:00 UTC in daylight time, 23:00 UTC in standard time). A later
correction can inform a later decision without rewriting that day's mark.
An absent bar stays absent, even if the export contains a later receipt.

Only `reconstruction` permits a later retrieval of **revision 1** if it was
published by the bound. The original receipt is still reported, never
backdated. This applies to liquidity and execution bars too. Neither `as_of`
nor `fictional` accepts late originals, and no mode accepts late corrections.
Such data cannot establish forward evidence. A training rule that requires
actual receipt by a decision may still withhold those labels.

`snapshot(cut, size=500)` requires the final session before the twelve entry-
preceding months as a starting close, then every session through `cut`.
The listing must cover that starting point, remain listed with the same
issuer, and be a U.S. exchange common stock at the decision. A missing,
halted or terminal bar breaks the history. The final close must be at least
$5. For a January 2025 entry:

- Momentum compounds January–November 2024; `recent` compounds December.
  Each daily growth factor is `split × (close + dividend) / previous_close`.
- `volatility` is the unannualized sample standard deviation of the last 60
  daily total returns. `liquidity` is median daily `close × volume` over
  those same sessions, in USD.
- Keep one class per issuer, then the requested number, by decreasing
  liquidity and ascending permanent ID on ties. `size` accepts integers
  1–500; reduced studies require a separately pinned practice or
  reconstruction policy. An insufficient roster is incomplete.
- The two visible index closes spanning the year give `positive` or
  `nonpositive`; unavailable context is null.

The snapshot records mode, size, counts, members, exclusions with reasons,
and an overall digest. `inputs` binds the selected listing and bar digests
in chronological order within each group. Output `available_at` is the
latest contributing receipt. Keep the dataset with its snapshot for replay.

`liquidity(cut)` and `snapshot["liquidity_by_id"]` map permanent IDs to
median daily dollar volume (USD) over the last 60 exchange sessions through
that month-end. Use the latest revisions visible at the month-end cutoff.
Include any ID with a visible, effective listing record and all 60 priced
bars, even if it left the roster or failed the longer selection screen.
Missing, halted or terminal bars omit the ID. A measured zero stays zero.
For a departing holding, missing liquidity blocks sizing; never reuse an
older cap. For liquidation at `end`, use `liquidity(snapshot["days"][-2])`,
the month-end immediately before the exit auction.

`outcome(snapshot, through)` keeps the original IDs. Buy one unit at the
entry open **after** entry actions. Apply each subsequent split, then credit
cash dividends without reinvestment, through the exit open inclusive. A
terminal payout ends the holding immediately. Return fractions are ending
wealth divided by entry price minus one, before costs. A missing session,
unpriced entry or exit, or unknown payout puts the ID in `missing`, not in
`returns`; never train on the remaining subset. An intermediate explicit
halt preserves units and any documented actions. The optional `index_return`
uses only the two opening levels. `available_at` is the latest observed
cohort or index mark receipt, or null when none is available. Freeze scores
before joining outcomes; the account carries through the preceding close
unless it is being liquidated at `end`.
