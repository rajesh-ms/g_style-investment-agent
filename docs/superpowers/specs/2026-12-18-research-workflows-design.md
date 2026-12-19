# Research desk: follow-ups through outcome review (M03–M11)

**Approved by the owner for development and testing through M11, December 18, 2026.** Baseline: `v0.1.0-m02`
(`2e79bd5`). Nothing below is an implementation or release claim.
See the [roadmap](../../roadmap.md), [architecture](2026-12-18-investment-research-design.md),
[glossary](../../../CONTEXT.md) and [approval rule](../../adr/0001-owner-approved-improvements.md).

## Problem and outcome

The investor can verify one historical comparison but cannot ask what explains
it, compare alternatives, explore a change or measure a past decision. Extend
the same conversation through all nine milestones. A reader must be able to
reconstruct each answer with the information available then, challenge one
claim and see whether the challenge improved later answers.

An illustrative exchange, using fictional evidence:

```text
You       Why did EXAMPLE-02's operating margin change?
Answer    10.0% → 12.0% (+2.0 percentage points). [Calculation]
          No eligible management explanation was found. [What's missing]
You       How does that compare with EXAMPLE-03 and EXAMPLE-04?
Answer    [Aligned results] [Disputed assumptions] [Change a scenario]
          Portfolio fit needs holdings and an investment policy.
```

## Approaches

The owner authorized the local GitHub Copilot proxy and, if needed, Azure
through Entra ID. The proposed implementation keeps the existing local Python
service, SQLite journal and Next.js desk. A separate Azure orchestration
service would offer background capacity but add deployment, retention and
identity work before a measured need. A model-only chat would lose independent
arithmetic, replay and policy enforcement. Keep orchestration in Python and
use one provider boundary; revisit infrastructure on measured capacity,
model availability or isolation problems. No cloud resources are required to
start. Do not switch providers silently.

**Readiness check, not application acceptance.** The published M02 baseline
passed 167 Python tests with private acceptance enabled, 14 browser tests,
the production build, type check and dependency check. A standalone request
to the configured Copilot bridge selected the expected read-only operation on
a fictional question using `gpt-6.3-astra`. Propose this as the initial model.
No private data went to the model. An end-to-end model-backed application
journey is still required.

## User stories and acceptance

The numbers below are test cases, never recommended investments or default
owner policy. Each milestone needs a working desk journey, persisted evidence
and a negative case, not just an endpoint or a document.

### M03 — Ask about a saved run

1. As an investor, I can ask a natural-language question about an existing
   comparison so I can distinguish the reported change from an explanation.
   Use the saved run as the authority for issuer, cutoff and facts. A model
   selects a typed, read-only operation for figures, arithmetic, sources,
   management attribution or an unsupported question. Reject unknown tools,
   extra fields, invented references and attempts to change the parent.
2. I can inspect the original passage for a management claim. A reviewer
   binds an excerpt to a filing digest, unique location, issuer, periods,
   availability, metric and supported claim. Extract it again from eligible
   archived bytes. Record the review and the source separately. Attribution
   means management said it; it does not prove causation. Numbers alone,
   another period, an unsupported causal link or a missing passage must
   withhold the attribution while keeping independently verified facts.
3. I can reopen a follow-up without a model call. Store a linked, immutable
   run with typed claims, decisions and references. Verify the parent, source
   locators, calculations and recorded model selection on replay. A changed
   source or assumption creates a new branch, never an edit. Test a supported
   explanation, an unsupported one, embedded instructions, timeouts, bad
   output, wrong-run references, offline replay and a real proxy-backed
   question through the application.

### M04 — Test a correction and control activation

4. I can report a particular claim and see a receipt without altering it.
   Classify the report as preference, factual error, intent or omission.
   Independently adjudicate against frozen evidence. A verified unsupported
   pricing explanation becomes a regression case. Preserve the original
   answer and include a positive control where pricing is supported.
