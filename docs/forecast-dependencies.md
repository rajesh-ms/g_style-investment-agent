# Forecast Lab dependency review · December 19, 2026

**Original dependency review:** defer all five additions. Keep the local importers, bounded review,
hand-checked simulation and SQLite journal with frozen JSON datasets. The
[M17 review](superpowers/specs/2026-12-19-forecast-lab-design.md#dependency-review)
uses the [roadmap gates](roadmap.md#what-earns-another-dependency). None of
these tools is a competing price model. Unidentified candidates remain
unevaluated.

## What was verified

On Windows with Python 3.12.16, 21 selected fictional control cases passed:
2 [pilot](../tests/test_forecast_pilot.py), 8 [signal](../tests/test_forecast_signals.py),
8 [review](../tests/test_forecast_review.py) and 3 [simulation](../tests/test_backtest.py)
cases. The additional measurements below also used synthetic inputs.
No live provider, credentials, private inputs or paid resources were used.

**No external runtime comparison completed.** PyPI release metadata was
reachable. The isolated install stopped at the DuckDB wheel metadata TLS
handshake. Separate requests to the wheel host also failed for OpenBB
Technical, EdgarTools, LangGraph and two DuckDB versions. No candidate
was installed. vectorbt was excluded on license grounds. The version links
below describe published capabilities, not test results. Counts are direct
requirements excluding optional extras, not total installation sizes.

## OpenBB — defer data access and technical cross-checks

[OpenBB 5.0.0](https://pypi.org/project/openbb/5.0.0/) offers provider
adapters; [Technical 2.0.1](https://pypi.org/project/openbb-technical/2.0.1/)
could independently check indicators on the same closes. The full package
declares 24 direct requirements; the separate technical extension declares
four. Each feed also needs a mapping for timestamps, revisions, units and
share basis. Access cost and permitted retention are unknown.

The [pilot](forecast-pilot.md) returned RSI 50 on 252 flat closes and
66.67 on 238 closes at 100 followed by seven repetitions of +2, −1.
In the [signal](forecast-signals.md) tests, a missing 21-session endpoint
withheld both adjacent returns even when the pilot still had 252 valid
closes. Require the same simple 14-change calculation, split-only basis
and gap behavior before using a cross-check. For ingestion, reconcile one
permitted export through the [M02 checks](filing-import.md), including
availability, revisions, units, coverage and rights. Provider eligibility
was not tested.

## EdgarTools — defer filing extraction

[EdgarTools 6.7.0](https://pypi.org/project/edgartools/6.7.0/) exposes
Item 1A text. It could recover comparable passages missed by the
[pilot parser](../research/forecast/pilot_text.py). In a fictional 10-K
with ten risk words, that parser returned density 0.10 for 100 words,
but withheld it for 99 words or a missing Item 1B boundary. The import
test also withheld a same-day filing and rejected a mismatched document.
Separately, annual sections sharing two of four distinct words gave a
change of 0.50; a quarterly/annual pair was ineligible.

The package declares 17 direct requirements including PyArrow. A second
parser also needs reviewed section boundaries and links back to original
bytes. Reconsider if it recovers more manually verified annual pairs
without admitting contents pages, amendments at the wrong cutoff or
incomparable periods. Require the same M02 checks as OpenBB. Extraction
coverage and false matches on actual filings remain unknown.

## LangGraph — defer review orchestration

[LangGraph 1.3.5](https://pypi.org/project/langgraph/1.3.5/) offers durable
workflow state. Resuming after a failed challenge could avoid repeating
sealed assessments. The [native protocol](forecast-review.md) already
completed five simulated calls in order, retained both seals on challenge
interruption, stopped at two repairs, enforced a simulated deadline and
verified receipts offline. Preserving a failed receipt does not prove
automatic recovery.

Six direct requirements plus checkpoint storage introduce a second record
to reconcile with the journal. Retry calls could duplicate spend. Revisit
only after a restart trial with the approved provider proves no repeated
completed calls, unchanged outbound approval and one shared limit of eight
calls, two rounds, two repairs and 90 seconds. Compare elapsed time and
cost against the native path; live cost is unknown. Keep quick questions
on the single caller.

## VectorBT — optional historical comparison

**Follow-up, December 19, 2026:** The local [comparison command](forecast.md#compare-a-saved-reconstruction-in-vectorbt)
now runs VectorBT 1.2.2 via an isolated interpreter. This does not add it
to the desk environment or replace the M10 engine. Fractional units on
split-adjusted bars and no dividends are a different specification from
M10's whole shares and explicit corporate actions. The original trial
below did not test this integration.

[vectorbt 1.2.2](https://pypi.org/project/vectorbt/1.2.2/) describes
signal-based portfolio simulation and fee reporting. It could compare
many rule variants, but declares 18 direct requirements and labels its
license Apache 2.0 **with Commons Clause**. That falls outside this
open-source-only trial. No engine parity or speedup was measured.

The [M10 hand ledger](../tests/test_backtest.py) starts with $100. With
1% slippage and a $1 fee, nine shares at $10.10 leave $8.10. No purchase-day
dividend accrues. A 2-for-1 split gives 18 shares; $0.30 each brings cash
to $13.50. Selling at $4.95 less $1 ends at $101.60; fee-free delisting
at $4 ends at $85.50. Both end with zero shares. An eligible alternative
must match each event, fill, cash balance, cost and holding, not just final
value. Forecast close errors do not require simulated trades.

## DuckDB / Parquet — defer a second storage path

[DuckDB 2.0.1](https://pypi.org/project/duckdb/2.0.1/) could query selected
columns of a derived Parquet history without materializing whole receipts.
The control used the actual [SQLite ledger](../research/forecast/ledger.py),
not a flat SQL table. Each fresh database held one begin event and one
completed JSON result: 40 quarterly labels × four models × fictional names.
Each lookup reopened the ledger, verified the chain, decoded the result and
summed absolute errors for one model on the last date. Error in cents was
the zero-based name index modulo 21, less 10.

| Names | Result rows | Database bytes | Checked sum | Median of 7 warm reads |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 16,000 | 1,073,152 | 510 cents | 16.44 ms |
| 1,000 | 160,000 | 10,387,456 | 5,228 cents | 165.56 ms |

SQLite 3.55.0, one untimed warm-up per size. These are local end-to-end
lookup times, not SQL-only timings, full forecast workloads or a measured
operator delay. A second format costs export time, disk space, schema
maintenance and freshness checks. If real history becomes slow or too
large, compare an indexed SQLite projection against DuckDB over Parquet
on identical verified rows, including rebuild time, bytes and cold reads.
Require matching totals and source digests. Keep the journal authoritative
for holdouts and retries and the [JSON archive](../research/forecast/archive.py)
for dataset identity. Parquet size and query gains remain unverified.
