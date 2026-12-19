# Correction lab

On the research desk, choose **Sample reports → Ask**, enter **Show the calculation**
under **Follow-up question**, then **Preview follow-up → Confirm follow-up**.
Save the resulting `/?run=<run-id>&study=<study-id>` URL. Under that answer:

1. **Report a claim** → select the exact claim (for example, FY2), category and
   note → **Save report**. The receipt shows the saved text, time and claim
   references. Reload the saved URL after restarting the service to see the same
   history, or **Refresh history** after a local owner action. Follow-ups with
   no claims have nothing to report. Draft notes are in memory only.
2. Reports start **Awaiting owner review**. Replaying a calculation proves
   neither that the criticism is right nor that it is wrong. The owner checks
   the original evidence and records a separate finding. The service checks
   that the cited reference belongs to that replayed claim; it cannot verify
   the owner's reasoning. The report never changes the original answer.
3. To test a specific pricing error, choose **Isolated pricing draft** under
   **Reported claim**, then **Factual error**. This separate draft proposes
   pricing from the sample figures alone. The verifier blocks it; it was never
   part of the published answer. The receipt freezes the draft, verification,
   four references and evidence. After the owner confirms this error (below),
   **Refresh history** and select that receipt. A new candidate uses the
   reviewed case instead of R1. It tests 18 / 100 → 25 / 125, with no supporting
   management statement. R2 still tests a supported pricing attribution.

   For pending, unresolved or unsupported reports, other categories and
   ordinary answer claims, **Fictional pricing experiment** keeps the separate
   recorded R1 mistake (10% → 12%) and R2 control. That receipt is a navigation
   link only. Neither a note mentioning pricing nor confirmation of a calculation
   supplies a pricing label. A later finding never changes a locked experiment.
4. Select **Require direct attribution** or **Withhold all explanations** →
   **Create candidate**. Inspect the change and **Full prompts and locked
   versions**. Each candidate reserves a fresh pair from eight reviewed
   fictional holdout pairs per journal. No recycling, including after a failed
   attempt. Creating another candidate on the same receipt supersedes an
   outstanding review or unused approval. A released prompt stays active.
5. **Preview evaluation → Run offline comparison** runs the recorded mistake
   through a deterministic prompt-policy simulation. It is not a model score.
   For an actual provider evaluation use a fresh candidate, select **Copilot**,
   inspect the eight fictional requests, then **Send fictional requests** only
   if authorized. The configured bridge can forward them off-device. No report,
   study identifiers, original question, holdings, issuer, case IDs, split,
   expected labels or review decisions go to the provider. Both prompts see
   the same fictional evidence and a fixed exercise cutoff. The original
   decision time stays local. Only the exact allowlisted EXAMPLE-01 sample
   facts and availability dates qualify for the isolated draft. Archived
   filings and other inputs cannot supply a provider-bound correction.
   Each request selects one operation, evidence source and proposed claim.
   Model errors are recorded without a fallback. There are no retries within
   the eight-call, 90-second budget. An interrupted run remains started; check
   history before creating a new candidate.
6. Compare the original regression cases and the disjoint holdout separately.
   Material error rate counts unsupported draft attributions per case.
   Coverage counts published supported attributions divided by supported cases.
   Abstention withholds an explanation, not the independently computed figures.
   A block is a verifier intervention. A new error, loss of coverage or failed
   attempt is marked per case. Rates are descriptive for these tiny fictional
   sets, not forward evidence. Unreported token counts and costs remain unknown.
   **Owner finding** links the reviewed case to the receipt. Reopening checks
   the frozen study and parent, owner decision, draft and partition against
   the manifest and regrades saved selections without another model call.

## Local owner only

Access to the installation's OS account and journal is the trust boundary.
Restrict both to the owner. No HTTP route or model tool has adjudication,
decision, activation or rollback authority. Digests identify reviewed evidence;
they are not credentials. Use only an explicitly selected **isolated test
journal** for this rehearsal. Never point a rehearsal at a live database.

From the repository root, with the Python environment active, substitute the
test journal path and values from the receipt and review. For an archived
filing, add `--archive <isolated-archive>` before the subcommand. Avoid
putting private information in shell history. For the **Isolated pricing draft**
only, check all four sample references and verify that the figures show a
margin increase but supply no management attribution. If confirmed, record
one finding using the draft's receipt ID:

```text
python -m research.owner --db <test-db> adjudicate <draft-receipt-id> confirmed --ref "sample:FY2#/operating_income" --reason "The sample figures do not establish a pricing explanation."
```

For a different receipt reporting an incorrect FY2 denominator, the first
command below illustrates a contrary finding. The release commands are
separate owner decisions after evaluation.

```text
python -m research.owner --db <test-db> adjudicate <receipt-id> not_supported --ref <exact-locator> --reason "The cited FY2 denominator agrees."
python -m research.owner --db <test-db> approve <review-digest>
python -m research.owner --db <test-db> activate <same-review-digest>
python -m research.owner --db <test-db> rollback <current-rollback-digest>
```

Other findings: `confirmed`, `unresolved`. Other release decisions: `reject`
or `revise` instead of `approve`. Silence leaves the candidate pending.
Approval alone does not switch prompts. The review digest binds the immutable
candidate, baseline generation, scope, locked manifest and exact evaluation.
The owner command rechecks the source, adjudication, current generation and
release decision under the same SQLite writer lock before activation. A stale
or duplicate action exits nonzero. Refresh history
after activation to obtain the rollback digest for the previous approved
prompt. Rollback advances the generation, so old approvals do not revive.
Only new Copilot follow-ups use the active prompt. No permission to change
methodology, risk limits or trading follows from any of these actions.

For a fully isolated activation, restart and rollback demonstration without
provider traffic, run:

```text
python -m pytest tests/test_lab.py -q -k owner_activation_restart_and_rollback
```

## Integration

- Register `lab.install(router, book)` once after `followup.install` on the
  existing `/desk` router. Resolve `lab.active_prompt(book.journal)` when
  preparing both Copilot preview and submission. Replay reads the stored prompt.
- Import `{ Lab }` from `./desk/Lab` in the desk page. Pass
  `renderClaimFeedback={study => <Lab study={study} />}` to `FollowUp`.
  The component uses `request` with `/api/desk/lab`; there is no new page.
- `GET /desk/lab/history/{study_id}` checks the saved follow-up, receipt
  links, event digests and scores. When `pricing_draft` is present, its
  `pricing-draft` ID is reportable separately from the answer's claims.
  POST `/desk/lab/feedback` takes `study_id`,
  `snapshot_digest`, `claim_id`, `category`, `note`; `/desk/lab/candidates`
  takes `receipt_id`, `strategy` (`attribution` or `figures_only`).
  `/desk/lab/preview` takes `candidate_id`, `mode` (`replay` or `copilot`);
  `/desk/lab/evaluations` also requires the returned `preview_digest`.
  All writes require a unique `submission_id` UUID. Retry the unchanged
  request with that same UUID after a lost response.
- The browser test is `web/tests/lab.spec.ts` and uses the isolated journal
  fixture. The local Python tests exercise the provider contract with transport
  doubles; real bridge acceptance requires the explicitly confirmed model path.
