# G-Style Investment Agent

A local-first research assistant for comparing US equities, testing an investment thesis and checking whether a proposed trade fits an existing portfolio.

**Status: planning.** This repository contains the design and implementation plan. There is no runnable application, model connection, market feed or trading integration yet.

## Start here

| Document | Use it to |
| --- | --- |
| [First implementation plan](docs/superpowers/plans/2026-12-18-first-research-loop.md) | Build and verify the first end-to-end research question. |
| [Architecture](docs/superpowers/specs/2026-12-18-investment-research-design.md) | Understand how data, analysts, portfolio rules and verification interact. |
| [Delivery roadmap](docs/roadmap.md) | See what each milestone demonstrates and what blocks it. |
| [Release approval](docs/adr/0001-owner-approved-improvements.md) | Check which decisions belong to the owner. |
| [Domain glossary](CONTEXT.md) | Distinguish facts, forecasts, trade setups and decisions. |

## What the first demo will prove

Ask how a fictional company's operating margin changed. Inspect each source figure, replay the calculation and report a problem. Move the decision time back before the second report was available: the assistant must now decline the comparison. The demo needs neither a model key nor a brokerage account.

Later, specialists can challenge each other's assumptions, but the answer must still point back to the same data. The application may develop and test improvements on its own. **Only the owner may approve a specific change for use in future answers.**

## Privacy

This is a public repository. Keep real portfolios, private feedback, research journals, provider credentials and licensed data outside version control. Use fictional examples in tests, issues and screenshots. The planned local runtime directory is `.local/`; the ignore rules are a safeguard, not an access control.
