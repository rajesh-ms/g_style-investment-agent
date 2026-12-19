# Monthly selection

The monthly desk asks whether a ranking improved a long-only account after
costs. The [quarterly lab](forecast.md) still asks a different question:
how far a predicted price missed the actual close. Neither workflow places
orders, changes an active model or authorizes a release.

## Open a rehearsal

Use the [local setup](../README.md) and the same `RESEARCH_DB` for the
operator and API. Use an isolated practice database. From the repository root:

```powershell
$env:RESEARCH_DB = ".local/monthly-practice/journal.db"
$saved = python -m research.monthly demo | ConvertFrom-Json
$saved.url
python -m research.monthly history
python -m research.monthly read $saved.id
```

Open **Monthly selection** on the desk or append the printed URL path to
the local web address. The read-only page shows trial history, the decision,
daily equity and exact values, rankings, exclusions, simulated fills, estimated
costs, confidence intervals and stress checks. Change the month and ranking
model to inspect a selection. A dash is unknown, not zero. Never interpret
the invented price patterns or their returns as investment evidence.

`demo` uses 12 fictional issuers and 16 monthly decisions. To exercise
the full roster and all three block lengths, use a fresh practice database:

```powershell
python -m research.monthly --db .local/monthly-scale/journal.db demo --count 500 --months 36
```

Each run reserves the dates in its journal. Read the existing record after
a lost response; resubmitting is not a way to refresh or unlock its dates.
If the process has stopped but `history` still shows a running trial, use
`python -m research.monthly interrupt <id>` in the same journal. It refuses
active writers and quarterly records. An interrupted evaluation still
consumes its reserved dates.
Keep the journal together with the `monthly/<database-stem>/` directory
beside it. Losing source bytes prevents verification. Files and observations
are private: do not place them in tracked directories or publish screenshots
of real studies.

Monthly rules version 3 applies overnight actions before sizing, preserves
cash-deferred buys and pairs market returns with account valuation dates.
Versions 1 and 2 remain readable. Do not continue, settle or evaluate an older study under
the new rules. Start a separate study with fresh eligible dates.

## Bring reviewed data

Use the [dataset contract](monthly-data.md). The CLI imports a local UTF-8
JSON object, checks observation digests and revisions, records the import
and keeps the original bytes under their SHA-256. Supply the export path
only to the operator, never the browser. It is the operator's responsibility
to verify capture times, permanent IDs, historical coverage, permissions,
as-traded units and adjustment factors against the source.

```powershell
$data = python -m research.monthly import $reviewedExport | ConvertFrom-Json
$dev = python -m research.monthly develop $data.dataset_id $policyFile | ConvertFrom-Json
python -m research.monthly read $dev.id
$test = python -m research.monthly evaluate $dev.id | ConvertFrom-Json
```

The policy file contains the ordered, consecutive month-end sessions in
`cuts`, the first decision date of each stage (`validation`, `development`,
`locked`) and the integer `size` and `top`. Print a fictional example:

```powershell
python -c "import json; from research.monthly.example import policy; print(json.dumps(policy()))"
```

Use at least two decision months in each pre-test partition. The dates
before validation are for initial fits. The last signal before
each new stage is omitted from selection when its outcome is not yet known.
Training can then use this cohort in a later scheduled refit once every
member has a mature outcome. Ranking features use date-local percentiles.
The target is stock gross open-to-open total return minus the same month's
original equal-weight mean. The untraded gross series is a diagnostic,
distinct from the equal-weight account with fees and residual cash.

Compare momentum with three ridge settings and four boosted-tree settings
on the validation dates. Freeze one per fitted family by mean monthly
net excess and choose the leader and strongest simpler rule in development.
The journal binds settings and dates before fitting. A failed or interrupted
locked trial consumes its claim. Tests of greater costs, delayed fills,
liquidity, shifted starts and best-month removal never replace the
predeclared strategy. The development-only placebo shuffles labels within
each month, preserving actual evaluation outcomes and momentum.
See [execution](monthly-execution.md) and [decision rules](monthly-metrics.md).

## Paper observation

Use an independent local paper journal for the predeclared controls, or
the journal with a passing, eligible candidate. Register after the final
session's 18:00 New York cutoff and strictly before the next session's
09:30 opening. `--previous` identifies the previous **registration**, not
its settlement. Omit it only to start a new series in cash. Use
`--candidate` with an eligible locked evaluation ID, never a model name.
Neither a reconstruction nor a shifted test clock is real-time evidence.

