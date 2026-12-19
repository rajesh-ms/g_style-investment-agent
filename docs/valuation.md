# Stress a valuation

Open `/?tool=valuation` after [importing a reviewed daily feed](market.md).
Choose its symbol, price session and decision time in UTC. Enter your own
assumptions or explicitly load the fictional example. Review checks the close
and shows the exact inputs. Confirm saves a new local research run. If the
response is lost, use **Retry valuation** before editing the draft.

**Change scenario** creates a linked run. Change the rate shock, demand
change or both. Neither the reference price nor the base assumptions can
change on this path. Use **New valuation** for different base assumptions.
Keep `/?tool=valuation&record=<study_id>` to reopen a run. The child links
back to its parent. **Replay valuation** verifies the archived evidence and
recomputes the result without a model or a fresh price download.

## Fictional example

`POST /desk/valuations/preview` accepts this JSON:

```json
{
  "feed_id": "example-eod",
  "symbol": "EXAMPLE-02",
  "session": "2025-05-02",
  "decision_at": "2025-05-02T22:00:00Z",
  "share_basis": "as_traded",
  "parent_id": null,
  "assumptions": {
    "years": [
      {"fcff": "100", "sensitivity": "1"},
      {"fcff": "100", "sensitivity": "1"}
    ],
    "discount_pct": "10",
    "growth_pct": "0",
    "net_debt": "0",
    "shares": "10",
    "rate_shock_pp": "2",
    "pass_through_pct": "50",
    "demand_pct": "-10"
  }
}
```

Send the same fields plus the returned `preview_digest` and a new UUID
`submission_id` to `POST /desk/valuations`. An identical retry returns the
same study. For a child, set `parent_id` to the saved study ID and review
the revised shocks before submitting with a new UUID. `GET /desk/studies/{id}`
and `POST /desk/studies/{id}/replay` return the verified study. Inputs,
close, source and market digests, and calculations are under `result`.

The server pins the complete eligible history at the cutoff. The last
expected session and last bar must both match the requested date. The
stored inputs include the market snapshot, method version and any parent
receipt. Reading a child also verifies its parent. Missing or altered
evidence, stale previews and conflicting retries block the result (409).
Invalid requests, including client-supplied prices, return 422.

## Calculation: `fcff-year-end-v1`

Enter 1–30 year-end free cash flows to the firm (FCFF) in USD, net debt
in USD and positive diluted shares in units, not millions. The share count
must be on the close's as-traded basis. The investor supplies this count;
the price archive does not verify it. Use plain decimal strings with up to
18 integer and six fractional digits. Percentages use `10` for 10%.
Growth must exceed −100% and be below both discount rates.

For rates `r` and growth `g` expressed as fractions, discount each year's
flow by `1/(1+r)^year`. Add the final year's discounted terminal value,
where terminal value is `last FCFF × (1+g)/(r−g)`. Subtract net debt and
divide by shares. The gap is modeled value minus close, in USD per share.
Calculations use exact rational arithmetic. Money and break-even percentages
display to two decimals, discount factors to six; rounded rows may not sum.

The fictional close is $100. The base perpetuity is worth $1,000, or
$100.00 per share. A 2 percentage point shock at 50% pass-through raises
the discount rate to 11%. Each year's sensitivity is $1 per 1% change in
demand. A −10% change reduces both flows to $90, giving $81.82 per share.
The final **changed** flow also sets the terminal value.

At that same 11% rate, revalue the sensitivity stream with zero debt to
obtain the slope in USD per share per 1% demand. Break-even is the total
change from base: `demand_pct + (close − stressed value)/slope`. Here it
is **+10%**, not a further 10% from downside. A zero slope means every
demand level matches the price or none does. Linear extrapolation may imply
unrealistic demand. The downside label describes the scenario, not a
guarantee that it lowers value. No result promises a return.

The example uses fictional prices. A separate [private historical import](workflow-verification.md)
passed reconciliation, but lacked verified publication times. It is available
for inspection only. A real valuation needs a permitted feed with verified
availability at the decision time.
