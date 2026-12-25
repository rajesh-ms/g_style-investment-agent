# Offline daily price evidence (M06)

The default archive root is `.local/prices`, overridden by `RESEARCH_MARKET`.
To check a permitted historical reconstruction without known publication
times, place the reviewed export and manifest in a private directory. Add
an independent `expected.json` with `feed_id`, `symbol`, `decision_at`,
`first_session`, `last_session`, `source_sha256`, ordered `closes` as decimal
strings and ordered `volumes` as integers. Set `RESEARCH_MARKET_CHECK_DIR`
to its absolute path and run `python -m pytest tests/test_workflow_checks.py
-k private_history_import -q` from the repository root. Require a pass with
no skip. The check imports and reopens the data, reconciles the observations
and verifies refusal of a point-in-time request.

Run from the repository root with Python 3.12. Use the **same archive root**
as the desk. No download, subscription or vendor terms acceptance occurs.

```sh
python -m research.market import fixtures/market/manifest.json --archive <root>
python -m research.market inspect example-eod EXAMPLE-02 --archive <root>
```

Import prints the feed ID; inspect prints JSON to stdout (keep private).
Errors exit nonzero. Python equivalents: `market.import_feed(manifest, root)`
returns the ID, and `market.inspect(root, feed_id, symbol)` reopens and checks
the archived bytes, returning all revisions, **not** an as-of snapshot.
Use `Path` objects for paths. Keep licensed exports, reviews, inspection
output and archives outside Git.

## Reviewed local input

Supply UTF-8 JSON. The [fictional manifest](../fixtures/market/manifest.json)
is a complete template. Exact fields (example values; replace the hashes):

```json
{
  "version": 1,
  "feed_id": "sample-history",
  "label": "Fictional historical review",
  "provider": "Example Exchange",
  "mode": "historical_reconstruction",
  "availability_evidence": "Unknown publication times; historical inspection only",
  "license": {"terms": "Fictional local research rights", "use": true,
              "retain": true, "cost": "0", "expires_at": null},
  "calendar": "XNYS",
  "currency": "USD",
  "basis": "as_traded",
  "first_session": "2025-05-02",
  "last_session": "2025-05-02",
  "symbols": ["EXAMPLE-02"],
  "bars": {"path": "bars.json", "sha256": "<64 lowercase hex digits>"},
  "source": {"path": "export.csv", "sha256": "<64 lowercase hex digits>"},
  "actions": []
}
```

`bars.json` is an array of reviewed rows, for example:

```json
[{"feed_id":"sample-history","symbol":"EXAMPLE-02","currency":"USD",
  "basis":"as_traded","session":"2025-05-02","available_at":null,
  "revision":1,"open":"99","high":"101","low":"98","close":"100","volume":850}]
```

- `source` binds the untouched raw export. If the reviewed JSON is itself
  the original, use the same file and digest for `source` and `bars`.
  Use plain sibling filenames; SHA-256 is over exact file bytes, including
  line endings (`Get-FileHash -Algorithm SHA256`, lowercase the result).
  The reviewer attests to the mapping from arbitrary raw formats to rows,
  identity, terms, actions and publication evidence. Hashes detect changes;
  they do not establish those facts or authenticate a reviewer.
- Feed IDs use lowercase ASCII letters, digits and internal hyphens; symbols
  use uppercase letters, digits, dots and hyphens. Choose one immutable ID
  per reviewed export. Reimport identical bytes to retry. To extend or
  correct an archive use a new ID, preserving earlier observations.
- `license.cost` is a nonnegative decimal string in USD. Both rights must
  be true. `expires_at` is an exclusive UTC instant or null for no expiry;
  rights must still be valid at access and at the requested decision time.
- `historical_reconstruction` requires `available_at: null` throughout.
  Never substitute download time or session close. These feeds can be
  inspected but **never pinned, verified as snapshots or offered by the
  desk**. For `mode: "as_of"` specify reviewed publication evidence and a
  UTC publication timestamp on every observation, no earlier than close.
  Use `YYYY-MM-DDTHH:MM:SSZ` (or `+00:00`, optional 1–6 fractional digits).
- The offline XNYS schedule covers **2000–2028**, including holidays,
  exceptional closures and 13:00 New York early closes. Outside that range
  the reader refuses to guess. Both coverage endpoints must be sessions.
  Provide every session in the inclusive declared coverage for each
  symbol. Prices are positive plain decimal strings, volume a nonnegative
  integer. No adjusted prices or volumes. Per symbol/session, revisions
  start at integer 1, increment by one and have strictly increasing
  publication times; unknown-time reviews admit one version per session.
- `actions` is the reviewed list (empty means none). Example:
  `{"symbol":"EXAMPLE-02","session":"2025-05-05","type":"split","value":"2","available_at":"2025-05-01T21:00:00Z"}`.
  Use a positive decimal new/old share ratio for `split`, or USD per share
  for `dividend`. Use the effective session and the same availability rules
  as the feed (announcements may precede the session). A covered action
  not yet published blocks the pin. No implicit adjustment.

## Reading evidence

```python
from pathlib import Path
from research import market

root = Path("path-to-archive")
snapshot = market.pin(root, "example-eod", "EXAMPLE-02", "2025-05-07T22:00:00Z",
                      start="2025-05-02", end="2025-05-07")
market.verify(root, snapshot)  # None on success
```

`start` and `end` are optional inclusive `YYYY-MM-DD` bounds. Omitted bounds
remain null in the snapshot; `sessions` gives the actual dates. Start defaults
to the first covered session. End defaults to the last completed exchange
session at decision time, **not** the last row in the archive. An explicit
earlier end requests historical evidence, not a fresh reference price.
Use the default end for valuation. A closed but unpublished session blocks
the request. Only the latest revision published by the cutoff is selected.
Missing, stale, future, incompatible or altered evidence raises
`MarketError` (a `ValueError`); no backfill or skipped gaps.

The JSON snapshot contains `feed_id`, `symbol`, `currency`, `basis`,
`decision_at`, `start`, `end`, ordered `sessions`, `bars` (row fields above),
`actions` for the symbol and interval, `mode`, `provider`, `calendar`,
`license`, `availability_evidence`, `manifest_sha256`, `source_sha256`,
`bars_sha256`. Inspection has the same evidence metadata and rows, without
`decision_at`, `start`, `end` or `sessions`. Persist the complete snapshot
and its digest with the study. Verification reselects from the archived
bytes, not the original input directory or a replacement feed.

`market.catalog(root)` returns a list of `{feed_id, symbols, label,
first_session, last_session}`. `market.install(router, root)` adds
`GET /market/catalog` to the `/desk` router, returning `{"feeds": [...]}`.
Unverifiable catalog evidence returns HTTP 409.

## Fictional rehearsal

`example-eod` covers every session from January 2 through May 9, 2025 for
`EXAMPLE-02`, `EXAMPLE-03`, `EXAMPLE-04` and `EXAMPLE-INDEX` (88 sessions
each, 352 bars). All bars
publish at 22:00 UTC. EXAMPLE-02 closes at 100 on May 2 and at 102, 110,
108 on May 5–7 with respective May 5–7 volumes 900, 1000 and 1200. May 8
and 9 close at 112 and 115 for outcome review. This does not count as a permitted
private-source acceptance check.
