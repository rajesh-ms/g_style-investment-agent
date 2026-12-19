# Delivery roadmap

The plan starts with a reproducible answer, not fourteen integrations. Each row ends in an observable result. The IDs are planning references, not published issues. Dependencies are the minimum prerequisites, not a requirement to ship every preceding row.

**December 19, 2026 · M01–M23 implemented locally on `feat/research-workflows`.**
See the [desk checks](workflow-verification.md), [Forecast Lab checks](forecast-verification.md)
and [monthly rehearsals](monthly.md#local-verification--december-19-2026).
The paper workflow has been tested with fictional observations. Genuine
forward results still require future captures. No release or trading authority is implied.

| ID | Outcome | Blocked by | Demo and acceptance check |
| --- | --- | --- | --- |
| M01 | [Explain one margin change](superpowers/plans/2026-12-18-first-research-loop.md) | None | Inspect four fictional inputs, replay after restart, report a problem, move the cutoff back and see the comparison withheld. |
| M02 | [Archived filings](superpowers/specs/2026-12-18-filing-research-design.md) · [Plan](superpowers/plans/2026-12-18-filing-research.md) · [Private acceptance passed](filing-import.md) | M01 | Reconciled two annual reports for one US issuer. Verified three comparisons, one abstention and zero blocks across the report and amendment cutoffs. Tested withdrawal separately with fictional data. |
| M03 | Answer a natural-language follow-up | M02 | Use one approved model, a structured request and read-only tools. Show the difference between a reported change and management's explanation. A missing source blocks the causal claim. |
| M04 | Test an improvement without changing production | M03 | Reproduce one verified user correction, compare two prompt versions on identical cases and an unseen set, present the diff, and prove rejection, silence and stale approval leave behavior unchanged. Show an approved activation and rollback. |
| M05 | Compare companies with bounded peer review | M03 | Compare three companies on aligned periods. Investigators exchange a challenge and a reply about a disputed assumption. Preserve unresolved dissent and compare quality, time and cost against M03. |
| M06 | Stress a valuation | M05 | Add one licensed end-of-day price source, pin the reference price and compare base and downside cases. Change rates and demand without mutating the original run. Show assumption sensitivity, not a promised return. |
| M07 | Decide whether an investment fits | M06 | Load a local synthetic portfolio and explicit investment policy. Test a proposed allocation, indirect fund exposure and no change. A higher-ranked candidate must lose eligibility when a cap is exceeded. |
| M08 | Track a conditional trade | M06 | Display an end-of-day chart and one explicitly defined setup. Replay a trigger, an expiry and an invalidation. Mismatched volume feeds or stale prices prevent qualification. No orders. |
| M09 | Review forecast and setup outcomes | M08 | Register a forecast before the result, resolve at a fixed horizon against a named benchmark, and show pending, expired, abstained and resolved counts. Distinguish correct process from profitable outcome. |
| M10 | Backtest an explicit selection rule | M07, M08 | Show a reviewed rule, universe and cost model with point-in-time eligibility. Compare with a hand-checked portfolio and benchmark. Reject ambiguity, log all tried variants and reserve an untouched time window. |
| M11 | Review learning across the team | M04, M05, M09 | Attribute verified errors to data, retrieval, reasoning or execution. Compare single-model, parallel and targeted-peer workflows. Present measured gains and regressions for a separate release decision. |

### Forecast Lab

The [design](superpowers/specs/2026-12-19-forecast-lab-design.md),
[implementation plan](superpowers/plans/2026-12-19-forecast-lab.md) and
[operator guide](forecast.md) cover M12–M17.

| ID | Acceptance check |
| --- | --- |
| M12 | Refit all four controls and reconcile the private archive without reading answers into the fit. |
| M13 | Inspect dated accounting, price, macro and text evidence and missing-source reasons. |
| M14 | Compare expanded regression, trees, autoregression, calibration, correction and blend. |
| M15 | Inspect opposing evidence, targeted challenge, reply and remaining disagreement. |
| M16 | Compare matched errors and downside recall; keep holdout and forward cohorts separate. |
| M17 | Run the same study through the CLI and accessible desk, verify replay and reproduce explicitly. |
| M18 | [Forecast integrity](forecast-verification.md#m18-integrity-checks): keep later events out of signals, isolate test periods and verify both outcome and position histories. |

### Monthly selection (M19–M23)

The [monthly experiment](superpowers/specs/2026-12-19-monthly-selection-design.md)
is separate from the quarterly price study. See the [operator guide](monthly.md)
for running the local rehearsal and the remaining real-data requirements.
These acceptance criteria are not historical performance claims.

| ID | Acceptance check |
| --- | --- |
| M19 | Reconstruct dated membership including departures, with an exclusion ledger. |
| M20 | Compare monthly momentum, ridge and trees against complete, mature relative-return cohorts. |
| M21 | Reconcile top-50 and equal-weight accounts, including delayed funding and corporate actions. |
| M22 | Compare paired net returns, uncertainty, costs, delays and negative controls on locked dates. |
| M23 | Register a paper portfolio before execution, then reconcile genuinely subsequent observations. |

**Release rule:** Passing M04 tests is not authorization to activate a candidate.
Only the owner can approve a specific reviewed change.

## What earns another dependency?

| Decision point | First experiment | Adopt only when |
| --- | --- | --- |
| Company data | One permitted source through the facts module; evaluate EdgarTools or OpenBB | Filing timestamps, revisions, units, coverage and rights survive the M02 checks. |
| Model and workflow | One structured tool caller, then a small LangGraph workflow | Recovery, timeouts and bounded collaboration work with the available provider. Keep the simpler path for quick questions. |
| Analytics | SQLite initially; trial DuckDB and Parquet for historical workloads | A measured query or dataset-size problem warrants a second storage path. |
| Simulation | Hand-calculated reference portfolio, then vectorbt | Fills, cash, splits, dividends, costs and final holdings reconcile under the same specification. |
| Advanced research | Compare one additional specialist or retrieval method at a time | The gain survives held-out tests, latency and data costs, and a release review. |

## How to measure progress

- **Every milestone:** Record success, abstention and failure separately. Treat wrong arithmetic, future information, broken material citations, policy overrides and unauthorized activation as blocking failures in the applicable reference cases.
- **Research quality:** Count unsupported material claims, omissions and corrections on reviewed examples. Track coverage alongside accuracy so refusing every question cannot look like improvement.
- **Investment outcomes:** Keep horizon, benchmark, sample size, costs and uncertainty visible. Do not compare a backtest with a live forecast as if they were the same evidence.
- **First learning experiment:** A user reports that an explanation attributed higher margins to pricing without proof. Verify the omission, preserve the original answer, test a candidate that requests attributable evidence and ensure the candidate still answers when a disclosure really does explain pricing.

## Decisions deliberately postponed

Model access, source entitlements and exact operating costs need verification before real connections. Portfolio objectives, limits and trade rules must come from the owner; there are no default investment weights. M23 records simulated fills only. Broker-connected paper trading would require separate approval. Live execution is outside this roadmap.
