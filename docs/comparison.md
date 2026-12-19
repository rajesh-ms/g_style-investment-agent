# M05 comparison contract

Call `research.comparison.install(router, book, set_ids)` once before mounting
the `/desk` router. `set_ids` is the server's tuple of approved archive IDs.
Use the shared StudyBook read/replay routes and desk exception handlers.

## Desk

`GET /desk/comparisons/catalog` → `{"sets":[{"set_id":"example-02","issuer":"EXAMPLE-02","periods":["2023-12-31","2024-12-31"]}]}` (one entry per configured reviewed set, in order).

`POST /desk/comparisons/preview` (200) requires the following JSON. Order
defines A, B and C. The base assumes no change; only A moves in the disputed
case. Use decimal **strings** in percentage points, up to six fractional
digits, −100 through 100. Use an explicit offset or Z.

```json
{
  "set_ids": ["example-02", "example-03", "example-04"],
  "decision_at": "2025-05-03T05:00:00Z",
  "criterion": "projected_operating_margin",
  "shock_pp": "-2.0",
  "protocol": "challenger",
  "mode": "local"
}
```

`protocol`: `single | parallel | targeted | challenger`. `mode`: `local |
copilot`. Response: `{preview_digest: string, model: string|null, outbound:
object[]|null, rows: Row[], decision_at: string, reason: string|null}`.
Show the entire outbound list before confirmation. These are the possible
`provider.call_tool` inputs (excluding remaining timeout), **not** a count
of calls. Later turns depend on a closed choice from earlier turns. Repairs
repeat the same input. No outbound data for local or ineligible runs. Copilot
may forward data off-device. Local uses deterministic rules, not a model.

`POST /desk/comparisons` (201) takes **the same fields** plus
`preview_digest` from preview and `submission_id` (fresh UUID; reuse only
for identical retries). Return shape below in TypeScript notation. GET
`/desk/studies/{study_id}` and POST `/desk/studies/{study_id}/replay` return
the same study offline. No client-supplied messages or provider settings.
422 for invalid request, 409 for evidence/identity conflicts, unknown set,
stale preview or conflicting retry. Missing or incomparable figures and
provider failures are saved with no winner.

```ts
type Row = {
  set_id: string; issuer: string; periods: string[]; unit: "USD";
  status: "verified"|"blocked"|"abstained"; reason: string|null;
  fy1_pct: string|null; fy2_pct: string|null; delta_pp: string|null;
  base_pct: string|null; disputed_pct: string|null;
  citations: string[]; sources: {accession:string; url:string; available_at:string}[]
}
type Scenario = {winner:string|null; leaders:string[]; margins_pct:string[]}
type Usage = {calls:number; repairs:number; tokens:number|null; latency_ms:number; cost:"0"|null}
type Message = {
  id:string; run_id:string; snapshot_digest:string; retry_id:string;
  actor:string; recipient:string; parent_id:string|null; refs:string[];
  kind:"initial"|"question"|"challenge"|"reply"|"revision";
  claim:string; text:string; round:number
}
type Study = {
  study_id:string; kind:"comparison"; parent_id:null; parent_digest:null;
  decision_at:string; created_at:string; snapshot_digest:string;
  status:"verified"|"abstained"|"blocked"|"failed";
  result:{
    status:Study["status"]; reason:string|null; rows:Row[];
    criterion:"projected_operating_margin"; shock_pp:string;
    base:Scenario|null; disputed:Scenario|null; winner:string|null;
    dissent:string|null; reversal:string|null; material:boolean;
    business_quality:string; valuation:string; portfolio_fit:string;
    mode:string; model:string|null; protocol:string; usage:Usage;
    exchange:Message[]; run_id:string; evidence_digest:string
  }
}
```

Winners and leaders are **issuer names**, margins follow input order.
`winner` is null on ties or a changed leader, including a −1.0 pp tie
or −2.0 pp reversal for EXAMPLE-02 (12%) vs EXAMPLE-03 (11%). Display
`base`, `disputed`, `reversal`, `dissent` and historical changes separately.
`run_id` is the submission UUID; message snapshot digests identify the
common pinned evidence, not the enclosing StudyBook receipt. Render messages
as plain text. Source entries may include further filing metadata.

The comparison uses the exact FY2 operating income / revenue ratio, not
the rounded historical display. `fy1_pct`, `fy2_pct` and `delta_pp` use
the filing engine's one decimal place. Scenario margins and the threshold
display up to six decimal places. A fiscal-period mismatch blocks ranking;
a missing period causes abstention. `reason` may also describe a material
tie or reversal: both scenarios remain available for those runs.

## Matched trials (M11)

```python
from research.peers import Budget, Evidence, preview_protocol, run_protocol, replay_protocol

case = Evidence(decision_at="2025-05-03T05:00:00Z", snapshot_digest=digest,
                refs=tuple(locators), margins_pct=("12.0", "11.0", "9.0"), shock_pp="-2.0")
options = dict(protocol="challenger", model=None, budget=Budget(calls=8, seconds=90, repairs=2))
outbound = preview_protocol(case, **options)
trial = run_protocol(case, run_id=trial_uuid_string, **options)
assert replay_protocol(case, trial, run_id=trial_uuid_string) == trial
```

Use one verified case, model (`None` for local), and resource ceiling per
matched group. Only pass a model after explicit confirmation of the full
preview. `run_protocol` accepts optional keyword `call_tool` with the
`research.provider.call_tool` signature for isolated tests. No global client.
Trial keys: `run_id, snapshot_digest, protocol, model, version, budget,
prompt_digest, status, reason, exchange, attempts, usage`. `status` is
`completed` or `failed`; keep both. `attempts` records role/turn outcomes
including repairs, never model prose. Each attempt has `actor, kind,
retry_id, repair, claim, tokens, outcome`. Outcomes are `selected`,
`invalid`, `unavailable` or `deadline`. The shared `retry_id` links
repairs to the single accepted message. A missing token count makes the
total unknown. Failure reasons: `call_limit`, `repair_limit`, `deadline`,
`provider_failure`. The runner cancels queued work and ignores late
results; it cannot retract an already sent synchronous request.

`exchange` contains validated claims
(`base`, `disputed`, `both`, `insufficient`) about which scenario evidence
to consider, not published winners. M11 owns ordering, repetition, grading,
partitions and aggregation; no trial grants release authority.
