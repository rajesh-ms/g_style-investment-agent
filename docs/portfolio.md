# Portfolio fit (M07)

Open `/?tool=portfolio`. This is a local, hypothetical comparison. It does
not place orders, contact a model, or infer an investment policy. Use a
nickname, not account identifiers. The local journal contains the full
reviewed inputs. Keep the JSON, journal, price archive and screenshots private.

## Try the fictional workspace

Import the [fictional price feed](market.md) into the desk archive. Select
**Load fictional example**, **Review portfolio**, then **Save comparison**.
The example is isolated from the personal draft and uses `example-eod` only.
**Return to my draft** restores the in-memory personal form. Unsaved edits
do not survive reload or navigation.

On May 2, 2025 at 22:00 UTC, eight shares of EXAMPLE-02 at $100 plus
40% of a $1,000 fictional fund give $1,200 of exposure. The other 60% is
EXAMPLE-03. Cash of $8,200 brings the total to $10,000. No change has
12% exposure and $660 downside loss (50% of $1,200 plus 10% of $600).
A $500 cash purchase without costs raises exposure to 17%, cash falls to
$7,700 and the loss rises to $910. The 15% cap excludes the higher score.
Choose **Revise portfolio** and set **Purchase 1 (USD)** to `300` to test
equality. **Open parent portfolio** returns to the unchanged original.

To try a first fund purchase, start from the fictional example. Remove
holding 2, change holding 1 to 14 shares and cash to `8600`. Name the
alternative **Buy fund**, choose `EXAMPLE-INDEX`, select **Fund** and
enter `1000` USD. Keep cash funding and zero cost. Enter the May 2, 2025
weights session, availability at 22:00 UTC that day, and the same 40% and
60% weights above. No change has $1,400 of EXAMPLE-02 (14%). The fund
adds $400, so the proposed 18% exceeds the 15% cap. After the purchase,
cash would be $7,600 and downside loss $960.

## Enter a portfolio

1. Choose a reviewed personal **Price feed** from the local catalog. Enter
   **Portfolio name**, **Decision time (UTC)**, **Price session**, **Holdings
   session**, **Holdings available (UTC)**, **Cash (USD)** and **No change
   score**. Use the latest completed XNYS session at the cutoff for both
   session dates. Holdings and cash must have been available between that
   close and the cutoff, inclusive. No unpublished or stale close is used.
2. **Add holding** once per symbol, or leave the list empty for cash only.
   Choose **Direct issuer** or **Fund** and **Shares** or **Market value
   (USD)**. Use as-traded units at the close. Market values are supplied
   marks, not verified balances. For a fund, enter its weights session,
   UTC availability and **Add issuer** for each constituent. A fund requires
   complete, unique, positive weights totaling 100%. Publication must be at or after
   that session's close and at or before the cutoff. Nested funds are not
   supported. Consolidate share classes and identifiers before use: one
   symbol denotes one issuer or one fund.
3. Use **Add alternative** to compare independent purchases. Enter a unique
   name, purchase symbol, USD amount, **Funding** (cash or sell one holding),
   fixed total cost in USD and score. The source covers amount **plus**
   cost. No splitting, borrowing, shorting or selling the purchase target.
   Fractional units are assumed. An unfunded proposal has a veto and no
   after figures; other alternatives still run.

   **Purchase type** is locked for a held symbol. For a new symbol, choose
   **Direct issuer** or **Fund** explicitly. The price feed does not verify
   the type. New funds need the same dated coverage as held funds. Changing
   the purchase symbol clears the previous selection and weights. If two
   alternatives buy the same new symbol, use the same type and, for a fund,
   the same dates and issuer percentages in both.
4. Enter one **Stressed issuer** (not a fund), **Issuer loss (%)** and **Other issuers’
   loss (%)**. Cash loses nothing. These are assumptions, not projections.
5. Enter **Policy name**, **Policy version**, **Objective**, **Horizon**,
   **Benchmark**, **Maximum fund weight age (days)** (calendar days from
   weights session to price session), **Issuer cap (%)**, **Cash floor
   (USD)** and **Downside loss limit (%)**. Choose whether equality is
   allowed for all three limits. Rank by highest supplied score or lowest
   loss percentage. Use comparable scores for the stated objective, horizon
   and benchmark; the desk does not derive them. Choose shared ranks or
   prefer no change on exact ties. **Missing evidence** must block comparison
   and **Exit policy** must require manual review. Confirm the policy and
   its rules explicitly. Every personal edit, revision or import clears
   approval. Change the version label for a new policy; a content fingerprint
   identifies the exact version even if labels repeat.
6. **Review portfolio** checks eligibility of evidence and previews inputs
   and closes. Edits invalidate the preview. **Save comparison** appends a
   study. **Retry comparison** reuses its submission after a lost response.
   **Replay portfolio** checks the same study and evidence. Narrow screens
   can scroll each table independently with touch or keyboard.

### Optional local JSON

**Load portfolio JSON** accepts a UTF-8 object up to 2,000,000 bytes with
`name`, `cash`, `holdings_session`, `available_at`, `holdings` and optionally
`policy` as below. Selection populates editable fields locally. Only these
fields are imported; confirmation is never imported. A supplied partial
policy leaves missing rules blank. Without `policy`, the current policy
fields remain. Review the feed, dates, scenario and alternatives separately.

## Integration contract