5. As owner, I can compare two versioned prompts on the same frozen cases
   and a separate unseen set. Lock case IDs, expected claims, grader and
   splits before running. Do not expose labels or holdout evidence to prompt
   generation. Show the diff, side-by-side outputs, per-case regressions,
   material error rate, coverage, abstentions, latency and usage. An automated
   suggestion creates a candidate only.
   Prompts affect tool and evidence selection and draft claim proposals.
   Python admits only propositions on the reviewed evidence list and renders
   the final figures and attribution. Grade the draft, verifier interventions
   and published answer separately. Reproduce the original error in an
   isolated recorded draft; never disable verification to show a bad answer.
   A prompt that hides a supported explanation loses coverage.
6. I can approve, reject, request revision or leave pending. A local
   owner-only action outside model tools binds the exact candidate, current
   baseline, scope and evaluation digest, with previous approved version for
   rollback. Recheck these atomically at activation. Test stale, conflicting,
   duplicate, rejected, revised and silent decisions, concurrent activation,
   restart and rollback against an isolated test baseline. Demonstrate that
   a newly created run uses the chosen version and old runs still replay.
   No activation in the owner's live journal follows from a test.

### M05 — Compare three companies

7. I can select three different issuers from a reviewed local catalog and
   compare like fiscal periods, currency, units and methodology at one UTC
   cutoff. Preserve legacy single-set requests. Show missing or incomparable
   inputs, changes and citations per issuer. Distinguish measured business
   quality, assumed valuation and portfolio fit. An unavailable dimension
   cannot be inferred from another. Start with three fictional issuers
   processed by the real importer; support configured reviewed archives.
8. I can see a challenge, a reply and residual disagreement. Give independent
   roles the same pinned evidence and different questions; seal initial work
   before exchange. Each question, challenge, reply or revision carries run,
   snapshot, actor, recipient, claim, references, parent and retry identity.
   Reject cross-run links; deduplicate retries. Revisions preserve originals.
   A challenger tests a disputed margin assumption. Abstain on a ranking if
   the disagreement could reverse it. Show the reversing condition. Benchmark
   against M03 on identical cases, including a failure and budget exhaustion.
   In the fictional comparison, rank by the explicitly selected projected
   operating margin (last verified margin plus disclosed scenario change).
   Report historical change separately. For A at 12% and B at 11%, a disputed
   two-point contraction for A reverses their order; a one-point contraction
   ties them. Show both scenarios and withhold a unique winner when material.
   This is a comparison criterion, not a valuation or investment policy.

### M06 — Stress a valuation

9. I can inspect a pinned end-of-day price and reproduce a per-share cash-flow
   valuation. Admit one licensed US equities price source via reviewed local
   export or permitted provider adapter. Record rights to use and retain,
   cost, coverage, exchange calendar, time precision, provider/feed, currency,
   OHLCV basis, corporate actions, revisions, source hashes and availability.
   Verify identity and consistency at import and replay. A current download
   does not prove historical availability. Reject a price that is unavailable,
   stale for the requested session or incompatible with the share basis.
   Require an actual permitted-source import for acceptance; a fictional
   rehearsal alone is insufficient. Keep provider data out of Git.
   First seek a source with documented permission at no incremental cost.
   If none qualifies, support import of an owner-entitled daily export and
   request the provider and terms before that private check. No subscription,
   acceptance of new vendor terms or data purchase is authorized by this
   design. Unverified historical availability prevents a point-in-time claim.
10. I can change the rate or demand in a linked scenario and inspect every
    changed cash flow and discount factor. Use explicit annual free cash flows
    to the firm, discount rate, terminal growth, net debt and diluted shares.
    Discount year-end flows plus terminal value, subtract net debt, then
    divide by shares. Map a rate shock via explicit rate pass-through and a
    demand shock via supplied annual sensitivities. Show base, downside,
    sensitivity and break-even assumption against the same reference price.
    Missing sensitivities, nonpositive shares or a discount rate at or below
    terminal growth prevent that valuation. No promised return.

### M07 — Check portfolio fit

11. I can load a local portfolio and an explicit policy, see direct and
    fund look-through exposures, and compare a funded hypothetical change
    with no change. Pin holdings, cash, valuations, fund weights and dates,
    funding source, objective, horizon, benchmark, constraints, costs and
    ranking method. Apply cash, concentration and other declared hard limits
    before ranking. Report before/after exposure, concentration, cash, and
    risk under the same downside scenario; explain every veto.
