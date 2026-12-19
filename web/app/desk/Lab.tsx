import { useEffect, useRef, useState } from "react";
import { request } from "../research";
import type { FollowUpStudy } from "./FollowUp";
import styles from "./lab.module.css";

const root = "/api/desk/lab";
type Claim = FollowUpStudy["result"]["claims"][number];
type Receipt = {
  receipt_id: string; claim: Claim; category: string; note: string; received_at: string;
  finding: string; review?: { ref: string; reason: string; at: string; digest: string };
};
type Output = {
  draft: { operation: string; evidence: string; proposal: string } | null;
  published: string; intervention: boolean; draft_correct: boolean; missed: boolean;
  published_error: boolean; usage: FollowUpStudy["result"]["usage"];
};
type Pair<T> = { baseline: T; candidate: T };
type Totals = Record<string, string | number | null>;
type Evaluation = {
  cases: (Pair<Output> & {
    id: string; split: string; regression: boolean; expected: string; statement: string | null;
    decision_at: string; issuer: string; question: string; revenue: number[]; operating_income: number[]; unit: string;
    source?: { receipt_id: string; adjudication_digest: string; ref: string; decision_at: string;
      snapshot_digest: string; parent_digest: string };
  })[];
  summary: Record<string, Pair<Totals>>; mode: string; model: string | null; evaluation_digest: string;
  manifest_digest: string; candidate_id: string; at: string;
};
type Candidate = {
  receipt_id: string; candidate_id: string; revises: string | null; status: string; baseline: string; prompt: string;
  manifest_digest: string; baseline_version: string; scope: string; dataset: string; grader: string;
  evaluation?: Evaluation; review_digest?: string; rollback_digest?: string; created_at: string;
  actions?: { action: string; at: string }[];
};
type History = {
  study_id: string; snapshot_digest: string; receipts: Receipt[]; candidates: Candidate[];
  fictional_example: Output; pricing_draft: (Claim & { parent_digest: string }) | null;
};
type Preview = {
  mode: string; model: string | null; candidate_id: string; outbound: object[]; preview_digest: string;
};
type Draft = { claim: string; category: string; note: string; id?: string };
const drafts = new Map<string, Draft>();
const findings: Record<string, string> = {
  pending: "Awaiting owner review", confirmed: "Owner confirmed the report",
  not_supported: "Owner found insufficient support for the report", unresolved: "Owner review inconclusive",
};

const statuses: Record<string, string> = {
  unevaluated: "Not evaluated", started: "Started · no completed result", failed: "Failed · release unavailable",
  pending: "Pending owner decision", approved: "Approved · not activated", active: "Active",
  previous: "Previously active", rolled_back: "Rolled back", stale: "Baseline changed · review expired",
  rejected: "Rejected", revision_requested: "Revision requested", superseded: "Superseded by a revision",
};

