# Offline pilot reconstruction (v1)

Call `research.forecast.pilot.load_pilot(root, breaks)` with a local `Path` and
the operator's reviewed identity-break dictionary, for example
`{"FICT": ["2021-02-03"]}`. An empty dictionary asserts no known breaks.
Keep the input directory, sidecar, receipts and resulting dataset private.
The importer has no downloader, executes no supplied code and reads no
predictions, results, exclusions, grading files or contact configuration.

## Input and provenance

- `yahoo/*.json`: one chart response per instrument. `QQQ` is the benchmark
  only. The quote inventory must match `provenance.jsonl` (`ticker`, `url`,
  `retrieved`, `sha256`). Use the USD quote close, never dividend-adjusted close.
- `company_tickers_exchange.json`: Nasdaq mapping in the original
  `[cik, name, ticker, exchange]` order. Each member needs one mapping,
  matching CIKs in `sec/<symbol>.facts.json.gz` and `.sub.json.gz` and a
  matching submission ticker. Company names are not needed in the output.
- `sec/log.jsonl`: `path`, `url`, `retrieved`, `sha256`. Check the decompressed
  bytes for facts, submissions and available primary documents
  (`<symbol>.<form>.htm.gz`). Match each document path to the submission's
  CIK, accession, form and primary document. No URL is fetched.

The returned reconstruction has `version`, `name`, `mode`, `basis`,
`identity_breaks`, `sources`, `rows` and `outcomes`. Each source has a
relative `id`, `version`, content `sha256` and on-disk `raw_sha256`.
Receipted files also have `locator` and `retrieved`. The mapping and logs
are fingerprinted, not independently authenticated. Pin originals separately
for acceptance. A replacement file **and** a replacement receipt constitute
a different export; this loader cannot authenticate the exporter.

## Dates and compatibility

Start in 2016. Schedule the last session on or before each quarter's 18th
in March, June, September and December. As in the fixed export, include
targets through December 18, 2026 plus the December 18 signal for March
2027. The September 2026 signal is outside that vintage. `cut`, `end`,
`cutoff`, `next_open` and `deadline` come from the shared calendar.
`observed_cut` records the last observation within the scheduled month.
Only the outcome pass can read the target close, recording `observed_end`
when there is a valid last observation within four days of calendar quarter
end. Outcome `available_at` is unknown. Missing and pending targets have
no outcome. A row with a `reason` is an abstention, even if an outcome exists.

The controls take the last 252 positive finite closes among 256 observations,
requiring a valid starting price. Missing closes can move the first retained
date back by up to four observations. A break on that first date is allowed;
a break after it through the signal date invalidates the window.
Compute 63-session momentum,
distance to the 200-close mean, return from index 0 to 230, annualized sample
volatility of 63 log returns, and simple 14-change RSI (50 when flat).

Legacy parity also excludes a break **after** the signal through calendar
quarter-end, including a weekend after the target session. This is a
retrospective exclusion, not information available at decision time. New
imports freeze the features, evidence and gaps first. On rows affected only
by this later exclusion, `reason` preserves the legacy identity abstention
and `signal_reason` preserves the cutoff decision (possibly null). Candidate
prediction must use `row.get("signal_reason", row["reason"])` on these pilot
rows and never train or score on an outcome across an identity break.
An evaluator using only `reason` applies legacy selection to all arms.
Older snapshots without retained cutoff inputs cannot recover them by
clearing the abstention; import a new reconstruction instead.

Acceptance requires an absolute decimal difference **below** USD 0.005
for every eligible starting close, actual and control price. Pending prices
are reconstructed using decimal returns before comparing. Do not round to
cents first. Exclusions must still match the frozen oracle.

Group USD facts from 2014 by filing day, accession and form. Select the
newest period with at least two selected tags, breaking ties by filing day.
Date-only filings must precede the observed signal day. Withhold ambiguous
contexts, periods older than 450 days and rows with fewer than two usable
ratios. `filing`, `accession`, `form` and `period` identify the observation.
Quarterly income is multiplied by four for ROA; operating cash flow uses
365 divided by actual duration. Growth uses the same filing and sales tag.
Missing ratios stay null. No imputation or model fitting occurs here.

## Additional signals

- `signals.technical` receives 85 aligned scheduled closes through the cut,
  including missing observations. It owns `tech_*` and `lag1`–`lag4`
  (four consecutive 21-session returns). No endpoint substitution.
- `fund_cfo_yoy` is the operating cash-flow difference divided by the
  absolute nonzero prior amount. Require the same filing and tag, durations
  within ten days and ends 350–380 days apart.
- `fund_annual_pe` uses the scheduled signal close and latest positive annual
  diluted USD EPS within 450 days. Withhold for a missing scheduled close
  or a split after the EPS period through the signal date. For historical
  reconstruction only, undo the vendor's later split adjustments by
  multiplying the close by each later new-shares/old-shares ratio from the
  receipted quote, once. For example, a stored $50 before a later 2:1 split
  represents $100 in the original units; $5 reported EPS gives 20×.
  Require unique effective dates through the export and receipt date,
  positive finite numerator and denominator, and a consistent `splitRatio`
  when present. An unresolved basis withholds the multiple. Ratios and
  future event dates are not predictive inputs. Never change the stored
  close, controls or outcome. This assumes the export's split history is
  complete; it cannot establish an as-of vintage.
- `text_risk_density` uses the newest eligible Item 1A section with at least
  100 alphabetic tokens. Stop at Item 1B (annual) or Item 2 (quarterly).
  The period-age limits are 450 and 150 days respectively. Count exact
  case-insensitive risk-lexicon-v1 hits divided by word count. This is a
  level, not sentiment or a change between incomparable filings. No section
  means missing, not zero. No filing prose is emitted.

Evidence links derived values to source IDs and periods; `signal_gaps`
records unavailable pilot additions. These inputs cannot establish historical
membership, vintage accuracy, precise publication instants, rights for
redistribution or prospective performance. Do not promote them to as-of
or forward evidence.