12. I can see why a higher-ranked candidate was excluded. Test a fictional
    $10,000 portfolio with $800 direct and $400 indirect exposure to A,
    a 15% issuer cap and a $500 cash-funded purchase at zero test cost.
    The proposed 17% fails; no change stays at 12%. Cover cap equality,
    double counting, missing fund coverage, stale holdings, insufficient
    funding, tied ranks and missing policy. No change is evaluated even if
    the starting portfolio breaches policy. Never invent personal weights.

### M08 — Track a conditional setup

13. I can inspect a dated, accessible price/volume chart, tabular equivalent,
    trigger, invalidation and expiry, and step through eligible sessions.
    Use the M06 feed, calendar and adjustment basis. A fictional example
    triggers at a close of at least 110 with volume of at least 1,000,
    invalidates at a close of 90 or less, and expires after the third
    eligible session. Evaluate invalidation before trigger, then expiry at
    the final close. Keep terminal states immutable. Stale, missing or
    incompatible observations withhold qualification; never skip a missing
    session to manufacture a later trigger. Replay all paths. No orders.

### M09 — Score predictions and setups

14. I can register a probability, target, named benchmark, start, horizon,
    costs and price rules before an outcome is known. Prevent backdating
    from being labeled forward evidence. Use separate historical simulations
    and prospective records. Resolve once using eligible observations at the
    fixed horizon, with an explicit deadline for missing evidence. Show
    pending, expired, abstained and resolved counts and coverage; later
    corrections are linked events.
15. I can distinguish process quality, calibration and realized returns.
    Compare net returns with the benchmark on matched dates, show Brier score
    and calibration by probability band on resolved forecasts, and report
    setup expectancy, adverse/favorable excursion and drawdown on eligible
    simulated fills. Label voluntary actual observations separately. Include
    sample sizes, costs and time ranges. Test a lucky outcome from a bad
    process, missing prices, ties and premature resolutions.

### M10 — Reproduce a strategy test

16. I can review a versioned rule and complete simulation assumptions before
    execution: dated universe including exits, eligibility, ranking, ties,
    allocation, funding, rebalance calendar, signal cutoff, fill timing, fees,
    slippage, share rounding, dividends, splits, delistings, exits and
    benchmark. Do not run ambiguous specifications. Record all variants,
    including rejected trials, with reasons. Separate fixed-basket
    illustrations from point-in-time universe tests.
17. I can reconcile every order simulation, cash balance, position, dividend,
    cost and final value against an independent hand ledger. Use a fictional
    test rule selecting the highest eligible margin change at month end,
    deterministic ID tie-break and next-session open fills. Test later
    corrections, missing opens, cash limits, split and dividend dates,
    constituents entering and leaving, and no lookahead. Freeze a final
    untouched date interval before tuning; permit only a locked rule to
    consume it. Mark any later exploration as already seen.

### M11 — Review learning across workflows

18. I can attribute a verified failure to data, retrieval, reasoning or
    execution using the evidence chain, preserving unresolved causes. Compare
    one tool-using model, sealed parallel investigators, targeted peer
    questions and a challenger on matched cases with a shared budget. Record
    model/version, cases, exposures, prompts, evidence and grading versions.
    Measure resolved disputes, introduced errors, unsupported claims, coverage,
    abstentions, latency and cost. Report unavailable monetary costs as
    unknown, with measured calls and tokens. Include regressions even when
    aggregate results improve.
    Give the single-model baseline the same instruments, admissible evidence,
    tool capabilities, cutoff, model version, task, grader and resource ceiling
    as its peers. Vary only the collaboration protocol; exclude no failed
    attempts. Record repeated trials and ordering, as well as run-level counts.
19. I can inspect held-out and forward-shadow results separately from simulated
    performance. Show pending and insufficient samples honestly. An experiment
    can propose a change through M04; results never grant release authority.

## Implementation decisions

