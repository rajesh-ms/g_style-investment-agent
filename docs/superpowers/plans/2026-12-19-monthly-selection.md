# Monthly selection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Compare monthly portfolios on dated observations and preserve a distinct prospective paper record.

**Architecture:** Independent pure modules implement the screen, fits, account and scorecards. A local operator joins them chronologically through a journal; the desk can only read saved results.

**Tech Stack:** Python 3.12, NumPy, SQLite, FastAPI, Next.js, pytest, Playwright.

**Spec:** [Approved design](../specs/2026-12-19-monthly-selection-design.md).

## Global Constraints

- Use Ask Matt's test-first implementation and two-axis review with `$ponytail full`.
- Preserve prior studies and URLs. No automatic orders, model activation, paid subscriptions or publication of private observations.
- Use fictional data in Git. Keep real exports outside Git. Only fresh, genuinely observed future months qualify for forward results.
- Run each test red, implement its behavior, rerun green, then repeat. Commit only reviewed paths on the feature branch.

## Review Focus

1. Revised inputs or later departures must not change earlier choices.
2. A missing outcome or a terminal payout must never erase the selected name.
3. Sale proceeds cannot fund same-auction purchases, including after partial fills.
4. Identical test dates under a renamed source must remain consumed after a crash.
5. An injected clock or retrospective observations must never become forward evidence.

## Shared interfaces

Each exchange session is an ISO day. `cut` means the last session of the
decision month, `cutoff` its 18:00 New York instant in UTC. `first` and
`end` are successive monthly first sessions (entry and exit). `days` is
the ordered list from first inclusive through end inclusive. Use JSON-safe
finite numbers, decimal fractions for returns, USD for prices. Permanent
security ID is `id`. Snapshot `members` are ordered by descending liquidity.
All Python modules below live under `research/monthly/`.

Normalized input dataset: `version:1`, `mode` (`fictional`, `reconstruction`,
`as_of`), `name`, `reviewed:true`, `use:true`, `retain:true`, `inactive_covered`
(boolean), `source`, `locator`, `release` (strings), `listings` and `bars`
(arrays). Each observation has `id`, `session` (effective date), `revision`
(int starting at 1), `available_at`, `retrieved_at` (UTC), optional
`supersedes` (previous digest), `digest` (fingerprint of all other fields).
Listings additionally have `issuer`, `symbol`, `sector`, `listed` (bool),
`common` (bool), `us_exchange` (bool), optional `market_cap`. Bars have
`open`, `close`, `volume` (shares), optional `split` (new/old, default 1),
`dividend` (cash per resulting share, default 0), `auction_volume` (shares),
`halted` (bool), `terminal` (`delist`, `merger`, `bankruptcy`) and
`recovery` (cash per resulting share or null). An optional `INDEX` series
contains total-return index levels. Archive the original bytes with SHA-256.
The daily price API receives `bars[session][id]` with those fields. Terminal
events can replace prices. Distinguish a missing mark from a halt.

### Task 1: M19 evidence and M20 inputs

**Files:** `universe.py`, `tests/test_monthly_universe.py`, `docs/monthly-data.md`.
**Interfaces:** `Market(data:dict)`, `window(cut:str)->dict` per above,
`Market.snapshot(cut:str,size:int=500)->dict` with window fields, `members`,
`excluded`, `complete`, `regime` (`positive`, `nonpositive` or null),
`digest`. Members include `id,issuer,symbol,sector,price,liquidity,momentum,recent,volatility,market_cap,available_at`;
`Market.bars(first:str,end:str,through:str|None=None)->dict` inclusive,
where through is UTC. `Market.outcome(snapshot:dict,through:str|None=None)->dict`
with `returns` (by ID), `available_at` (latest retrieval or null),
`complete`, `missing` (IDs), `index_return` (fraction or null). Compute
the gross total return on original units including actions after entry
through the exit open. Freeze original scores separately.