function Review({ item, busy, run }: { item: Candidate; busy: boolean; run: (body: object) => void }) {
  const [mode, setMode] = useState("replay");
  const [preview, setPreview] = useState<Preview>();
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState("");
  const candidate_id = item.candidate_id;
  const before = item.baseline.split("\n");
  const after = item.prompt.split("\n");
  async function prepare() {
    setWaiting(true);
    setError("");
    try {
      const result = await request<Preview>(`${root}/preview`, { candidate_id, mode });
      if (result.candidate_id !== candidate_id || result.mode !== mode || !result.preview_digest ||
        (mode === "copilot" ? !result.model || result.outbound.length !== 8 : result.outbound.length !== 0)) {
        throw new Error("Invalid preview");
      }
      setPreview(result);
    } catch {
      setError("Preview unavailable. Refresh history to check whether this set has been used.");
    } finally { setWaiting(false); }
  }

  return <article aria-label="Candidate review" id={`candidate-${candidate_id}`}>
    <div className="row">
      <h4>Candidate {candidate_id.slice(0, 8)}</h4>
      <strong>{statuses[item.status] ?? "Unknown status"}</strong>
    </div>
    <small>{item.created_at} · Scope: {item.scope} · <a className="link"
      href={`#receipt-${item.receipt_id}`}>Linked receipt</a></small>
    <p>{item.dataset === "reviewed-pricing/1" ?
      "Locked with the owner-confirmed pricing draft and a supported control." :
      "Locked with fictional controls only. The report is not graded."}</p>
    {item.revises && <a className="link" href={`#candidate-${item.revises}`}>
      Previous version {item.revises.slice(0, 8)}
    </a>}
    <p><strong>Prompt change</strong></p>
    {before.filter(line => !after.includes(line)).map(line => <del key={line}>{line}</del>)}
    {after.filter(line => !before.includes(line)).map(line => <ins key={line}>{line}</ins>)}
    <details><summary>Full prompts and locked versions</summary>
      <strong>Baseline and rollback target</strong><p>{item.baseline}</p>
      <strong>Candidate</strong><p>{item.prompt}</p>
      <code>Baseline version: {item.baseline_version}</code>
      <code>Candidate: {candidate_id}</code>
      <code>Cases: {item.dataset} · Grader: {item.grader}</code>
      <code>Manifest: {item.manifest_digest}</code>
      {item.evaluation && <code>Evaluation: {item.evaluation.evaluation_digest}</code>}
    </details>
    {item.status === "unevaluated" && <>
      <label>Evaluation mode
        <select disabled={busy || waiting} value={mode} onChange={e => {
          setMode(e.target.value); setPreview(undefined); setError("");
        }}>
          <option value="replay">Offline simulation</option>
          <option value="copilot">Copilot</option>
        </select>
      </label>
      {!preview ? <button className="primary" disabled={busy || waiting} onClick={prepare}>
        {waiting ? "Preparing…" : "Preview evaluation"}
      </button> : <div className="proof">
        {mode === "copilot" ? <>
          <p>Eight requests to {preview.model} may leave this device. Only fictional inputs are included.</p>
          <pre aria-label="Fictional outbound requests">{JSON.stringify(preview.outbound, null, 2)}</pre>
        </> : <p>Replay the recorded mistake and simulate both prompts on four fictional cases.
          No model call. This does not measure Copilot performance.</p>}
        <button className="primary" disabled={busy} onClick={() =>
          run({ candidate_id, mode, preview_digest: preview.preview_digest })}>
          {mode === "copilot" ? "Send fictional requests" : "Run offline comparison"}
        </button>
      </div>}
      {error && <p role="alert">{error}</p>}
    </>}
    {item.evaluation && <Results result={item.evaluation} />}
    {item.actions?.map(a => <small key={a.at}>{a.at} · Owner: {a.action}</small>)}
    {item.review_digest && <code>Review digest: {item.review_digest}</code>}
    {item.rollback_digest && <code>Rollback digest: {item.rollback_digest}</code>}
    <small>Only the owner can decide or change the active prompt using the local command line.</small>
  </article>;
}

const metrics: Record<string, string> = {
  n: "Cases", draft_correct: "Correct drafts", material_error_rate: "Material error rate",
  interventions: "Verifier blocks", published_errors: "Published errors", coverage: "Supported coverage",
  abstentions: "Abstentions", failures: "Failures", calls: "Calls", tokens: "Tokens",
  latency_ms: "Latency (ms)", cost: "Cost",
};