- Continue with one keyboard-accessible desk. Retain the existing question,
  calculation and feedback flows and saved URLs. Add contextual follow-up,
  comparison, scenario, portfolio, setup, outcome, backtest and learning
  controls to the relevant runs. Preview material inputs before committing
  simulations. Show source, UTC cutoff, limitations, dissent and next actions
  proportionally. Protect drafts, clear stale results, and preserve navigable
  parent/child history. No stream of unverified conclusions.
- Extend the journal with additive, versioned records. Preserve old canonical
  payloads and replay paths. Store immutable input manifests, normalized UTC
  cutoffs, source/assumption versions, algorithm and prompt versions, typed
  claims, evidence IDs, verdicts and bounded usage. Transactions commit before
  publication. Record failed and partial runs. Link revisions; never overwrite
  history. Separate inputs from later outcomes. Verify references and digests
  and recompute deterministic results on read and replay; fail visibly on
  tampering, missing material evidence or unknown versions.
- Use the verified local Copilot Responses interface with one configurable
  model for the first workflow. The proxy can forward requests off-device.
  A server-side adapter supplies only scoped, permitted context. Keep secrets,
  raw holdings, account identifiers, feedback and unapproved source material
  out of requests and logs. Require explicit model mode and a visible preview
  of outbound context; local-only analysis remains available. No browser
  control over provider URLs, credentials, files or executable tools. Only the
  documented local proxy credential may authenticate to its fixed loopback
  endpoint; do not forward credentials on redirects. Treat tool results,
  documents and model output as untrusted data. Never store reasoning traces.
- Bound each collaboration to two peer rounds, eight total calls, 90 seconds
  and at most two repairs within those limits. Cancel on the first exhausted
  limit. Validate every tool schema and permission before dispatch. Never
  let a model execute a write, publish a verdict, calculate money, change
  the grader or override owner policy. Use exact amounts and round only for
  display or explicitly specified settlement. Preserve display units.
- Use separately labeled fictional fixtures for all policy, strategy and
  allocation examples. The owner supplies real methodology and limits before
  real policy use. No default strategy, hosted service, automatic model
  fallback, broker integration, paper trading or live execution. Azure is
  optional only if the local route proves insufficient. Verify subscription,
  region, retention, model access and a spending ceiling before provisioning.
- For M07–M10 expose a bounded rule editor with typed conditions, comparisons,
  ranking and timing options, not executable user code. Save named, versioned
  rules with explicit tie, missing-data and exit policies. Require the
  investor to confirm each real rule and policy before using it. Examples
  exercise the full path only in a labeled test workspace.
- Use server UTC receipt time, a monotonically increasing journal sequence,
  append-only events and locked dataset partitions. Ignore client claims
  about registration time; reject clock regression, prior result ingestion
  and reuse of a consumed holdout. Restrict prospective registration to
  future windows and record the initial evidence digest. This is an audit
  within a trusted single-user installation, not independent proof against
  an administrator who can replace the database or clock. Historical tests
  and simulated clocks cannot be reported as observed forward performance.

## Test and release contract

Build M03 first, then M04 and M05, then M06. M07 and M08 can proceed together;
M09 follows M08, M10 needs M07 and M08, and M11 needs M04, M05 and M09.
Each milestone is a working increment with public-interface red/green tests
at the local import boundary, HTTP run/replay and owner workflows, provider
contract, and browser. Use temporary journals and fictional evidence in CI;
test real provider calls separately with non-sensitive prompts. Require both
positive and refusal paths, retries, cutoff equality and restart. Inspect
desktop and narrow-screen journeys and keyboard access. No milestone is done
if only its isolated math or a mock UI works.

Before completion rerun the Python suite including private reference checks,
production build, type check, browser suite, independent standards/spec
review, real provider and licensed data checks. Reconcile each roadmap row
to observed evidence; report skipped or externally blocked cases explicitly.
Keep credentials, private artifacts and licensed data out of commits, issues,
screenshots and release artifacts. Design approval authorizes development and
isolated testing, not activation of a production candidate or a new release.
Implementation details such as module names, table layout and test helpers
are left to the builder.