- [x] Check `assert window("2024-12-31")["first"] == "2025-01-02"` and verify early closes, higher-volume class, permanent-ID tie, $5 boundary, full history, late revisions, removal, 500-name scale and unknown recovery.
- [x] `python -m pytest tests/test_monthly_universe.py -q` → missing interface, then PASS after each slice.
- [x] Implement effective listings and as-traded histories with receipt validation, 12-month inputs, 60-session liquidity/volatility, distributions, issuer continuity and coverage. Document schema and missing evidence.
- [x] Commit M19 after running the above checks with warnings as errors.

### Task 2: M20 ranking

**Files:** `ranking.py`, `tests/test_monthly_ranking.py`, `research/forecast/models_tree.py` only if needed.
**Interfaces:** `settings()->dict` mapping model ID to parameters, IDs
`momentum`, `ridge_0.001`, `ridge_0.01`, `ridge_0.1`, `tree_2_50`, `tree_2_150`,
`tree_3_50`, `tree_3_150`. `rank(snapshot:dict,history:list,models:list[str],*,shuffle:int|None=None)->dict`
maps each requested model to an ordered list of `{id,score}` descending;
history entries are `(snapshot,outcome)` pairs. Missing fits yield `[]`.

- [x] Check `assert [r["id"] for r in order] == ["A","B"]` for a tie. Test label maturity and coverage, skipped month momentum, within-date percentile ties, coherent tree depth and round settings, deterministic development shuffles.
- [x] `python -m pytest tests/test_monthly_ranking.py -q` → red then PASS.
- [x] Fit equally weighted complete months only, no future labels, training transformations or target leakage. Keep quarterly model defaults unchanged.
- [x] Commit M20 on green tests.

### Task 3: M21 execution and reconciliation

**Files:** `execution.py`, `tests/test_monthly_execution.py`, `docs/monthly-execution.md`.
**Interfaces:** `initial(cash:float=100000)->dict` with `cash`, `shares` by ID
and stored last prices and liquidity as needed; `intent(state:dict,snapshot:dict,targets:list[str]|None)->dict`
uses only decision information. `execute(state:dict,snapshot:dict,targets:list[str]|None,bars:dict,*,fee:float=1.,slippage_bps:float=5.,delay:int=0,liquidate:bool=False,recovery:float|None=None)->dict`.
Targets are ordered IDs, `None` holds unchanged. Carry the account from
first open through the last close **before** end; only terminal liquidation
includes end open. `recovery` is fraction of last mark for unresolved exits.
Return `state`, `orders` list, `daily` list of `{session,equity}`, `complete`
(bool), `issues` (list of strings), `unresolved_weight`, `gross_return`,
`net_return`, `costs`, `traded`, `unfilled`, `turnover`, `cash_weight`,
`sectors` (weights by sector), `contributions` (P&L in USD by ID), `equity`.

- [x] Check `assert account["state"]["cash"] >= 0` with sale proceeds withheld until next session. Reconcile two accounts by hand. Test limits, gap, volume cap, halt, partial fill, fee-free no trade, split/dividend wealth, deferred buys, terminal payouts and blocked liquidation.
- [x] `python -m pytest tests/test_monthly_execution.py -q` → red then PASS.
- [x] Execute the approved whole-share policy using independent ledger reconciliation including estimated auction evidence and carry. Report gross/net accounting and exposure even on incomplete contests.
- [x] Commit M21 after passing cases.

### Task 4: M22 scorecards

**Files:** `metrics.py`, `tests/test_monthly_metrics.py`.
**Interfaces:** `quality(ranking:list,members:list,returns:dict,top:int)->dict`
returns `rho`, `deciles`, `top_return`, `value_weight_return`, `coverage`;
`summary(periods:list)->dict` consumes chronological execution results plus
`cut,index_return,regime,quality`, returns `total_return,cagr,volatility,sharpe,max_drawdown,recovery_days,beta,annual,worst_month,mean_rho,sd_rho,positive_fraction,deciles` and concentration.
`judge(candidate:list,simpler:list,benchmark:list,stresses:dict,*,invalid:bool=False)->dict`
receives those same period arrays and stress-name → paired mean difference or
null (`double_cost`, `delay` required); return `verdict` (`invalid`, `reject`,
`inconclusive`, `paper`), `reason`, `mean_gain`, `mean_excess`, `intervals`,
`regimes`. Return null metrics when unavailable.

