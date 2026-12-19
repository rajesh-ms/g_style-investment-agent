# G-Style Investment Agent

A local-first research assistant for comparing US equities, testing an investment thesis and checking whether a proposed trade fits an existing portfolio.

Start with fictional `EXAMPLE-01` or a [reviewed local filing archive](docs/filing-import.md). Ask about a saved answer, compare issuers, stress a valuation, check portfolio constraints, track setups, and review forecasts, simulations and model experiments. Local mode requires no model. The optional Copilot bridge can forward a previewed request off-device. There is no brokerage connection or order execution.

One private historical check passed using two annual reports and a non-financial amendment from one US issuer. It verified three comparisons and withheld one before the second report became eligible. This does not establish coverage for other filing layouts. All bundled examples are fictional.

## Run locally

Use Python 3.12, Node.js (tested with 26.14.0) and pnpm 11.25.0. Run the commands from the repository root in PowerShell. Check `python --version` first. If it is not 3.12, use the full path to a 3.12 interpreter for the first command. The initial installation needs network access.

Use pnpm for the web project. Its [dependency override](web/pnpm-workspace.yaml)
excludes Next.js's optional `sharp` image optimizer and the associated native
libraries. The desk uses no optimized images. An npm install ignores this override.
For an existing npm checkout, stop the web server and start with a clean `web/node_modules`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.lock
.\.venv\Scripts\python.exe -m pip check
pnpm.cmd --dir web install --frozen-lockfile
.\web\node_modules\.bin\playwright.cmd install chromium
```

In one terminal, start the local research API:

```powershell
.\.venv\Scripts\python.exe -m uvicorn research.api:app --host 127.0.0.1 --port 8000
```

In a second terminal, start the web app:

```powershell
$env:NEXT_TELEMETRY_DISABLED = "1"
pnpm.cmd --dir web run dev
```

Open [the research desk](http://127.0.0.1:3000). Keep both terminals running. Stop each with Ctrl+C.

Keep both servers bound to loopback. The API and desk proxy accept only
`localhost`, `127.0.0.1` or `[::1]` hosts and check browser writes against
their own origin. These checks do not authenticate other processes on the
same computer. Do not expose the desk through a public tunnel.

## Try the demo

1. Leave the sample question and UTC time in place and select **Ask**. Operating margin rises from 18.0% to 20.0%, a change of +2.0 percentage points. The figures do not establish a cause.
2. Select **Show calculation** to replay the saved run and inspect the two divisions and four source locators. Save the URL with `?run=…` to reopen that exact run after a restart.
3. Select **Report an issue**, enter a fictional note and send it. Reload the saved URL. The receipt persists without changing the answer.
4. Change the decision time to `2026-02-01 14:59:59` UTC and ask again. FY2 is unavailable, so the app withholds the comparison. At `15:00:00` UTC the report is eligible.

The initial question is **How did operating margin change?** Every submission creates a separate run. On a verified answer, try **Why did operating margin change?** in the follow-up box. Review and confirm. The [synthetic sample](fixtures/example-01.json) supplies amounts but no explanation.

## Try archived filings

After installation, use these commands **instead of** the normal API start command. This imports three fictional filing sets and one fictional price feed into a separate practice workspace. Start the web app as above.

```powershell
$env:RESEARCH_DB = ".local/practice/journal.sqlite3"
$env:RESEARCH_ARCHIVE = ".local/practice/filings"
$env:RESEARCH_MARKET = ".local/practice/prices"
$env:RESEARCH_REVIEWS = "fixtures/filings"
$env:RESEARCH_COMPARISON_SETS = "example-02,example-03,example-04"
foreach ($set in $env:RESEARCH_COMPARISON_SETS.Split(",")) {
  .\.venv\Scripts\python.exe -m research.filings import "fixtures/filings/$set/manifest.json" --archive $env:RESEARCH_ARCHIVE
  if ($LASTEXITCODE) { throw "Check the filing archive" }
}
.\.venv\Scripts\python.exe -m research.market import fixtures/market/manifest.json --archive $env:RESEARCH_MARKET
if ($LASTEXITCODE) { throw "Check the price archive" }
$env:RESEARCH_FILING_SET = "example-02"
.\.venv\Scripts\python.exe -m uvicorn research.api:app --host 127.0.0.1 --port 8000
```

Select **Archived filings**. Ask at `2025-05-03 04:59:59` UTC, then at `05:00:00`. **Inspect filings** shows the amendment only in the second run. The change stays +2.0 percentage points. The [operator guide](docs/filing-import.md) explains why.

## Explore the desk

| Workflow | Try this |
| --- | --- |
| [Follow-up](docs/followup.md) | Ask why margin rose for the second example. Inspect the reviewed management quote. Reload without a model call. |
| [Correction lab](docs/lab.md) | Report one claim under a saved follow-up. Compare prompts on fictional controls and withheld cases. Only the owner CLI can change the active version. |
| [Compare](docs/comparison.md) | Choose projected operating margin and test a two-point contraction for A. Inspect the challenge, reply and change of leaders. |
| [Valuation](docs/valuation.md) | Load the example, review and confirm, then change demand or rates while preserving the original price. |
| [Portfolio](docs/portfolio.md) | Check why the issuer cap rules out a purchase after indirect exposure is included. Compare with no change. |
| [Setups](docs/setups.md) | Step through eligible closes and volume. A trigger is not a fill. |
| [Outcomes](docs/outcomes.md) | Follow a trigger into a historical simulation. Resolve a forecast and distinguish its process from its outcome. |
| [Backtest](docs/backtest.md) | Freeze the date partitions, compare training variants and lock a rule for one holdout. Use a fresh practice journal for another exercise. |
| [Learning](docs/learning.md) | Open a saved comparison, compare four protocols and inspect failures, paired changes and separate outcome cohorts. |
| [Forecast Lab](docs/forecast.md) | Compare next-quarter prices, see missed declines, check uncertainty, inspect sources and challenge a forecast without changing its price. |
| [Monthly selection](docs/monthly.md) | Compare momentum, ridge and trees against an equal-weight account. Inspect a saved paper study, fees, exclusions and sensitivity to execution costs. |

The [price importer](docs/market.md) accepts reviewed local exports. A historical reconstruction without original publication timestamps is for private inspection only. Examples exercise the calculation path with explicit fictional timestamps. They are not market-performance claims. No live or scheduled feed runs.

## Verify

Stop your local development servers before a clean install. Playwright uses ports 8102 and 3102 and a fresh fictional archive and database per test under `web/test-results/`. It disables live model credentials. A skipped opt-in test is not evidence of acceptance.

```powershell
$env:NEXT_TELEMETRY_DISABLED = "1"
pnpm.cmd --dir web install --frozen-lockfile
.\.venv\Scripts\python.exe -m pytest -q
pnpm.cmd --dir web run build
pnpm.cmd --dir web run typecheck
pnpm.cmd --dir web run test:e2e
```

To include private checks, set `RESEARCH_ACCEPTANCE_DIR` to the absolute
reviewed filing input directory and `RESEARCH_MARKET_CHECK_DIR` to the
absolute reviewed historical export directory. Both need independent
expectations. See the [filing](docs/filing-import.md) and [market](docs/market.md)
guides. Only set `RESEARCH_MODEL_CHECK=1` if authorized to run multiple
real Copilot calls on fictional material. Run `python -m pytest -q -W error`
in the project environment. Review the reported counts and any skips.

## Start here

| Document | Use it to |
| --- | --- |
| [First implementation plan](docs/superpowers/plans/2026-12-18-first-research-loop.md) | Review the demo’s behavior and acceptance checks. |
| [Archived filing plan](docs/superpowers/plans/2026-12-18-filing-research.md) | Review evidence, cutoff and historical replay checks. |
| [M03–M11 design](docs/superpowers/specs/2026-12-18-research-workflows-design.md) · [Plan](docs/superpowers/plans/2026-12-18-research-workflows.md) | Inspect the approved scope, interfaces and tests. |
| [M12–M17 Forecast Lab](docs/forecast.md) · [Acceptance](docs/forecast-verification.md) | Reproduce the quarterly comparison and check which inputs and results were verified. |
| [M19–M23 monthly selection](docs/superpowers/specs/2026-12-19-monthly-selection-design.md) · [Operator guide](docs/monthly.md) | Rehearse a 500-name contest, inspect the locked comparison and register paper controls separately. |
| [Architecture](docs/superpowers/specs/2026-12-18-investment-research-design.md) | Understand how data, analysts, portfolio rules and verification interact. |
| [Delivery roadmap](docs/roadmap.md) | See what each milestone demonstrates and what blocks it. |
| [Release approval](docs/adr/0001-owner-approved-improvements.md) | Check which decisions belong to the owner. |
| [Domain glossary](CONTEXT.md) | Distinguish facts, forecasts, trade setups and decisions. |

## Privacy

The journal stores runs, snapshots, portfolio inputs, experiments and feedback in `.local/research.sqlite3` unless `RESEARCH_DB` specifies another path. Filing bytes and market archives default to `.local/filings` and `.local/prices` (`RESEARCH_ARCHIVE` and `RESEARCH_MARKET`). Stop the API and back up the journal, reviews and both archives together. Feedback is unverified and append-only. Only the owner may approve a specific improvement for use in future answers.

This repository is public. Use fictional examples in tests, issues and screenshots. Keep private notes, real portfolios, credentials and licensed data outside Git. The journal is not encrypted or authenticated; keep both services on loopback.
