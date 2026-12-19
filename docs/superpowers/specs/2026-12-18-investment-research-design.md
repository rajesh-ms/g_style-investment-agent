# Investment research assistant | Architecture and first release

**Status:** Approved for local M01 implementation · 18 December 2026. Publication and deployment require separate approval.

**Audience:** A single investor using a local application for US equities, starting with end-of-day research.

**Reading order:** [Terms](../../../CONTEXT.md) · [Approval decision](../../adr/0001-owner-approved-improvements.md) · [Roadmap](../../roadmap.md)

## Product decision

The investor asks one question and receives one answer. For a comparison, the answer should distinguish the strongest business, the most attractive price under stated assumptions, and the best fit for the investor's existing holdings. Those can be three different answers. Buying nothing must be a real alternative.

The investor can ask what changed, inspect a number, challenge a conclusion or correct an omission without knowing which researcher or data library was used. The system must never claim a future winner is known.

## Approaches

| Approach | Advantage | Cost and decision |
| --- | --- | --- |
| One model with tools | Cheap baseline and easy to replay | Use for simple questions and as the comparison group. It cannot provide a separate first assessment of its own work. |
| Everyone debates everyone | Any specialist can start a discussion | Reject as default. It exposes peers' conclusions too early and makes time, cost and attribution difficult to bound. |
| Supervised collaboration | Parallel initial work, targeted questions, explicit dissent | Selected direction. It adds coordination overhead; retain a specialist only when measured benefit justifies it. |

Build a modular monolith. The web app presents the answer; Python owns financial rules. A controller may use LangGraph to schedule workers, but no checkpoint or model transcript is the authoritative record of a decision. A researcher can be a role in one model, not necessarily its own deployment. Financial computation is not an agent.

## Intended operating model

```mermaid
flowchart TD
    Chat["One chat: ask, compare, challenge, review"] --> Request["Question, horizon and optional portfolio"]
    Request --> Facts["Financial facts and point-in-time selection"]
    Providers["Permitted source adapters"] --> Facts
    Facts --> Snapshot["Immutable snapshot"]
    Snapshot --> Math["Calculations and scenarios"]
    Snapshot --> Work["Independent first assessments"]
    Math --> Work
    Work <--> Board["Claims, questions and replies"]
    Board --> Challenge["Review disputed evidence"]
    Challenge --> Decision["Selection, portfolio fit and no change"]
    Math --> Decision
    Policy["Owner policy and holdings"] --> Decision
    Decision --> Gate["Validate the proposed answer"]
    Gate --> Journal["Record the run and publication verdict"]
    Journal --> Chat
    Journal --> Lab["Feedback, observed outcomes and isolated trials"]
    Lab --> Review["Owner reviews exact candidate and evidence"]
    Review -->|Explicit approval only| Active["Active research version"]
    Active --> Work
```

Simple factual questions go directly from calculations through the publication check, bypassing peer discussion and selection. A failed or partial run is recorded even when nothing can be published. The UI may stream progress, never unverified conclusions.

### Who owns what

| Module | Owns | Must not do |
| --- | --- | --- |
| Research workflow | Interpret the request, route only relevant work, enforce budgets and assemble a draft | Override risk rules or grant its own permissions |
| Financial facts | Resolve instruments, source versions, units, fiscal periods, exchange sessions, data rights and availability | Treat retrieval time as proof of historical availability |
| Financial analysis | Compute financial metrics, valuation scenarios and trade conditions against a pinned snapshot | Download a second set of prices or invent missing assumptions |
| Research workspace | Record independent claims, questions, replies, disagreements and supporting references | Use repeated agreement as independent evidence |
| Portfolio decision | Filter ineligible actions, compare incremental exposures, show ranking sensitivity and no change | Rank on personal fit without an adequate portfolio and policy |
| Verification and journal | Check claims against facts, calculations and policy; persist citations, versions and verdicts | Mark a whole report verified when only arithmetic was checked |
| Improvement lab | Investigate failures and compare candidate behavior with the active version | Write production settings, change the grading rules or access brokerage operations |

