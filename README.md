# G-Style Investment Agent

A local-first research assistant for comparing US equities, testing an investment thesis and checking whether a proposed trade fits an existing portfolio.

**M01: offline research demo.** Ask how operating margin changed for the fictional issuer `EXAMPLE-01`. Inspect the four source figures, reopen a saved calculation and report an issue. This deterministic example has no model, market feed or brokerage connection. It does not estimate investment performance.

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

The only supported question is **How did operating margin change?** The calculation button is its follow-up. Every new submission of that question creates a separate run from the [synthetic fixture](fixtures/example-01.json).

## Verify

Stop the two servers first. Playwright starts its own loopback servers on ports 8000 and 3000, with a disposable database under `web/test-results/`. The browser test blocks external page requests.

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
| [Architecture](docs/superpowers/specs/2026-12-18-investment-research-design.md) | Understand how data, analysts, portfolio rules and verification interact. |
| [Delivery roadmap](docs/roadmap.md) | See what each milestone demonstrates and what blocks it. |
| [Release approval](docs/adr/0001-owner-approved-improvements.md) | Check which decisions belong to the owner. |
| [Domain glossary](CONTEXT.md) | Distinguish facts, forecasts, trade setups and decisions. |

## Privacy

Runs, eligible source documents and feedback are stored locally in `.local/research.sqlite3` unless `RESEARCH_DB` specifies another path. Feedback is unverified and append-only. Only the owner may approve a specific improvement for use in future answers.

This repository is public. Use fictional examples in tests, issues and screenshots. Keep private notes, real portfolios, credentials and licensed data outside Git. The journal is not encrypted or authenticated; keep both services on loopback.
