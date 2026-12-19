# Learning review (M11)

Register `learning.install(router, book, market_root)` before including the
`/desk` router. Use the same StudyBook, archive and shared exception handlers
as comparison, follow-up, lab and outcomes. Mount named `Learning()` without
props at `/?tool=learning`. **Add a link from a saved comparison** to
`/?tool=learning&comparison=<study_id>`. No parent URL is required: pick from
the twelve most recent local comparisons or follow the link to save one. Saved review:
`/?tool=learning&record=<study_id>`.

## HTTP contract

`GET /desk/learning/context` returns `unfinished` (see below), `comparisons` (recent first; study_id,
decision_at, issuers, shock_pp, status), `followups` (study_id, parent_id,
decision_at), `holdouts` (M04 candidates and evaluation summaries), and `outcomes` (the three
groups from [M09](outcomes.md)). This is current journal context, **not**
part of a trial or an input to a model. Null means unavailable, not empty.
M04 links use `/?run=<parent_id>&study=<study_id>`. No release, feedback or
proposal endpoint is registered here.
Each holdout row has `candidate_id, study_id, status, grader, mode, model,
scores`. `scores` is null until evaluated, then the separate M04 `holdout`
summary for `baseline` and `candidate`, including failures. `replay` is a
fictional policy simulation. Never combine it with Copilot results. The
review does not consume a new holdout. The M09 panel flags fewer than two
resolved forecasts as insufficient; no sample size here certifies significance.

`POST /desk/learning/preview` (200), example body:

```json
{
  "comparison_id": "00000000-0000-4000-8000-000000000001",
  "additional_ids": [],
  "repetitions": 2,
  "mode": "copilot",
  "calls": 8
}
```

Use actual saved comparison UUIDs. `additional_ids` defaults to `[]` (up to
two more cases), `repetitions` to 2 (1–4), `calls` to 8 (1–8). `mode`
required: `local` (non-model rehearsal) or `copilot`. The latter may send
data off-device. Preview returns `preview_digest`, normalized `inputs`,
`model`, `version`, `grader`, `budget`, `cases`, `order`, `outbound`.
`outbound` is null or all possible [peer requests](comparison.md) by case
and protocol; repeated exposures and repairs reuse these inputs. No key,
label, feedback, personal outcome, issuer name or source document is sent.

`POST /desk/learning` (201) takes the same body plus `preview_digest` and
`submission_id` (new UUID, identical retry only). Synchronous: allow up to
90 seconds per protocol trial. Returns a StudyBook study of kind `learning`,
parented to `comparison_id`. GET `/desk/studies/{study_id}` and POST
`/desk/studies/{study_id}/replay` return the same receipt, offline. Invalid
shape: 422; missing study: 404; conflicting retry, wrong kind, stale preview
or changed evidence: 409. `result.attempts` counts trials, **not** calls.
`result.trials` follows the displayed order. Each trial includes the peer
ledger, grade and paired difference from `single`. `result.protocols`
summarizes each arm. No failed trial leaves the denominator.

## Interrupted reviews

Before starting the first trial, the journal commits the full confirmed
schedule, including the model, limits, order, cases, prompts and versions.
It then appends a start marker before each protocol invocation and an
outcome immediately after it, including failures. One invocation covers a
whole protocol trial, including any parallel calls and repairs. The journal
stores validated selections and usage, never raw model or exception text.

After a restart, **Unfinished reviews** shows the submission and progress.
`unfinished[]` contains `submission_id`, `inputs`, `model`, `preview_digest`,
`scheduled`, `recorded`, `failures` (recorded only) and `unconfirmed` (the
started slot without an outcome, or null). A trial may still be running.
Opening the journal, inspecting a preview or replaying a study never starts
work. Choose **Preview retry**, check the original inputs, then **Retry
submission**. Keep the same UUID; a new UUID authorizes a separate review.

An identical retry rechecks the schedule, evidence and recorded outcomes
before continuing in order. A changed preview or damaged history returns
409. Recorded trials are never repeated. A started eligible trial without
an outcome counts as `failed` with reason `interrupted`, even if the crash
occurred just before the first call. Only unstarted trials can run. Blocked
cases still make no calls. A completed retry returns the original receipt.
Learning writers share a SQLite reservation on an empty `.learning-lock`
sidecar beside the journal. A busy writer can return 503; retry the same
submission later. Process exit releases the reservation.

New receipts verify their append-only events on read and replay. Older
receipts still replay from their frozen trial records. An interrupted trial
has no recovered exchange, attempts or prompt digest. Its elapsed time and
any unmeasured model usage are null, as are the corresponding totals and
paired differences. Other trials retain their individual measurements.