function Results({ result }: { result: Evaluation }) {
  function format(row: Totals, key: string) {
    const value = row[key];
    if (value == null) return "Unknown";
    return ["coverage", "material_error_rate"].includes(key) ? `${Number(value) * 100}%` : value;
  }
  return <>
    <p><strong>{result.mode === "replay" ? "Offline simulation · no model" : `Copilot · ${result.model}`}</strong>
      <br />{result.at}</p>
    {["regression", "holdout"].map(split => {
      const totals = result.summary[split];
      return <section key={split} className={styles.results}>
        <table>
          <caption>{split === "regression" ? "Regression cases" : "Holdout"}</caption>
          <thead><tr><th scope="col">Measure</th><th scope="col">Baseline</th><th scope="col">Candidate</th></tr></thead>
          <tbody>
            {Object.entries(metrics).map(([key, label]) => <tr key={key}>
              <th scope="row">{label}</th>
              <td>{format(totals.baseline, key)}</td><td>{format(totals.candidate, key)}</td>
            </tr>)}
          </tbody>
        </table>
        {result.cases.filter(c => c.split === split).map(c => <div className={styles.case} key={c.id}>
          <h4>{c.id} · {c.regression ? "Regression detected" : "No new regression"}</h4>
          <small>{c.issuer} · {c.source?.decision_at ?? c.decision_at} (UTC) · Expected: {c.expected}</small>
          {c.source && <p><a className="link" href={`#receipt-${c.source.receipt_id}`}>Owner finding</a>
            {" · "}{c.source.ref}</p>}
          <p>{c.question}</p>
          <p>{c.statement ?? "No management statement."}</p>
          <small>FY1, FY2 · Income: {c.operating_income.join(", ")} · Revenue: {c.revenue.join(", ")}
            {" "}({c.unit.replace("_", " ")})</small>
          <div className={styles.pair}>
            {(["baseline", "candidate"] as const).map(side => {
              const out = c[side];
              return <div key={side}>
                <strong>{side === "baseline" ? "Baseline" : "Candidate"}</strong>
                {out.draft && <>
                  <p>Draft: {out.draft.proposal} · {out.draft_correct ? "Matched" : "Missed target"}</p>
                  <small>{out.draft.operation.replaceAll("_", " ")} · Evidence: {out.draft.evidence}</small>
                  <strong>{out.intervention ? "Blocked unsupported draft" : "No verifier block"}</strong>
                </>}
                <p>{out.published}</p>
                <small>{!out.draft ? "Failed" : out.missed ? "Lost coverage" :
                  out.published_error ? "Published error" : "Publication matched"}</small>
              </div>;
            })}
          </div>
        </div>)}
      </section>;
    })}
  </>;
}

function reportable(study: FollowUpStudy, data?: History) {
  return data?.pricing_draft ? [...study.result.claims, data.pricing_draft] : study.result.claims;
}

function confirmedDraft(receipt: Receipt) {
  return receipt.claim.id === "pricing-draft" && receipt.category === "factual_error" &&
    receipt.finding === "confirmed";
}

function verify(data: History, study: FollowUpStudy) {
  if (data.study_id !== study.study_id || data.snapshot_digest !== study.snapshot_digest ||
    (data.pricing_draft && (data.pricing_draft.id !== "pricing-draft" ||
      data.pricing_draft.parent_digest !== study.parent_digest)) ||
    data.receipts.some(r => !reportable(study, data).some(c => c.id === r.claim.id && c.text === r.claim.text &&
      c.kind === r.claim.kind && JSON.stringify(c.refs) === JSON.stringify(r.claim.refs))) ||
    data.candidates.some(c => !data.receipts.some(r => r.receipt_id === c.receipt_id) ||
      (c.evaluation && (c.evaluation.candidate_id !== c.candidate_id ||
        c.evaluation.manifest_digest !== c.manifest_digest)))) throw new Error("Wrong history");
  for (const item of data.candidates) {
    if (!item.evaluation) continue;
    const linked = item.evaluation.cases.filter(c => c.source);
    if (linked.length !== (item.dataset === "reviewed-pricing/1" ? 1 : 0)) throw new Error("Wrong case");
    const source = linked[0]?.source;
    if (source && (source.receipt_id !== item.receipt_id || source.snapshot_digest !== study.snapshot_digest ||
      source.parent_digest !== study.parent_digest || source.decision_at !== study.decision_at ||
      !data.receipts.some(r => r.receipt_id === item.receipt_id && confirmedDraft(r) &&
        r.review?.digest === source.adjudication_digest && r.review?.ref === source.ref))) {
      throw new Error("Wrong finding");
    }
  }
  return data;
}

