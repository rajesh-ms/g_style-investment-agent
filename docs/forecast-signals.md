# Forecast signals v1: local observation import

`research.forecast.signals.enrich(data, observations)` returns a separate
version-1 dataset. Use a fresh base dataset for each experiment. The operator
input is one UTF-8 JSON **array of objects**, not a filename in a browser
request. For example, load a reviewed local export with
`observations = archive.decode(Path("fictional-observations.json").read_bytes())`
using `pathlib.Path` and `research.forecast.archive`. All four families use
this same path. Keep licensed data, exports and enriched archives outside Git.
Nothing here downloads, authenticates or grants permission to use a source.

## Runnable fictional example

Run this Python from the repository root. It creates the whole input in
memory. `json.dumps(records)` is the exact local file format.

```python
import json
from datetime import date
from hashlib import sha256
from research.forecast.signals import enrich
from research.market_calendar import sessions

base = dict(version=1, mode="fictional", name="Workshop",
            sources=[dict(id="practice", version="1")], outcomes=[],
            rows=[dict(symbol="DEMO", cut="2026-12-18", end="2027-03-31",
                       price=55, features={}, evidence=[], reason=None,
                       split="A", sector="tools")])

def record(key, kind, value, unit, period, at, **extra):
    r = dict(id=key, kind=kind, instrument="DEMO", period=period, value=value,
             unit=unit, available_at=at, retrieved_at=at, revision=1,
             source="fiction", locator="sample/" + key, version="1",
             rights="use-retain") | extra
    raw = json.dumps(r, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return r | {"digest": sha256(raw.encode("utf-8")).hexdigest()}

days = list(sessions(date(2026, 8, 1), date(2026, 12, 18)))[-85:]
window = dict(period=days[-1], at="2026-12-18T21:05:00Z",
              sessions=days, basis="adjusted")
eps = dict(unit="USD/share", period="2026-09-30", basis="diluted", split="A")
rate = dict(unit="fraction", period="2026-12-14", instrument="rate")
records = [
    record("p", "prices", [50]*84 + [55], "USD", split="A", **window),
    record("b", "benchmark", [100]*84 + [101], "index", instrument="benchmark", **window),
    record("m", "membership", "tools", "sector", "2026-10-01", "2026-10-01T13:00:00Z"),
    record("s", "sector", [100]*84 + [103], "index", instrument="tools", **window),
    record("est", "consensus", 2, at="2026-10-31T17:00:00Z", **eps),
    record("eps", "eps", 2.5, at="2026-11-01T13:00:00Z", **eps),
    record("ttm", "eps_ttm", 5, at="2026-11-01T13:00:00Z", **eps),
    record("first", "rate", .03, at="2026-12-14T19:00:00Z", **rate),
    record("second", "rate", .04, at="2026-12-18T22:00:00Z",
           revision=2, supersedes="first", **rate),
    record("story", "news", "Strong growth", "text", "2026-12-15",
           "2026-12-15T10:00:00Z", event="release"),
    record("call", "transcript", "Weak demand", "text", "2026-12-16",
           "2026-12-16T10:00:00Z", event="briefing"),
]
snapshot = enrich(base, records)
row = snapshot["rows"][0]
f = row["features"]
assert f["macro_rate"] == .04 and f["fund_pe"] == 11 and f["fund_surprise"] == .25
assert abs(f["tech_sector"] - .07) < 1e-12 and f["lag4"] == 0
assert f["text_conflict"] == 1 and f["text_sentiment"] == 0
assert row["signal_gaps"]["macro_inflation"] == "missing"

late = record("third", "rate", .12, at="2026-12-18T22:00:01Z",
              revision=3, supersedes="second", **rate)
assert enrich(base, records + [late]) == snapshot
denied = record("blocked", "news", "Growth", "text", "2026-12-16",
                "2026-12-16T13:00:00Z", event="other", rights="view")
assert enrich(base, [denied])["rows"][0]["signal_gaps"]["text_sentiment"] == "rights"
broken = record("bad", "rate", .15, at="2026-12-17T12:00:00Z",
                revision=3, supersedes="unknown", **rate)
assert enrich(base, [broken])["rows"][0]["signal_gaps"]["macro_rate"] == "revision"
print(json.dumps(row, allow_nan=False))
```

## Observation contract

Use only the fields below. Each record has a unique string `id`, `kind`,
stable `instrument`, ISO day `period`, `value`, `unit`, provider `source`,
local `locator`, string `version`, `available_at`, `retrieved_at`, `rights`,
integer `revision` and `digest`. Use `record()` above to calculate the
lowercase SHA-256 of the whole normalized record excluding `digest`. This
detects a changed export; it does not prove the publisher, dates or license.
Do not include future labels, URLs, instructions or secrets. Store the
reviewed original separately. Eligible text is retained in local sources,
not copied into feature rows.

- `instrument` must match the row's stable `instrument` (defaults to `symbol`
  only when that identifies one issuer throughout), or the specified series
  below. For per-share data also set the row's `split` to a reviewed share
  basis ID. A sector-specific filing tag `sector` requires the same row tag.