For a genuine `as_of` registration, **finish importing the complete
decision dataset by 18:00 New York time**. The declared retrieval times
must not be in the future. Register once the cutoff is reached. On each
trading day from entry through the exit session, import that session's
reviewed bars after the close and by 18:00 New York time. The latest
session in the export must be that day. A daily export may have empty
`listings`, or it can be a cumulative export. Keep the same permanent ID
coverage for that day's tape, including index bars. The journal witnesses
the session's digest and local receipt time. Backdating a supplier field
cannot replace a missing local capture. This verifies what this installation
received, not the truth of a vendor assertion or the honesty of the local
clock. Protect the machine and the journal.

```powershell
$start = python -m research.monthly import $atCut | ConvertFrom-Json
$entry = python -m research.monthly register $start.dataset_id $cut | ConvertFrom-Json
# Run for each completed session including the eventual exit:
python -m research.monthly import $dailyExport
# At the next decision, before the previous exit auction:
$later = python -m research.monthly import $atNextCut | ConvertFrom-Json
python -m research.monthly register $later.dataset_id $nextCut --previous $entry.id
# After the exit evidence has arrived:
$quotes = python -m research.monthly import $withExit | ConvertFrom-Json
$mark = python -m research.monthly settle $entry.id $quotes.dataset_id | ConvertFrom-Json
$revision = python -m research.monthly import $withCorrection | ConvertFrom-Json
python -m research.monthly correct $mark.id $revision.dataset_id
```

Each registration and settlement export must contain the history needed
to verify its original snapshot. To carry cash and shares forward, the
journal must have a matching daily capture for every session through the
decision close. The exit auction is still pending. Settlement checks that
auction too. Adjacent settlements must agree on the session shared by
one month's exit and the next month's entry, whichever is settled first.
Keep every matched daily export for replay.

A late first price stays missing. A later revision of a captured price
can change a linked correction, never the original settlement or fills.
Cumulative reports use original settlements in the same account chain for
ranking and benchmark statistics. Pending months keep their account paths
without inventing outcomes. The latest-period summary uses the actual
starting equity. A missed registration cannot be backdated.

## Local verification · December 19, 2026

The [plan](superpowers/plans/2026-12-19-monthly-selection.md) was exercised
with the following **fictional** acceptance cases:

- A 36-decision study retained 500 names and selected 50 per rule across
  27 locked months. All four accounts reconciled over 565 daily marks,
  including final liquidation. The three interval lengths and five stress
  diagnostics ran. The rehearsal was not eligible for promotion.
- Two simulated paper months resolved 500 observations each across 43
  distinct daily captures. The shared exit and entry used the same session.
  Reopening the second settlement verified cumulative ranking coverage,
  beta and the unchanged registration. Tests rejected a backfilled carry,
  missing daily archives and attempts to continue under changed rules.
- The production desk loaded the saved study at widths of 320, 390 and
  1,280 pixels. It showed 27 month choices, 500 ranking rows and a working
  parent link. The browser suite also exercises incomplete and empty records.

Run the following after the [repository setup](../README.md). The project
suite includes additional opt-in checks; a skipped test is not a pass.

```powershell
python -m pytest -q -W error -k monthly
npm.cmd --prefix web run test:e2e -- monthly.spec.ts
```

## Limits

The local watchlist is not a historical constituent archive. A single
listing snapshot cannot establish coverage of disappeared companies.
Daily volumes cannot prove opening-auction capacity. The whole-share
$100,000 control targets $200 per name before fees, so expensive shares
may receive zero units. Compare the reported cash weight and ideal gross
benchmark. Original capture, dated issuer mappings, verified inactive
coverage and terminal-event proceeds are prerequisites for a defensible
full-scale claim. No paid data or external services are provisioned.

Previously inspected dates through December 19, 2026 cannot serve as a
fresh real locked period. The shared calendar rejects dates outside its
verified schedule. More verified sessions and actual future observations
will be needed for a 24-month prospective evaluation. There is no background
collector. Neither a rehearsal nor a positive point estimate can promote a
strategy. Only the owner may approve a change under [ADR 0001](adr/0001-owner-approved-improvements.md).
