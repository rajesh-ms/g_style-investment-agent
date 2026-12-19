# G-Style Investment Agent

A local-first research assistant for comparing US equities, testing an investment thesis and checking whether a proposed trade fits an existing portfolio.

**Offline operating-margin research.** Start with fictional `EXAMPLE-01` or enable a [reviewed local filing archive](docs/filing-import.md). Inspect the four source figures, reopen a saved calculation and report an issue. No model, market feed or brokerage connection is used.

One private historical check passed using two annual reports and a non-financial amendment from one US issuer. It verified three comparisons and withheld one before the second report became eligible. This does not establish coverage for other filing layouts. All bundled examples are fictional.

## Run locally

Use Python 3.12, Node.js (tested with 26.14.0) and npm. Run the commands from the repository root in PowerShell. Check `python --version` first. If it is not 3.12, use the full path to a 3.12 interpreter for the first command. The initial installation needs network access.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.lock
.\.venv\Scripts\python.exe -m pip check
npm.cmd --prefix web ci
.\web\node_modules\.bin\playwright.cmd install chromium
```

In one terminal, start the local research API:

```powershell
.\.venv\Scripts\python.exe -m uvicorn research.api:app --host 127.0.0.1 --port 8000
```

In a second terminal, start the web app:

```powershell
$env:NEXT_TELEMETRY_DISABLED = "1"
npm.cmd --prefix web run dev
```

Open [the research desk](http://127.0.0.1:3000). Keep both terminals running. Stop each with Ctrl+C.

## Try the demo

1. Leave the sample question and UTC time in place and select **Ask**. Operating margin rises from 18.0% to 20.0%, a change of +2.0 percentage points. The figures do not establish a cause.
2. Select **Show calculation** to replay the saved run and inspect the two divisions and four source locators. Save the URL with `?run=…` to reopen that exact run after a restart.
3. Select **Report an issue**, enter a fictional note and send it. Reload the saved URL. The receipt persists without changing the answer.
4. Change the decision time to `2026-02-01 14:59:59` UTC and ask again. FY2 is unavailable, so the app withholds the comparison. At `15:00:00` UTC the report is eligible.

The only supported question is **How did operating margin change?** Every submission creates a separate run from the selected source. Without a configured archive, the [synthetic fixture](fixtures/example-01.json) is the only source.

## Try archived filings

After installation, use these commands **instead of** the normal API start command. This imports the bundled fictional reports, not real company filings. Start the web app as above.

```powershell
.\.venv\Scripts\python.exe -m research.filings import fixtures/filings/example-02/manifest.json --archive .local/filings
$env:RESEARCH_FILING_SET = "example-02"
.\.venv\Scripts\python.exe -m uvicorn research.api:app --host 127.0.0.1 --port 8000
```

Select **Archived filings**. Ask at `2025-05-03 04:59:59` UTC, then at `05:00:00`. **Inspect filings** shows the amendment only in the second run. The change stays +2.0 percentage points. The [operator guide](docs/filing-import.md) explains why.

## Verify

Stop your local development servers before a clean install. Playwright uses ports 8102 and 3102 and a fresh fictional archive and database per test under `web/test-results/`. The private acceptance test skips unless `RESEARCH_ACCEPTANCE_DIR` is set. A skipped private test is not evidence of real-data acceptance.

```powershell
$env:NEXT_TELEMETRY_DISABLED = "1"
npm.cmd --prefix web ci
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd --prefix web run build
npm.cmd --prefix web run typecheck
npm.cmd --prefix web run test:e2e
```

## Start here

| Document | Use it to |
| --- | --- |
| [First implementation plan](docs/superpowers/plans/2026-12-18-first-research-loop.md) | Review the demo’s behavior and acceptance checks. |
| [Archived filing plan](docs/superpowers/plans/2026-12-18-filing-research.md) | Review evidence, cutoff and historical replay checks. |
| [Architecture](docs/superpowers/specs/2026-12-18-investment-research-design.md) | Understand how data, analysts, portfolio rules and verification interact. |
| [Delivery roadmap](docs/roadmap.md) | See what each milestone demonstrates and what blocks it. |
| [Release approval](docs/adr/0001-owner-approved-improvements.md) | Check which decisions belong to the owner. |
| [Domain glossary](CONTEXT.md) | Distinguish facts, forecasts, trade setups and decisions. |

## Privacy

The journal stores runs, eligible synthetic documents, filing snapshots and feedback in `.local/research.sqlite3` unless `RESEARCH_DB` specifies another path. Archived filing bytes and catalog checksums live separately in `.local/filings` unless `RESEARCH_ARCHIVE` specifies another path. Stop the API and back up both together. Feedback is unverified and append-only. Only the owner may approve a specific improvement for use in future answers.

This repository is public. Use fictional examples in tests, issues and screenshots. Keep private notes, real portfolios, credentials and licensed data outside Git. The journal is not encrypted or authenticated; keep both services on loopback.