- `available_at` is the observed publication time of **this vintage**, not
  the period end. Use `YYYY-MM-DDTHH:MM:SSZ` or `+00:00`, optionally with
  1–6 fractional digits. Publication ≤ retrieval ≤ 22:00 UTC on `cut`.
  A later retrieval cannot retroactively create evidence. Only in
  `reconstruction` may `cash_flow`, `eps_ttm` and `risk` use date-only
  filings, strictly before `cut`; retrieval always needs an instant.
- `rights: "use-retain"` attests reviewed local use and retention.
  Optional `use` and `retain` must both be true if present. An optional
  non-null UTC `expires_at` must be later than cutoff and access time.
- Within `(instrument, kind, period)` and, for news and transcripts, `event`,
  start at 1. Increment by one with a fresh ID, strictly later publication
  and `supersedes` naming the preceding ID. Exact duplicates count once.
  Conflicting releases or missing links block the series. A later vintage
  cannot change a prior snapshot. Never backdate revised macro data.
  Reusing an ID for different records or overwriting a frozen feature is
  an import error. Keep the same series definition across every period.

## Feature policy

Ages below are calendar days from `period` to `cut`, inclusive of the
stated maximum. Use decimal fractions (`0.03` means 3%). The row's
`features` contains numbers, not evidence objects. `signal_gaps` maps
unsupported features to reasons; `reason` remains the base abstention.
Measure coverage as rows with a numeric value divided by all attempted
rows per feature. No eligible export means **unknown**, not a zero signal.

**Fundamentals.** `eps`, `consensus`, `eps_ttm` and `guidance` require
`unit: "USD/share"`, `basis: "diluted"` and matching `split`. Use quarterly
reported EPS and consensus for exactly the same fiscal end. `fund_surprise`
compares with the last estimate retrieved strictly before the first
release. `fund_pe` divides the signal close by positive trailing 12-month
EPS. Both reported periods must be at most 150 days old. `cash_flow` is
quarterly operating cash flow (`USD`, `basis: "quarter"`); `fund_cash_flow`
compares with the exact fiscal end one year earlier, latest age ≤150.
`guidance` is a `[low, high]` pair for an unexpired target fiscal end;
`fund_guidance` compares the latest midpoint, published within 120 days,
with its predecessor for that target. For each change here use
`(new - prior) / abs(prior)`; zero denominators and reversed ranges fail.

**Technical.** `prices` (`USD`, matching `split`), `benchmark` and `sector`
(`index`) contain arrays of positive closes or explicit nulls. Set
`basis: "adjusted"` for split-only prices adjusted **once** to ending
units. Provide corresponding `sessions` containing every XNYS day from
first through `period == cut`. Publish no earlier than close. The final
stock price must equal the row price. Benchmark `instrument` is the row's
`benchmark` ID (default `"benchmark"`). Use the latest `membership` record
(`unit: "sector"`, age ≤365) effective for that issuer; its string value
identifies the sector index and must agree with any row `sector`.

`technical(prices, benchmark)` accepts aligned oldest-first arrays ending
on the same session. The caller supplies the dates and reviewed adjustment;
this numerical function never fills gaps. `lag1` through `lag4` use
consecutive 21-session simple returns, newest first (85 closes for all
four). `tech_benchmark` uses only the benchmark's latest 21-session return,
even if the stock window is missing or too short. `tech_relative` and
enrichment's `tech_sector` require both `lag1` and the respective index
return, which they subtract from `lag1`.
`tech_drawdown` is close / highest of 64 closes − 1.
`tech_vol_change` subtracts prior from recent 21-session population
standard deviations of daily log returns, scaled by √252.
`tech_reversal` is +1 for a negative-to-positive turn, −1 for the reverse,
otherwise 0. Each feature requires its own endpoints or full window.

**Macro.** Set both `kind` and `instrument` to `rate` (age ≤31),
`inflation` (≤75) or `spread` (≤14), unit `fraction`. Supply rate level,
published annual inflation or credit spread, respectively. `macro_rate`,
`macro_inflation` and `macro_spread` use the latest eligible period.
`macro_rate_change` subtracts the preceding distinct period's level
(age ≤62), not a previous revision.

**Text.** `news` and `transcript` take `unit: "text"`, string `event`
ID and English text within 30 days. Split lowercase text into `[a-z]+`
tokens. Count identical token sequences once across feeds, retaining all
input IDs. `lexicon-v1` counts growth, strong, gain, improved, beat, raised
as positive and decline, weak, loss, risk, miss, cut as negative.
`text_sentiment` averages `(positive - negative) / max(1, positive + negative)`
over unique reports. `text_conflict` flags opposing scores; `text_novelty`
is unique sequences / reports, not a claim of semantic originality.
`risk` takes comparable filing sections (`text`, `basis: "annual"`, latest
age ≤450). `text_risk_change` is the fraction of distinct tokens present
in only one of the sections a year apart (Jaccard distance).

**Audit.** Each derived evidence `id` and `label` is the feature key;
`source` resolves to the first input ID, `inputs` lists all direct IDs,
`lag_days` lists signed period ages in that order (negative for future
targets), `period` is the signal day, and `available_at` is the latest
required publication at the supported precision. `policy` is `signals-v1`.
P/E includes `price`; sentiment includes representative IDs and `scores`;
text comparisons name their `method`. `sources` appends used records and
their revision ancestors with `sha256` equal to `digest` and both rights
flags true. No outcome is joined. This example verifies mechanics only:
real source coverage, provider permissions and predictive value are untested.
