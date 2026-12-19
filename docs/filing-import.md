# Import and replay an offline filing set

The application never fetches a filing. An operator supplies reviewed documents
on disk. A verified result means the archived amounts and citations reconcile,
not that the software interpreted the business cause or legal scope of a filing.

## Prepare the eight files

Use the [fictional manifest](../fixtures/filings/example-02/manifest.json) as a
schema example. Keep the real manifest, hand calculations and all source bytes
in an ignored folder such as `.local/m02-reference/`. Do not substitute a page
summary, printout or access-denied notice for the original response.

1. Obtain two consecutive calendar-year 10-Ks for one issuer. For each, keep
   the filing index, primary HTML document and extracted XBRL instance. For
   the second year's 10-K/A keep the filing index and primary HTML document.
   Give each file a distinct, plain filename in the manifest folder. Avoid
   symlinks, hard links, directories and alternate spellings.
2. Compute the SHA-256 of each untouched file. Preserve source URLs, accession
   numbers, the ten-digit CIK, full fiscal dates, filing dates, acceptance
   instants with their New York offsets and actual retrieval times. The SEC URL
   must identify the same accession and issuer. Use the filer name and CIK as
   printed together in each filing index. Index filenames may be shortened
   locally; use the listed filenames for the primary and instance documents.

   ```powershell
   Get-ChildItem -File .local/m02-reference | Get-FileHash -Algorithm SHA256
   ```

3. Record lowercase digest strings. Bind each review to `primary_hash`. Record
   a positive review decision only after checking permitted use and retention,
   coverage, timestamp precision, acquisition method and cost. The review is
   an operator assertion, not a digital signature.
4. Identify the current-year column in each consolidated statement of operations.
   `table`, `header_row`, `row` and `column` count from 1 in document order;
   rows count direct table rows (including table sections) and cells count
   actual `td`/`th` elements in the amount row, not rendered positions. A year
   header may span separate currency and amount cells. The importer uses
   `colspan` to align the year with the amount; vertical spans and merged
   amount cells are unsupported. Record the year header,
   first-cell row label, display scale (1, thousand or million), expected
   dollar amount as a decimal string and reviewed XML concept in
   `{namespace-uri}localName` form. Instance values are already in USD.
   Each new instance must identify its own fiscal end with a single SEC DEI
   `DocumentPeriodEndDate` in a consolidated full-year context. A matching
   comparative in a later report cannot stand in for the original statement.
   Segment and comparative contexts are ineligible. Ambiguous or mismatched
   evidence blocks the comparison. An unsupported layout needs separate review.
   A quarterly suffix on the SEC DEI taxonomy version does not change the
   full-year duration requirement.

   If a figure appears both in the statement and in a note, the reviewed
   inline amount must identify exactly one instance fact by ID. The repeats
   must agree in value, context, unit and precision and have distinct IDs.
   The citation includes the statement ID. Do not remove or rewrite repeats.
   Inline amounts must match the statement's scale, instance context, concept
   and unit, including when only one instance fact matches. The supported
   layout uses plain decimal amounts or the 2015 `numdotdecimal` transformation.
   Split signs, separate parentheses, precision overrides and conflicting
   currency cells are rejected. A loss may be shown in parentheses within a
   single plain statement cell.
5. Record the amendment's original accession, unique explanatory-note passage
   and reviewed scope. `non_financial` preserves both original figures.
   `restatement`, `withdrawal` and `uncertain` withhold the comparison once
   the event is eligible. A missing or changed note is not proof of no change.

## Import, enable and disable

From the repository root, with Python 3.12 dependencies installed:

```powershell
.\.venv\Scripts\python.exe -m research.filings import .local/m02-reference/manifest.json --archive .local/filings
```

The command prints the set ID or exits nonzero. Use that ID as
`RESEARCH_FILING_SET` in the API terminal and start the API as described in
the [README](../README.md). `RESEARCH_ARCHIVE` defaults to `.local/filings`.
Only the configured set can be selected. The default question source remains
synthetic. URLs and paths are never accepted from the browser.

To disable new runs from the set, clear `RESEARCH_FILING_SET` in the API
terminal and restart the API. Keep the archive root unchanged. Back up the
SQLite journal and complete archive together while the API is stopped.
`blobs/` stores source bytes by digest; `sets/` holds reviewed manifests and
their `.sha256` checksums. New runs require a matching checksum. It detects
accidental catalog edits, not deliberate replacement of both files.
Changed inputs require a new set ID. Do not edit or delete old blobs. Replaying
a saved URL rechecks its frozen documents, even without the original staging
directory or active catalog entry. A missing or corrupt document produces an
integrity error without republishing the numbers.

**Upgrading an earlier archive:** Do not generate checksums by hand. Reimport
the original reviewed folder to create the checksum if it passes the current
checks unchanged. If the source files changed (including the updated fictional
example), use a new set ID in a separate staging copy of the manifest. Keep
the same archive root for older saved runs. Replay does not require a catalog.

## What the cutoff means

Each filing becomes eligible at 05:00 UTC on the **calendar** day after its
filing date, never before acceptance. Friday filings therefore become eligible
on Saturday. This is a conservative rule for historical reconstruction, not a
claim about when the original document was disseminated. A later amendment
cannot appear in an earlier run. A report missing at the cutoff leads to
abstention; evidence that fails verification is blocked.

## Reconcile independently

Create a private `expected.json` **from the statements**, not from application
output. See the [fictional example](../fixtures/filings/example-02/expected.json).
List revenue and operating income in dollars for the first year, then the
second. `exact` holds both percentages and the unrounded percentage-point
change as fractions. In order, test one second before and exactly at the
second report's eligibility, then one second before and exactly at the
amendment's eligibility. Specify eligible accessions, reviewed scopes and
one-decimal display strings. Only the fourth case includes the amendment.

```powershell
$env:RESEARCH_ACCEPTANCE_DIR = (Resolve-Path .local/m02-reference).Path
.\.venv\Scripts\python.exe -m pytest tests/test_private_filings.py -q -s
Remove-Item Env:RESEARCH_ACCEPTANCE_DIR
```

The private run must pass without skips: three verified cases, one abstention
and no blocks for the reviewed non-financial amendment. Record counts and any
discrepancies in the private worksheet. A fictional rehearsal exercises the
same code but does not satisfy this check. Never publish real data in test
reports, screenshots, issues or commits.