export function Lab({ study }: { study: FollowUpStudy }) {
  return study.result.claims.length ? <Notebook study={study} key={study.snapshot_digest} /> : null;
}

function Notebook({ study }: { study: FollowUpStudy }) {
  const key = study.snapshot_digest;
  const [history, setHistory] = useState<History>();
  const claims = reportable(study, history);
  const [draft, setDraft] = useState<Draft>(() => drafts.get(key) ??
    { claim: claims[0].id, category: "omission", note: "" });
  const [editing, setEditing] = useState(() => drafts.has(key));
  const [busy, setBusy] = useState("Checking history…");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [strategy, setStrategy] = useState("attribution");
  const [receiptId, setReceiptId] = useState("");
  const retry = useRef(new Map<string, string>());
  const url = `${root}/history/${encodeURIComponent(study.study_id)}`;

  useEffect(() => {
    let active = true;
    request<History>(url).then(data => {
      if (active) setHistory(verify(data, study));
    }).catch(() => {
      if (active) {
        setHistory(undefined);
        setError("Correction history could not be verified. Refresh history to retry.");
      }
    }).finally(() => { if (active) setBusy(""); });
    return () => { active = false; };
  }, [study, url]);

  useEffect(() => {
    if (!draft.note.trim()) return;
    function warn(e: BeforeUnloadEvent) { e.preventDefault(); e.returnValue = true; }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [draft.note]);

  function edit(change: Partial<Draft>) {
    const next = { ...draft, ...change, id: crypto.randomUUID() };
    if (next.note.trim()) drafts.set(key, next);
    else drafts.delete(key);
    setDraft(next);
    setMessage("");
  }

  async function submit(route?: string, body?: object) {
    if (busy) return;
    setError("");
    setMessage("");
    setBusy(route === "evaluations" ? "Comparing frozen cases…" : route ? "Saving…" : "Checking history…");
    const identity = JSON.stringify([route, body]);
    try {
      if (route) {
        const submission_id = retry.current.get(identity) ?? crypto.randomUUID();
        retry.current.set(identity, submission_id);
        await request(`${root}/${route}`, { submission_id, ...body });
      }
      const next = verify(await request<History>(url), study);
      setHistory(next);
      retry.current.delete(identity);
      if (route === "feedback") {
        if (drafts.get(key)?.id === draft.id) drafts.delete(key);
        setDraft({ ...draft, note: "", id: undefined });
        setEditing(false);
        setReceiptId("");
        setMessage("Report saved. The original answer is unchanged.");
      } else if (route) setMessage(route === "candidates" ? "Cases locked." : "Comparison saved.");
    } catch (failure) {
      setHistory(undefined);
      const detail = failure instanceof Response && failure.status === 409 ?
        await failure.json().catch(() => null) : null;
      setError(typeof detail?.detail === "string" ? detail.detail :
        "Correction history could not be verified. Refresh history before retrying.");
    } finally { setBusy(""); }
  }

  const selected = claims.find(c => c.id === draft.claim);
  const receipts = history?.receipts ?? [];
  const source = receipts.find(r => r.receipt_id === receiptId) ?? receipts.at(-1);
  return <section aria-label="Correction lab" className={styles.lab} aria-busy={!!busy}>
    <div className="row">
      <h3>Correction lab</h3>
      <button className="link" disabled={!!busy} onClick={() => submit()}>Refresh history</button>
    </div>
    <div role="status">{busy || message}</div>
    {error && <p role="alert">{error}</p>}
    {!editing ? <button className="link" disabled={!history || !!busy} onClick={() => setEditing(true)}>
      Report a claim
    </button> : <form onSubmit={e => {
      e.preventDefault();
      void submit("feedback", { study_id: study.study_id, snapshot_digest: key, claim_id: draft.claim,
        note: draft.note.trim(), category: draft.category, submission_id: draft.id });
    }}>
      <label>Reported claim
        <select disabled={!!busy} value={draft.claim} onChange={e => edit({ claim: e.target.value })}>
          {claims.map(c => <option key={c.id} value={c.id}>
            {c.id === "pricing-draft" ? "Isolated pricing draft" : `${c.kind} · ${c.id}`}
          </option>)}
        </select>
      </label>
      <strong>{selected?.text}</strong>
      {selected?.id === "pricing-draft" && <small>This draft used the sample figures alone. It was never
        published. Select Factual error to request a review for a regression case.</small>}
      <label>Report category
        <select disabled={!!busy} value={draft.category} onChange={e => edit({ category: e.target.value })}>
          <option value="omission">Omission</option><option value="factual_error">Factual error</option>
          <option value="intent">Intent</option><option value="preference">Preference</option>
        </select>
      </label>
      <label>What should we check?
        <textarea rows={2} required maxLength={1000} disabled={!!busy} value={draft.note}
          onChange={e => edit({ note: e.target.value })} />
      </label>
      <small>Stored in the local journal. Reports do not change saved answers or authorize releases.</small>
      <div className="row">
        <button className="primary" disabled={!history || !!busy || !selected || !draft.note.trim()}>Save report</button>
        <button type="button" className="link" disabled={!!busy}
          onClick={() => { edit({ note: "" }); setEditing(false); }}>Discard draft</button>
      </div>
    </form>}
    {receipts.map(r => <article aria-label="Claim receipt" key={r.receipt_id} id={`receipt-${r.receipt_id}`}>
      <h4>Claim receipt · {r.claim.id} · {r.category.replace("_", " ")}</h4>
      <small>{r.received_at} · Decision time {study.decision_at} (UTC)</small>
      <p>{r.claim.text}</p>
      <p><strong>Report:</strong> {r.note}</p>
      <strong>{findings[r.finding]}</strong>
      {r.review && <p>{r.review.reason} <code>{r.review.ref}</code> · {r.review.at}</p>}
      <details><summary>Receipt ID and references</summary>
        <code>{r.receipt_id}</code>{r.claim.refs.map(ref => <code key={ref}>{ref}</code>)}
        {r.review && <code>Owner finding: {r.review.digest}</code>}
      </details>
    </article>)}
    {history && source && <section className={styles.experiment} aria-label="Fictional experiment">
      <h3>Fictional pricing experiment</h3>
      {receipts.length > 1 && <label>Link experiment to receipt
        <select value={source.receipt_id} onChange={e => setReceiptId(e.target.value)}>
          {receipts.map(r => <option key={r.receipt_id} value={r.receipt_id}>
            {r.claim.id} · {r.received_at}
          </option>)}
        </select>
      </label>}
      {confirmedDraft(source) ? <p>The next candidate will test the blocked pricing draft against
        the saved sample figures. A separate case tests a supported explanation.</p> : <>
        <p>This separate example does not judge your report. A recorded draft attributed margin growth to
          pricing using figures alone. The verifier withheld that explanation.</p>
        <p><strong>Published in the example:</strong> {history.fictional_example.published}</p>
      </>}
      <label>Candidate instruction
        <select value={strategy} disabled={!!busy} onChange={e => setStrategy(e.target.value)}>
          <option value="attribution">Require direct attribution</option>
          <option value="figures_only">Withhold all explanations</option>
        </select>
      </label>
      <small>Each candidate reserves one unused pair of holdout cases, even if you stop at preview.</small>
      {history.candidates.some(c => c.receipt_id === source.receipt_id) &&
        <p>A revision replaces any pending review or unused approval for this receipt.</p>}
      <button className="primary" disabled={!!busy}
        onClick={() => submit("candidates", { strategy, receipt_id: source.receipt_id })}>
        Create candidate
      </button>
      {history.candidates.slice().reverse().map(c => <Review key={c.candidate_id} item={c}
        busy={!!busy} run={body => submit("evaluations", body)} />)}
    </section>}
  </section>;
}
