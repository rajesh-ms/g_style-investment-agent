# Forecast Lab

Open `/?tool=forecast` after following the [local setup](../README.md).
Choose **Fictional quarterly rehearsal**, check the signal dates, **Preview
run** and **Confirm run**. Select a stock, model and quarter. Check the
starting and actual close, signed miss and the uncertainty in
the bear/base/bull range. A pending result has no actual or error. A fallback
close shows its observation date and is excluded from challenger scoring.
The preview counts usable rows for each input, including zero when the
entire selection lacks a requested signal. Inspect
the downside and calibration tables and **Source evidence**. Open a local
review to compare the original, opposing and challenged views. A saved URL
contains only a local receipt ID. Verification does not fit or contact a model.

These are experimental USD **price** forecasts, not trading returns. The
starting price is the closing price at the signal session. The cutoff is
22:00 UTC on the last session on or before the 18th of the quarter's final
month. Target the last session of the following calendar quarter. No interest,
dividends, fees, trades or allocations. Unlike [Outcomes](outcomes.md), a
miss is measured close to close. A lower mean absolute percentage error
(MAPE) is better. Compare the same stocks and dates against unchanged and
combined, not just the largest displayed gain. Evaluate both rising and
falling markets. A narrow band that frequently misses is not reliable.

## Operator commands

Use the project Python 3.12 environment. The default is the desk journal;
`--db` before the command or `RESEARCH_DB` selects a different file. Use
a separate practice database to try the example below.

```powershell
$env:RESEARCH_DB = ".local/forecast-practice/journal.db"
python -m research.forecast catalog
$draft = '{"action":"run","dataset_id":"example","cuts":["2026-06-18","2026-12-18"]}'
$preview = python -m research.forecast preview $draft | ConvertFrom-Json
$preview | Format-List
# Only after checking the preview:
$id = [guid]::NewGuid().ToString()
python -m research.forecast confirm $draft $preview.preview_digest $id
python -m research.forecast read $id
python -m research.forecast reproduce $id
```

Pass `@path/to/draft.json` as a single quoted argument instead of inline
JSON for large drafts. Keep the exact UUID and payload for an uncertain
retry. After a stopped writer, `interrupt <uuid>` marks the outstanding
record interrupted. A fresh attempt needs a fresh preview and UUID.
Interrupted holdouts remain consumed. Reproduction explicitly refits frozen
inputs and compares results, excluding execution timing.

Use `import <dataset.json> [--signals <observations.json>]` for a reviewed
local export. The returned digest is the dataset ID. The archive is beside
the database under `forecast/<database-stem>/`. Back up the journal and
archive together. Do not change the bytes in place. See [evidence and
rights](forecast-archive.md) and [signal inputs](forecast-signals.md).
Neither a change of name nor a re-import makes inspected dates unseen.
Rights, provider identity and the truth of supplied timestamps still require
review. A digest detects a change, not a dishonest source.

`pilot <acceptance.json>` is a separate opt-in, read-only reconstruction
of the original exports. Run it only with local retention permission and
the [pilot directory](forecast-pilot.md). The manifest alongside the files
contains `historical` and `pending` expected counts, `abstentions` as
`[symbol,cut,end]` triples, `breaks` keyed by symbol, and `pins` mapping
`forecast.py`, `replay_year.py`, `forecast.json`, `year-review/verified.json`,
`provenance.jsonl`, `sec/log.jsonl` and `company_tickers_exchange.json` to
their SHA-256 hex digests. Neither Python file runs. The receipt logs
exposure before fitting. On success select the new dataset in the lab.
Do not publish these files or the resulting study. This fixed watchlist
excludes non-survivors and uses potentially revised price histories.

## Other confirmed actions

These use the same `preview` and `confirm` operations. Only `run` and
`review` can be initiated by a browser; file intake and experiment locks
are operator decisions.

- `review`: `parent_id`, `symbol`, `cut` and `mode` (`none`, `local`,
  `copilot`). Check all [permitted requests](forecast-review.md) first.
  Only scoped derived context may leave the machine. Never send real
  evidence without the right to do so. No numerical result can be changed.
- `reserve`: supply `dataset_id` and the sorted, contiguous terminal
  `cuts` before tuning. The model manifest is locked with the dates.
  `holdout` uses the identical selection and `parent_id` of the reservation.
  Research reconstructions cannot be reserved. Treat the separate journal as
  a local safeguard, not independent proof against an administrator.
- `reject`: supply the run selection and a non-sensitive `reason` to
  record a rejected variant. No forecast is produced.
- `shadow`: `dataset_id` and one signal in `cuts`. Requires an eligible
  reviewed as-of dataset, registration from the cutoff until strictly before
  the next session's open, and no target data in the journal. A simulated
  test clock never creates forward evidence.
- `intake`: `parent_id` of a shadow and `observations` for one or more
  pending issuers after the target close. Submit each once by 22:00 UTC
  on the second trading day after the target. Never use a preview as proof
  of receipt. `resolve` confirms the entire group with the same parent
  and the remaining `observations` (or `[]` when already supplied).
  Missing observations expire after the deadline; timely intake is retained.
  `correct` uses the original resolution ID as `parent_id`, a `reason`
  and a new set of observations for the resolved members. The original
  remains available and the correction is not a second trial.

For each settlement supply `symbol`, target `session`, `basis: "as_traded"`,
`close` in positive USD, `action` (`none`, `split`, or unresolved action),
`split` (one or the cumulative new/old ratio), `available_at` in UTC
and a `source` ID. Unresolved actions abstain. For forward intake, resolution
and correction, include the registered `instrument` (the symbol when the
registration has no separate instrument), `version`, `locator` and the true
flags `reviewed`, `use` and `retain`. Set `sha256` to
`research.studies.fingerprint(quote)` on the complete quote **before** adding
`sha256`. Recompute it for a correction. This checks the submitted terms,
including the split ratio, not the publisher's authenticity. Unbound forward
quotes do not qualify. The browser shows the scored group, not the submitted
intake records. There is no background scheduler or automatic registration.

## How to judge the experiment

See [models](forecast-models.md), [metrics](forecast-metrics.md),
[source coverage](forecast-source-coverage.md), [dependency decisions](forecast-dependencies.md)
and the [approved design](superpowers/specs/2026-12-19-forecast-lab-design.md).
The software may correctly conclude that no candidate beats an unchanged
price. Even a promising challenger requires new evidence and a separate
[owner decision](adr/0001-owner-approved-improvements.md).