Register `portfolio.install(router, book, market_root)` once on the existing
`APIRouter(prefix="/desk")`, with the shared `StudyBook`, archive root,
market catalog, study routes and conflict handlers. Mount named `Portfolio()`
without props for `tool=portfolio`. The browser calls `request` through
`/api/desk`; the saved address is `/?tool=portfolio&record=<study_id>`.

`POST /desk/portfolios/preview` takes the following complete fictional body.
Use `workspace: "personal"` with a different reviewed feed for personal work.
All amounts, scores and percentages are nonnegative decimal **strings**
(up to 18 integer and 6 fractional digits); holdings and purchases are
positive. Percentages cannot exceed 100. Session dates are `YYYY-MM-DD`;
timestamps require offsets and are normalized to UTC. Limits: 50 holdings,
500 issuers per fund, 1–12 alternatives, 0–999 days. Unknown fields are
rejected by the API.

```json
{
  "workspace": "fictional", "parent_id": null, "name": "Practice portfolio",
  "decision_at": "2025-05-02T22:00:00Z", "session": "2025-05-02",
  "feed_id": "example-eod", "holdings_session": "2025-05-02",
  "available_at": "2025-05-02T22:00:00Z", "cash": "8200",
  "holdings": [
    {"symbol": "EXAMPLE-02", "kind": "direct", "unit": "shares", "amount": "8"},
    {"symbol": "EXAMPLE-INDEX", "kind": "fund", "unit": "usd", "amount": "1000",
     "weights_session": "2025-05-02", "weights_available_at": "2025-05-02T22:00:00Z",
     "weights": [{"issuer": "EXAMPLE-02", "pct": "40"}, {"issuer": "EXAMPLE-03", "pct": "60"}]}
  ],
  "policy": {
    "name": "Practice limits", "version": "1", "objective": "Limit drawdown",
    "horizon": "One year", "benchmark": "Example index", "cap_pct": "15",
    "cash_floor": "100", "loss_limit_pct": "10", "comparison": "inclusive",
    "ranking": "highest_score", "tie": "share", "missing": "block",
    "exit": "manual", "max_weight_age_days": "0", "confirmed": true
  },
  "downside": {"issuer": "EXAMPLE-02", "loss_pct": "50", "other_loss_pct": "10"},
  "no_change_score": "1",
  "alternatives": [{"name": "Add A", "symbol": "EXAMPLE-02", "amount": "500",
                    "cost": "0", "funding": null, "score": "9"}]
}
```

`funding: null` means cash; otherwise supply the holding symbol. Other
choices are `comparison: "strict"`, `ranking: "lowest_loss"` and
`tie: "prefer_no_change"`. Use a prior portfolio ID in the same workspace
as `parent_id` for a linked revision.

For a held symbol, omit `kind` and all weight fields on the alternative,
as above. The holding is the sole source of classification and weights.
For an unheld symbol, supply `kind: "direct"` without weight fields or
`kind: "fund"` with `weights_session`, `weights_available_at` and `weights`.
For the first fund purchase example, replace `cash`, `holdings` and
`alternatives` in the body above with these values:

```json
{
  "cash": "8600",
  "holdings": [{"symbol": "EXAMPLE-02", "kind": "direct", "unit": "shares", "amount": "14"}],
  "alternatives": [
    {"name": "Buy fund", "symbol": "EXAMPLE-INDEX", "kind": "fund", "amount": "1000",
     "cost": "0", "funding": null, "score": "9",
     "weights_session": "2025-05-02", "weights_available_at": "2025-05-02T22:00:00Z",
     "weights": [{"issuer": "EXAMPLE-02", "pct": "40"}, {"issuer": "EXAMPLE-03", "pct": "60"}]}
  ]
}
```

An omitted type for a new symbol, conflicting disclosures, or a fund
appearing as a constituent anywhere in the comparison blocks preview and
submission (422). The same session, publication and age checks apply to
all funds, even if a purchase would be unfunded. A new fund contributes
exposure only in alternatives that buy it, never in **No change**.

Preview returns `inputs`, `prices` by symbol, `provider`, `source_sha256`,
`market_digest`, `policy_digest` and `preview_digest`. Post the same inputs
plus `preview_digest` and a fresh UUID `submission_id` to
`POST /desk/portfolios` (201). Retry unchanged. Invalid fields or missing
policy return 422; stale or missing evidence, changed previews, incompatible
parents and conflicting retries return 409. Refused previews are not saved.

The `portfolio` study's `result` includes the evidence, method
`portfolio-fit-v1` and `alternatives` in input order with no change first.
`verified` describes the calculation, not policy compliance. Each funded row
reports `total`, `cash`, `loss`, `loss_pct`, `concentration_pct`, and issuer
`exposures` (direct and indirect USD, combined `pct`). Divide by post-cost
total including cash. Replace each fund with its constituents exactly once.
Concentration is the largest combined issuer percentage. Loss is the sum
of each issuer's exposure times its loss rate, excluding purchase costs
already deducted from total. All calculations use rational arithmetic.
Display rounds to six decimal places; comparisons do not. Each row has a
`score`, `vetoes` and nullable `rank`. Rank is one plus the number of
strictly better eligible rows. A breaching baseline remains visible.

`GET /desk/studies/{id}` and `POST /desk/studies/{id}/replay` reselect the
archived closes for the frozen cutoff and session, compare all snapshots,
verify any parent and recompute results. Missing or altered evidence blocks
display. Never refresh a saved comparison with a replacement feed.
Older records with unclassified purchases of unheld symbols cannot be
verified. Re-enter them as a new comparison with explicit types; the
original journal entries are not rewritten.
