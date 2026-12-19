# Forecast Lab v1: reviewed archive input

`archive.save(root, data)` and `archive.load(root, identity)` validate the same
local snapshot. For `mode="as_of"` use `version=1`, `reviewed=True`,
`basis="as_traded"`, `name`, `sources`, `rows` and separate `outcomes`.
An opaque locator and a plausible hash alone are **not** price evidence.

In every mode, each signal date (`cut`) allows at most one row per symbol
and one per stable instrument, including abstentions. Use `instrument` to
track a symbol change across dates. It must be a nonempty string with no
surrounding whitespace. Only an omitted `instrument` defaults to `symbol`.

## Receipt contract

Use the [signals v1](forecast-signals.md) observation fields for **each**
source: unique `id`, provider `source`, `locator`, string `version`, stable
`instrument` (row `instrument`, default `symbol`), `kind`, ISO `period`,
`value`, `unit`, UTC `available_at` (publication), UTC `retrieved_at`,
`rights="use-retain"`, integer `revision` starting at 1, `supersedes` for
later versions and optional `expires_at`. Hash the complete normalized
observation with `research.studies.fingerprint` (SHA-256 of canonical UTF-8
JSON). Append `digest` and `sha256`, both equal to that hash, plus `use=True`
and `retain=True`. If the original already contained either permission flag,
include it in the hash. Expiry must be strictly after both use and access.
Raw receipts have no nested `inputs`.

- **Starting price:** `row.source` names a scalar `kind="close"`,
  `basis="as_traded"`, `unit="USD"` receipt. Its period, value and publication
  match `row.cut`, `row.price` and `row.available_at`. Publication is at or
  after the exchange close; retrieval is no later than 22:00 UTC on `cut`.
  Keep ISO `entered` ≤ `cut`, UTC `known_at` ≤ cutoff and optional exclusive
  `exit` > `cut` on the row. For a missing close use a null receipt value,
  null `price` and an abstention `reason`. Never substitute an adjacent day.
- **Outcome:** `outcome.source` names a separate `close` for `end` on the
  same instrument. `actual` must equal the evidenced price. Set outcome
  `available_at` to retrieval so a training fold cannot use a late intake.
  This archive format handles unchanged share units only.
- **Precomputed controls:** `kind` is the feature ID: `mom`, `trend`, `long`,
  `vol`, `rsi` (period = cut), or `growth`, `margin`, `capital`, `roa`,
  `flow`, `liquidity` (period age 0–450 days). Use `unit="fraction"` except
  `rsi` (`"points"`). Each numeric feature has one evidence object with
  `id`, nonblank `label`, receipt ID as `source`, and matching `value`,
  `period`, `unit`, `available_at`. Only `inputs=[source]` and
  `lag_days=[age]` are optional. Technical publication cannot precede
  the close; accounting period cannot follow publication. Null features
  have no evidence entry.
- **Additional signals:** use `signals.enrich` on the reviewed base. Keep its
  `policy="signals-v1"` evidence, ordered `inputs`, lags, receipts and all
  revision ancestors intact. Do not substitute an unsupported scalar export
  for a derived signal. Validation reruns the signal rules at each cutoff
  and compares the full evidence for each claimed signal, including its
  calculation, unit, input order, period ages and publication.

Use only referenced receipts, including the full revision history. For
each instrument, kind and period, revisions must be consecutive with
strictly increasing publication times and a link to the previous ID.
Use the last eligible revision for scalar observations. Publication ≤
retrieval ≤ cutoff for every input and ancestor; retrieval cannot be in
the future. Outcomes use their separate retrieval boundary. Multiple
decision times can share sources. See the signal guide for event keys,
pre-release consensus and guidance for future target periods.

Keep review rubrics in fictional datasets only. `signal_reason` is reserved
for a [retrospective pilot exclusion](forecast-pilot.md): the archive must
show the security change after the cut and by calendar quarter-end. The
exclude-from-scoring decision does not suppress the original signal, its
preview or its reviewer factors.

In `reconstruction`, validation checks the permissions and hashes of signal
receipts and their ancestors, then replays each `signals-v1` claim. The
feature value and full evidence must match the replay. Only `cash_flow`,
`eps_ttm` and `risk` may use date-only filing dates strictly before `cut`;
retrieval still requires a timestamp. Legacy controls can lack a locator.
Other numeric features need replayable `signals-v1` evidence or the
original pilot's named technical, accounting or risk-section evidence.
The latter must match the symbol, date, units, value and source receipts,
including the price receipt for annual P/E. This checks the recorded
bindings; only reimporting the raw export checks the external file bytes.
Historical fallbacks and unknown outcome timestamps keep their original contract.
Reconstruction does not gain as-of status.

`archive.check_source(s, at)` remains the separate permission and metadata
gate for settlement; settlement quotes need not use the archive close schema.

## Runnable fictional example

Run from the repository root. This exercises the `as_of` validator only;
never register this fabricated example as a real forward observation.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from research.forecast import archive, signals
from research.studies import fingerprint

def observation(key, kind, value, unit, period, stamp, **extra):
    obj = dict(id=key, instrument="DEMO", kind=kind, value=value, unit=unit,
               period=period, available_at=stamp, retrieved_at=stamp, revision=1,
               source="fiction", version="1", locator="demo/" + key,
               rights="use-retain") | extra
    return dict(obj, digest=fingerprint(obj))

def receipt(obs):
    return dict(obs, sha256=obs["digest"], use=True, retain=True)

cut, end = "2026-06-18", "2026-09-30"
start = observation("start", "close", 55, "USD", cut, "2026-06-18T20:01:00Z",
                    basis="as_traded")
finish = observation("finish", "close", 60, "USD", end, "2026-09-30T20:01:00Z",
                     basis="as_traded", retrieved_at="2026-09-30T21:00:00Z")
margin = observation("m", "margin", .20, "fraction", "2026-03-31", "2026-05-01T12:00:00Z")
rate = observation("r", "rate", .03, "fraction", "2026-06-01", "2026-06-02T12:00:00Z",
                   instrument="rate")
key = dict(symbol="DEMO", cut=cut, end=end)
e = dict(id="margin", label="Net margin", value=.20, unit="fraction",
         source="m", period="2026-03-31", available_at=margin["available_at"])
row = dict(key, entered="2026-01-02", known_at="2026-01-02T12:00:00Z",
           price=55, source="start", available_at=start["available_at"],
           features={"margin": .20}, evidence=[e], reason=None)
outcome = dict(key, actual=60, source="finish", available_at=finish["retrieved_at"])
base = dict(version=1, mode="as_of", name="Fictional validator demo", reviewed=True,
            basis="as_traded", sources=[receipt(x) for x in (start, finish, margin)],
            rows=[row], outcomes=[outcome])
data = signals.enrich(base, [rate])
with TemporaryDirectory() as directory:
    root = Path(directory)
    identity = archive.save(root, data)
    restored = archive.load(root, identity)
    assert restored == data
    assert restored["rows"][0]["features"] == {"margin": .20, "macro_rate": .03}
```

The archive ID is the SHA-256 of the canonical file bytes. Load checks it
before parsing, then checks canonical encoding once to reject aliases.
Neither digest authenticates the provider, proves rights or dates, or
recalculates the exported control from underlying filings or price history.
Review the originals, membership, share continuity and completeness separately.
