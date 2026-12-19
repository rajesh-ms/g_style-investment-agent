# Forecast evidence review · v1

Review one **already cutoff-filtered, rights-cleared feature row**, never a
training row or a scored case. The caller verifies the dataset and supplies
the row from the server, not from a browser draft. The review cannot change a
price, probability, eligibility, score or allocation. It measures review
quality, not forecast accuracy. A retrospective model may know later events.

```python
from research.forecast import review

row = {
    "symbol": "FICTION-01", "cut": "2026-12-18", "end": "2027-03-31",
    "price": 123.45, "features": {"mom": 0.12, "growth": -0.08, "margin": None},
    "evidence": [
        {"id": "mom", "label": "Momentum", "value": 0.12, "source": "practice"},
        {"id": "growth", "label": "Growth", "value": -0.08, "source": "practice"},
    ],
    "reason": None,
    "rubric": {"support": ["F01"], "contradiction": ["F06"]},
}
draft = review.preview(row, "local")
# Show the draft and obtain confirmation before calling run.
receipt = review.run(row, "local", draft["preview_digest"])
review.verify(row, receipt)  # None on success; ValueError on mismatch
```

`none` returns just the no-review baseline. `local` is an offline rules
rehearsal. `copilot` requires a separate preview and explicit approval of
that exact digest. The calling service owns authorization, submission
idempotency and durable storage, including interrupted submissions. Save
the original row and receipt; verify them offline without rerunning a model.
Digests detect changes relative to trusted records, not who authored them.

## What the provider can see

`preview` returns `version`, `mode`, `row_digest`, `budget`, `factors`,
`missing`, `outbound` and `preview_digest`. The local digest binds the
entire row, even fields omitted from requests. `outbound` enumerates the
permitted `provider.call_tool` requests, including every possible target
or null and the fixed model, prompt and closed schema. The only runtime
argument added is remaining timeout. Retries reuse the same request.
No symbols, dates, raw numbers from the row, source IDs, document content,
notes, holdings, rubric or row digest are prompt inputs.

`factors` maps row-scoped IDs to `{factor, state, pivot}`. Only the following
server names are eligible, numbered left to right. `state` is `above`, `at`
or `below` the pivot (50 for RSI, zero otherwise). Absent or null features
are listed in `missing`, never imputed. Unknown names are ignored. A row
with a refusal reason, null price or no usable factors sends nothing.

| IDs | Names in order |
| --- | --- |
| F01–F05 | mom, trend, long, vol, rsi |
| F06–F11 | growth, margin, capital, roa, flow, liquidity |
| F12–F15 | lag1, lag2, lag3, lag4 |
| F16–F21 | tech_benchmark, tech_relative, tech_sector, tech_drawdown, tech_vol_change, tech_reversal |
| F22–F25 | macro_rate, macro_rate_change, macro_inflation, macro_spread |
| F26–F29 | fund_surprise, fund_pe, fund_cash_flow, fund_guidance |
| F30–F34 | text_sentiment, text_risk_change, text_novelty, text_conflict, fund_cash_trend |

Local rules treat volatility, rate, inflation, spread and P/E levels, risk
text changes, novelty and conflict as context only. Rising volatility or
rates count against the bull; other directional factors above their pivot
count for it. Below reverses the direction. At the pivot neither side
gets support. Single takes the larger count (bull on ties); a side with
no support abstains. These are rehearsal assumptions, not investment rules.

## Reading a receipt

The receipt adds `status` (`skipped`, `completed`, `abstained` or `failed`),
`reason`, `arms`, `attempts`, `usage` and `digest` to the preview. Compare
these arms on the same row:

- `none`: no assessment or calls.
- `single`: one independent assessment.
- `sealed`: independent bull and bear views. Neither sees any prior answer.
- `challenged`: reuse both seals. The bear challenges the bull's first
  supporting ID, then the bull replies to the bear's leading objection.
  `target` is null for an abstention. Read `challenge` and `reply` alongside
  the original seals; final `views` are in bull, bear order.

Each arm has `status`, `views`, `dissent`, `quality` and `usage`. A view
has `side`, `support`, `contradiction`, `abstain` and `change_if`. Dissent
lists the opposing support IDs when both sides maintain a case. No vote
settles it. Failed arms keep partial views but have no semantic grade.

**Fictional grading only:** author both rubric lists independently before
review, relative to the bullish case. Use unique, disjoint, present factor
IDs, not raw evidence IDs. The grader swaps the lists for bearish views.
`unsupported_claims` counts citations outside the expected list for their
role; `missed_contradictions` counts omitted opposing IDs, including on
abstention. These are counts across final views, not rates. Compare
`abstentions` and `disagreement` separately. Omit `rubric` on real rows:
semantic counts stay null pending independent human annotation. Mechanical
reference checks still run. Never generate annotations from returns or votes.

One shared ceiling covers eight calls, two peer rounds, two repairs and
90 seconds. Five normal calls plus at most two repairs fit below the cap.
`attempts` records turn, repair, called, outcome, validated answer or null,
tokens and elapsed milliseconds. Invalid answers are discarded. A terminal
error stops dispatch and preserves completed arms. `usage` reports calls,
repairs, invalid attempts, provider latency in ms, tokens and cost. Unknown
tokens or cost are null; no calls cost `"0"`. Use top-level totals: the
challenged arm includes the sealed calls, so arm usage is not additive.

To opt in to **only** the fictional bridge test from PowerShell:

```powershell
$env:RESEARCH_MODEL_CHECK = "1"
try {
    .venv\Scripts\python.exe -m pytest tests/test_forecast_review.py::test_live_fictional_review -q
} finally {
    $env:RESEARCH_MODEL_CHECK = $null
}
```