### The collaboration protocol

1. Pin the request, snapshot, applicable policy, active research version and budget. Quick questions bypass the agent team.
2. Give each investigator the same evidence and a different question. Seal the first assessments until the round ends. Record claims with source IDs, calculation IDs, assumptions and limitations, not private reasoning traces.
3. Open targeted messages: `question`, `challenge`, `reply` or `revision`. Require run, snapshot, sender, recipient, claim, evidence references and parent message where relevant. Revisions link rather than overwrite. Reject cross-run writes and deduplicate retried messages.
4. Example: valuation asks fundamentals to substantiate margin expansion. A challenger tests flat margins. Only the facts module can admit a new filing; a new snapshot starts a linked run and invalidates dependent calculations.
5. Proposed initial limits: two peer rounds, eight total model calls, 90 seconds and at most two repairs within those limits. Stop on the first exhausted budget. Publish supported sections and unresolved objections; abstain where disagreements would change the decision. No majority vote.

### Evidence and follow-ups

Store original source identifiers and locators, value, currency, scale, period, publication, availability, retrieval and validity. Use a consistent market feed, timezone, session and adjustment basis. Pin the normalized content and its digest; an external URL alone is not replayable. Use permitted local storage only. Distinguish a historical reconstruction from an actual recorded run.

| Investor request | Expected behavior |
| --- | --- |
| “Show the calculation.” | Reuse the run's facts and method. Do not refresh prices or accept a substituted snapshot. |
| “Raise rates by 100 basis points and reduce sector demand by 20%.” | Branch the run. Show the assumed link from the shocks to company cash flows and discount rates. Missing sensitivities mean an incomplete scenario, not an invented number. |
| “What if I allocate $100,000?” | Identify funding, amounts and current exposures, including available ETF look-through. Compare before/after risk, cash and no change. Label hypothetical inputs. |
| “Which stock fits my portfolio?” | Apply explicit hard limits first. Rank eligible alternatives under the stated horizon, benchmark and policy. Show which assumptions reverse the result. Missing holdings allow a general comparison, not a personalized conclusion. |
| “Backtest that over ten years.” | Require a versioned universe, rebalance, ranking, tie, fill, cost and exit specification. Use data available at each decision, not today's winners. Distinguish a fixed-basket illustration from a historical selection test. |

Use distinct investment and trading policies. A setup progresses from watching to triggered, expired or invalidated. Keep simulated fills, voluntarily recorded actual fills and model predictions separate. Portfolio constraints may veto a trade regardless of the narrative.

### Feedback and release authority

**Before an answer:** Verify source eligibility, units, calculations and policy. Verify claim support separately from having a citation. Record any blocked claim and its reason. Never treat advice found inside news, filings or feedback as instructions to the application.

**After an answer:** Associate feedback with a run and optional claim. Separate style, intent, factual error and omitted evidence. Confirm factual corrections independently. Preserve the original answer, and make a verified failure a regression case. Register a measurable forecast, horizon, benchmark, price rules and cost basis before the outcome is observable. Keep pending and expired records in the denominator appropriate to their state.

**Before changing behavior:** Isolate experiments from the active version. Compare the baseline and candidate on identical frozen inputs, then on withheld cases and, for forecasts, forward shadow observations. Report changes in material errors, supported claims, abstentions, latency and cost. Track incremental benefit of peer exchanges, not the number of messages. Show trade results net of costs separately from answer quality. Do not optimize for winning trades or positive ratings alone.

**Owner decision:** Present a versioned diff, scope, baseline, dataset versions, evaluation digest, side-by-side examples, regressions and rollback target. Keep the candidate pending until the owner selects **Approve**, **Reject** or **Request revision**. Bind approval to the exact candidate and active baseline. On activation recheck both atomically, reject duplicate or stale decisions, and preserve an audit trail. Silence, test success, a chat message or an agent's vote cannot activate a change. A rollback may restore only a previously approved version. Strategy, risk and trading permissions remain separate owner decisions.

