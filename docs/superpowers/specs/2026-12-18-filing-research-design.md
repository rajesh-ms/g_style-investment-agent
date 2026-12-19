# M02: Explain an operating margin change from annual filings

**Status:** Owner approved the M02 design and local reference case on 18 December 2026. This document does not authorize a live connection or a release.

**Decision:** Use one locally archived SEC EDGAR filing set for the
first real-company comparison. Keep the synthetic demo as the default.

**Implementation:** [Test-first implementation plan](../plans/2026-12-18-filing-research.md).

## Why this milestone

An investor needs to know both *which filing supplied the number* and *whether
it was available at the decision time*. M01 demonstrated arithmetic and replay.
M02 should demonstrate historical reconstruction from two annual statements and
an amendment, using the same question and without a model.

## Approaches

- **Local filing set (selected).** Import two original 10-Ks, one 10-K/A
  and their EDGAR filing indexes. The documents are fixed and reviewable.
  Someone must assemble and verify the set before using it.
- **Live filing retrieval.** Easier to refresh, but needs access policy,
  availability evidence, rate limiting, retries and local archiving. Defer
  until the historical case reconciles.
- **Aggregated company facts alone.** Convenient for finding numbers but
  insufficient for this demo: the original statement and the amendment's
  explanatory note must be inspectable.

## Investor experience

Keep the [first research loop](../plans/2026-12-18-first-research-loop.md)
unchanged for synthetic runs. Enable a separate **Archived filings** choice
only when an operator has configured an approved local set. Display the issuer,
actual fiscal dates and **Historical reconstruction**. Never fall back to
synthetic numbers for a failed filing request.

The following example is fictional:

```text
Archived filings · EXAMPLE-02 · Historical reconstruction
How did operating margin change?              Decision time (UTC)
Year ended 2023-12-31: 10.0% → 2024-12-31: 12.0%   +2.0 percentage points
Show calculation  |  Inspect filings  |  Report an issue
Amendment reviewed: the operating statement did not change.
```

Only show the amendment after it becomes eligible. Show each division, all
four citations, the cutoff rule and the evidence for the amendment decision.
The comparison does not establish a cause or recommend a trade.

## Source and storage boundary

Use exactly one US issuer, two consecutive calendar fiscal years with USD
statements, and one amendment that explicitly leaves the financial statements
unchanged. The owner reviews the proposed issuer and permitted use before
import. The reference set and hand reconciliation stay under ignored `.local/`.
Only fictional examples, tests and documentation enter Git.

The operator supplies an immutable manifest with an opaque set ID, issuer name
and CIK, target periods, document roles, accessions, SEC archive URLs, local
relative paths, SHA-256 digests, retrieval instants, filing dates, acceptance
timestamps and availability rule. Include the immutable primary documents,
filing indexes and the SEC-extracted XBRL instance for each original report.
Bind each amendment to its original accession and the reviewed explanatory note.
Reject unexpected paths, missing files and digest or identity mismatches. The
browser supplies a set ID, never a path or a URL. Do not execute filing content.

Before the private demonstration, record the source's permitted use and
retention, coverage, date precision, acquisition method and cost. If any
required check is missing, do not enable the set. No live downloads, refresh,
provider credentials, broker, personal holdings or candidate activation.

**Responsibilities.** After source approval the implementer prepares
the private reference set from the public archive, outside the application.
Before importing, the reviewer records the human-readable statement row and
amount for each fact and the amendment classification, with a locator into the
explanatory note. Bind each reviewed mapping to the exact document hash. The
application independently checks the hashes, existence of the mapped rows and
note, XBRL identity, context, units and amounts against the reviewed entries.
It does not infer the meaning of free-form amendment text. Describe this as
reviewed scope and verified numbers, not an automated legal interpretation.

## Selection and calculation

1. Preserve acceptance, filing date, retrieval and availability separately.
   For this historical demo use a conservative eligibility boundary of
   **05:00 UTC on the calendar day after the filing date**, never earlier
   than acceptance. This is a policy for the demo, not a claim about the
   first public dissemination instant. Reject missing or contradictory dates.
2. Compare at full timestamp precision, including equality. Exclude future
   reports and amendments before resolving conflicts. Do not save ineligible
   rows, their contents or their hashes in the run.
3. Resolve each annual value against its own original filing, not a comparative
   column in a later filing. Require the expected issuer, matching full-year
   duration, consolidated context without segment dimensions, USD unit and
   the reviewed concepts for total revenue and operating income. Preserve
   values in USD; apply scale exactly once. Do not use profit attributable to
   shareholders or automotive-only sales.
4. Attach accession, fiscal dates, concept, context, unit, original amount,
   statement row, document digest and a resolvable local locator to each fact.
   Independently verify citations against the frozen instance and reconcile
   against the reviewed human-readable statement values. Block ambiguous or
   invalid evidence, such as a duplicate field in a single document or a
   citation mismatch. Abstain when independently valid eligible observations
   disagree without a known supersession, a required period is unavailable
   or revenue is zero. Neither outcome may include comparison numbers.
5. Reuse the exact ratio calculation and round only after subtraction. The
   filing path gets its own evidence version. Do not weaken the synthetic
   issuer check or reinterpret existing records.

## Amendment and replay

An eligible, reviewed non-financial amendment adds an event and a citation to
the snapshot. It does not displace any of the four original values. A financial
restatement, withdrawal or uncertain scope blocks the affected comparison from
that instant. Resolving replacements is a later capability. Never treat the
absence of numbers in an amendment as proof that it is irrelevant.

Create a separate run for each request. Bind the normalized UTC cutoff,
availability policy, eligible document digests, amendment decisions and
extraction version into the manifest digest. Store permitted source bytes in
a local content-addressed archive. Replay uses only those bytes and the pinned
versions: resolve citations, recompute, compare the whole answer, then return
the verdict. Missing bytes, changed evidence or unknown versions must produce
a visible integrity failure without metrics. Saved synthetic runs and feedback
receipts must remain readable after upgrading.

## Acceptance checks for test-first implementation

- Use the existing HTTP run, replay and feedback interfaces plus the browser
  journey and a local import boundary. Preserve existing M01 request defaults.
- With fictional statements, reject wrong CIK, segment data, the wrong annual
  context, duplicate conflicting values, currency mismatch and incorrect scale.
  Distinguish an unavailable period from evidence that fails verification.
- One second before the second report's eligibility, withhold the comparison.
  At the boundary and at an equivalent offset, verify all four inputs.
- Compare instants before and at the amendment boundary. Verify the change in
  the eligible document list and unchanged numbers. A separate synthetic
  withdrawal must withhold the later answer without altering the earlier run.
- Reopen after restart with the import folder unavailable. Corrupt the archived
  instance and confirm replay fails. Check that old M01 links still work.
- Privately reconcile all four real figures, ratios and the unrounded change
  by hand, then match them against the application output. Record the number
  of verified, abstained and blocked cases separately. No live-source claim
  follows from this historical demonstration.

The implementation may choose parsing helpers, the archive layout and styling.
The scope remains [M02](../../roadmap.md) and the [owner approval decision](../../adr/0001-owner-approved-improvements.md)
remains in force.