## Receipt and grading

The study uses the first case's decision time. Each case has its **own**
UTC cutoff, verified through the original comparison on every read. Repeated
IDs are invalid; duplicate snapshot + numeric shock pairs conflict. Use
repetitions for repeated exposures, not as independent observations.

- `result` includes every preview field, `run_id` (submission UUID), `status`,
  `trials`, `protocols` and the totals below. `failed` if any trial failed,
  otherwise `blocked` if any case was ineligible, otherwise `verified` means
  the procedure completed, **not** that a protocol was correct.
- `cases[]`: `study_id, parent_digest, decision_at, snapshot_digest, refs,
  issuers, margins_pct, shock_pp, base, disputed, gap`. The leader arrays are
  the exact comparison's grading labels, not recomputed from displayed
  percentages. `gap` records missing or incomparable data. Such cases block
  every arm with no dispatch. In a mixed preview, that outbound entry is null.
- `order[]`: one-based `case, repetition` and `protocol`. Start with `single,
  parallel, targeted, challenger`; rotate left by case index plus repetition
  index (both zero-based). Every eligible arm uses the same pinned evidence,
  tool, task, model ID and limits. The configured ID is the available model
  version; the bridge does not attest to an underlying weights revision.
- `trials[]`: order fields plus the [peer trial](comparison.md) including
  attempts, exchange, version, prompt digest and usage. `grade` contains
  `selected, missing, cause, finding, covered, abstained, unsupported, dispute,
  resolved`. `baseline_id` is the single trial's run ID for this pair.
  `difference` is trial minus baseline for `covered, failed, unsupported,
  abstained, resolved, calls, tokens, repairs, latency_ms, cost`, null for
  unknowns. `regression` flags lost coverage, a new failure or newly
  unsupported selection; `introduced_error` counts only newly unsupported
  or newly incomplete selections, not failures or abstentions.
- Totals on `result` and each `protocols[protocol]`: `attempts, failures,
  blocked, covered, coverage` (decimal string, covered / attempts),
  `abstentions, unsupported, disputes, resolved_disputes, gained_disputes,
  lost_disputes, introduced_errors, regressions, calls, repairs, tokens,
  latency_ms, cost`. Latency sums the runner's elapsed times. Calls include
  failed attempts and repairs, unknown token totals propagate. No price
  estimate: null for model trials, `"0"` for local or blocked trials.

`scenario-selection/1` grades the union of sealed initial checks unless a
final revision supersedes them. Both scenarios are required, even if one
check would fortuitously pick the stable leader. A dispute is a change in
the leader set. Resolving it means retaining both checks so the verifier can
withhold a unique leader. A lone unique leader contested by the omitted
scenario is an **unsupported selection risk**, not a claim that a model
published a ranking. The tool cannot publish claims. Gains and losses compare
dispute resolution with the matched single trial, including failed attempts.

Attribution describes the observed break, not hidden intent: `data` for a
gap, `execution` for an aborted protocol, `reasoning` for dropping a sealed
check in a partial revision, `retrieval` for a missing check absent from
the initial selection, `unresolved` for a completed abstention. Successful
checks have null cause. Failed partial exchanges remain inspectable but
receive no coverage. No diagnosis is a release decision.

## Real-model acceptance (owner, isolated fictional workspace)

1. Import example-02, example-03 and example-04 in that order. Save local
   comparisons at `2025-05-03T05:00:00Z` with shocks −2 and −0.5 pp. Use
   the actual study IDs, not the comparison submission IDs.
2. Start with **one** case, `repetitions: 1`, `mode: "copilot"`, `calls: 8`.
   Inspect the configured model and full outbound list. Expect only A/B/C
   margins, UTC cutoff, shock, roles/tasks, closed prior choices and the
   `read_margin_scenarios` schema. Check the spending allowance first:
   four trials, at most 32 calls; normally 1 + 2 + 5 + 5 without repairs.
   Do not confirm if any material other than the fictional example appears.
3. Explicitly confirm. Check actual selections, attempts, measured calls,
   tokens (unknown if unreported), elapsed time, failures and unknown price.
   A local run or an unavailable bridge is **not** model acceptance. If
   authorized, repeat with both IDs and two repetitions (16 trials). Check
   the changed order and within-case baseline pairs. Use `calls: 1` to
   exercise exhaustion without dropping the other arms.
4. Disable model access, restart, reopen, replay and retry with the identical
   UUID and body. Expect the original receipt, without calls. A fresh UUID
   with the bridge unavailable must produce a saved failed review. Keep
   receipts private. No review can activate a prompt or authorize a trade.