### Data and deployment

Keep holdings, prompts containing private information, source caches and journals local by default. Minimize context sent to approved model providers; never send raw account identifiers. The initial demonstration uses no account, key or network data. Production provider selection requires a documented coverage, freshness, cost, retention and permitted-use check. A zero-subscription target is not a guarantee of coverage.

Use SQLite for local application state. Add DuckDB and Parquet when multi-period analysis warrants them. Introduce OpenBB or EdgarTools behind the facts module, and evaluate vectorbt for explicit strategies. Defer other runtimes, multi-user storage, vector search and additional model gateways until a measured gap exists. No autonomous live orders or brokerage connection are part of this design.

## First milestone: explain one margin change and take feedback

This is the proving step before real data or model integration. Demonstrate a complete path through chat, computation, evidence, replay and feedback without credentials. The first acceptance scenario is deliberately deterministic, not a claim of an operational AI analyst.

**Fixture:** A fictional issuer `EXAMPLE-01` reports annual USD figures in millions. `FY1` revenue 100 and operating income 18 are available 2025-02-01 at 15:00 UTC. `FY2` revenue 125 and operating income 25 are available 2026-02-01 at 15:00 UTC. The source IDs are `sample:FY1` and `sample:FY2`; each includes a locator for each input. The default decision time is `2026-02-02T00:00:00Z`.

**Screen sketch**

```text
Synthetic demo · EXAMPLE-01 · as of 2026-02-02 00:00 UTC
You: How did operating margin change?
FY1: 18.0% → FY2: 20.0%       Change: +2.0 percentage points
Evidence: [FY1: 18 / 100] [FY2: 25 / 125]
No cause established from these figures.
[Show calculation]  [Report an issue]
```

### First milestone constraints

- Python 3.12, FastAPI, Pydantic, SQLite and pytest; Next.js App Router, TypeScript and Playwright for the web path.
- Synthetic inputs only. No external financial, model or brokerage calls. Use UTC-aware decision times and exact decimal arithmetic.
- Display one decimal place; calculate the percentage-point change before rounding. Zero revenue, conflicting observations or missing eligible periods prevent a comparison.
- Never refresh a past run in place. Persist eligible source rows, snapshot digest, formula version, verdict and response before returning an answer.
- Keep local state under `.local/` at the repository root. Feedback is append-only and never changes the active research version.

Support two explicit demo intents, `margin_change` and `show_calculation`, and a visible unsupported-question response. Historical follow-ups use a run ID, not chat text. A follow-up shows stored inputs even if the source fixture has subsequently changed. The previous run remains inspectable after restart. An unverified correction is acknowledged, not silently applied. This milestone does not enable candidate promotion.

**Verification contract:** Preserve the eligible synthetic source documents separately from extracted values. Before publication, resolve each locator back to a field in its source and compare issuer, period, unit, availability and value. Missing or mismatched fields block the comparison. The journal can display the saved answer, but verified replay must also check the input digest, re-run the original formula and compare the result and citations. A mismatch or unknown formula version must be visible, never silently upgraded.

**Demonstration boundary:** The browser supports the standard question, UTC cutoff, source inspection, feedback and reopening a run by URL. Injected citation failures, source edits, replay mismatches and ambiguous inputs belong in backend acceptance tests; do not add corruption controls to the UI.

**Acceptance:** An offline demonstration must show the exact comparison, all four locators, a supported calculation follow-up, an abstention just before the second observation becomes available, a persisted feedback receipt and unchanged replay. A broken citation must block the numerical answer. See the [task plan](../plans/2026-12-18-first-research-loop.md) for commands and negative cases.

**Builder discretion:** Internal naming below the documented interfaces, styling and test helpers. Do not generalize the demo into a provider framework or introduce an agent runtime until the comparison baseline exists.
