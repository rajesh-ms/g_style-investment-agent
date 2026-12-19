# Conditional setups (M08)

Historical research only. A trigger is neither a fill nor permission to trade.
Open `/?tool=setups`, choose a reviewed [daily feed](market.md), enter a
named rule, review the evidence and confirm. The example below is fictional.

## HTTP contract

`POST /desk/setups/preview` takes exactly this shape:

```json
{
  "feed_id": "example-eod",
  "symbol": "EXAMPLE-02",
  "start_session": "2025-05-05",
  "decision_at": "2025-05-06T22:00:00Z",
  "basis": "as_traded",
  "rule": {
    "name": "Fictional breakout",
    "version": 1,
    "trigger_close": "110",
    "min_volume": 1000,
    "invalidate_close": "90",
    "expiry_sessions": 3,
    "tie_policy": "invalidation_first",
    "missing_policy": "withhold",
    "exit_policy": "first_terminal"
  }
}
```

Response (200): `{inputs, preview_digest, market_digest, sessions, sources}`.
`inputs` is the request with normalized UTC time, `sessions` the ordered
ISO session dates through the last completed close, digests lowercase SHA-256
hex. `sources` is the object described below. **POST `/desk/setups`** with
the same top-level fields plus `preview_digest` from this preview and a new
`submission_id` (UUID string). This is confirmation. Retry the identical
body after a lost response. Changed inputs require a new review and ID.

Success (201), GET `/desk/studies/{study_id}` and POST
`/desk/studies/{study_id}/replay` return the same StudyBook record:
`{study_id, kind:"setup", parent_id:null, parent_digest:null, decision_at,
created_at, snapshot_digest, status:"verified", result}`. For M09, call
`book.read(study_id)` and require `kind == "setup"` and
`result["state"] == "triggered"`. Bind the study ID and snapshot digest.
Use `triggered_session` for the signal date; `decision_at` is the historical
review cutoff, **not** registration or execution time.

Exact `result` fields:

| Field | Value |
|---|---|
| `status`, `method` | `"verified"`, `"setup-close-v1"` |
| `inputs` | normalized preview inputs, including the complete rule |
| `feed_id`, `symbol`, `decision_at` | strings matching `inputs` |
| `state` | `"watching"`, `"triggered"`, `"invalidated"` or `"expired"` |
| `triggered_session` | `YYYY-MM-DD` only when triggered, otherwise null |
| `timeline` | ordered array of `{session, state}` through the first terminal close inclusive |
| `chart` | matching array of `{session, close, volume, available_at, revision}`; close is a USD decimal string, volume and revision integers, availability UTC |
| `market_digest` | digest of frozen market evidence |
| `sources` | `{provider, calendar, currency, basis, manifest_sha256, source_sha256, bars_sha256}` from M06 |

The example yields `watching` on May 5 (102, 900) then `triggered` on
May 6 (110, 1,000), `triggered_session: "2025-05-06"`. Open
`/?tool=setups&record=<study_id>` to step through the saved observations.
Only a trigger offers `/?tool=outcomes&setup=<study_id>`.

## Limits and refusal

One symbol, no ranking. Rule versions are investor-supplied positive integers
up to 9999, names 1–80 nonblank characters. Positive USD thresholds use
plain strings (up to 12 integer and 6 fractional digits). Volume is an
integer from 0 through 1,000,000,000,000. At each XNYS close, invalidate
if close ≤ `invalidate_close`, otherwise trigger if close ≥ `trigger_close`
**and** volume ≥ `min_volume`, otherwise expire at the last allowed session
(1–30, including the start). Before expiry a shorter window may end watching.
The first terminal state stops evaluation. Stepping only changes the view.
New reviews create independent studies, never edits or live monitoring.

Only USD as-traded daily bars are supported. A split anywhere in the window
blocks review. The signal uses the first published bar for each session,
available by the cutoff and on the same UTC date. Subsequent revisions
cannot rewrite the signal. The market digest binds both the full M06 pin
at the cutoff and the ordered first publications from that same archive.
The requested window must begin on a session and cover at most 30 sessions.
No skipping or backfilling unpublished, stale or incompatible evidence.
Malformed fields return 422. Unusable evidence, changed previews, conflicting
retries and failed replay return 409 without publishing a qualification.