- [x] Test `assert quality(order, members, reverse, 2)["rho"] == -1`, ties, incomplete inputs, daily drawdown and recovery, annualized measures, minimum block support, 5 bp/5 pp boundaries and decision priority.
- [x] `python -m pytest tests/test_monthly_metrics.py -q` → red then PASS.
- [x] Implement date-paired comparisons, deterministic 10,000 moving-block resamples at 3/6/12 months and every decision gate.
- [x] Commit M22 scorecards after focused verification.

### Task 5: Historical experiment and locked evaluation

**Files:** `__init__.py`, `example.py`, `study.py`, `store.py`, `tests/test_monthly_study.py`.
**Interfaces:** `example.dataset(count=12,months=16)->dict` gives deterministic
fictional inputs. `Desk(journal,clock=None).ingest(data)->str`, `.develop(dataset_id,policy)->dict`,
`.evaluate(parent_id)->dict`, `.read(identity)->dict`, `.history()->list`.
The policy defines `cuts`, `validation`, `development`, `locked` as ISO
decision dates (cuts is the entire ordered array); `size`, `top` default
to 500 and 50. Reduced caps are not permitted for as-of real tests.

- [x] Check `assert report["mode"] == "fictional"` and assert future target perturbations preserve all earlier choices. Duplicate date ranges across aliases must fail after claim or interruption.
- [x] `python -m pytest tests/test_monthly_study.py -q` → red then PASS.
- [x] Bind dataset, policy, partition, configuration trials and results in the SQLite journal. Evaluate validation and development without opening future prices. Consume locked trials atomically before fitting. Report all settings and negative controls, cost and delay stresses, shifted starts, liquidity half, best-month removal, payout bounds, ideal benchmark and actual portfolios. Keep non-prospective results clearly labeled.
- [x] Commit after hand calculations and an integrated replay work.

### Task 6: M23 paper and operator workflow

**Files:** `paper.py`, `__main__.py`, `api.py`, `research/desk.py`, `tests/test_monthly_paper.py`, `tests/test_monthly_api.py`, `docs/monthly.md`.
**Interfaces:** `Desk.register(dataset_id,cut,*,previous=None,candidate=None)`,
`Desk.settle(parent_id,dataset_id,*,correction=False)`, and read-only
`GET /desk/monthly`, `GET /desk/monthly/{identity}`. CLI includes
`demo`, `import`, `develop`, `evaluate`, `register`, `settle`, `correct`,
`history`, `read`. No execution triggered by replay.

- [x] Test `assert registered["mode"] == "simulated"` for clock injection, rejection of late, already-seen and repeated months, incomplete evidence, continuing holdings and linked corrections.
- [x] `python -m pytest tests/test_monthly_paper.py tests/test_monthly_api.py -q` → red then PASS.
- [x] Bind forecasts and intent to a server-clock registration, checked before and after calculation. Resolve matching evidence only. Preserve prior scores on correction. Exercise CLI and HTTP with fictional inputs.
- [x] Commit M23 operator workflow.

### Task 7: M23 reports and acceptance

**Files:** `web/app/page.tsx`, `web/app/desk/Monthly.tsx`, `web/app/desk/monthly.module.css`, `web/tests/monthly.spec.ts`, `docs/roadmap.md`, `README.md`.
**Interfaces:** `/?tool=monthly&record=<uuid>` reads the API from task 6.

- [x] Assert `await expect(page.getByRole("heading",{name:"Monthly selection"})).toBeVisible()`; exercise history, error, origin, rankings, portfolio, evidence and verdict at phone and desktop sizes.
- [x] `npm.cmd --prefix web run test:e2e -- monthly.spec.ts` → red then PASS.
- [x] Implement accessible read-only reports, include empty-state operator instructions, document real source gaps and verification.
- [x] Run `python -m pytest -q -W error`, browser suite, build, typecheck and branch review. Commit fixes. Do not promote a simulation to a forward result.
