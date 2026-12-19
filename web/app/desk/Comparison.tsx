"use client";

import { useEffect, useRef, useState } from "react";
import { request, type FilingSet } from "../research";
import styles from "./comparison.module.css";

const endpoint = "/api/desk/comparisons";
const route = "?tool=compare";
const criterion = "projected_operating_margin";
const slots = ["A", "B", "C"];
const protocols = {
  challenger: "Challenger", targeted: "Targeted questions", parallel: "Parallel reviews", single: "Single review",
};

type Inputs = {
  set_ids: string[];
  decision_at: string;
  criterion: string;
  shock_pp: string;
  protocol: keyof typeof protocols;
  mode: "local" | "copilot";
};
type Row = FilingSet & {
  unit: "USD";
  status: "verified" | "blocked" | "abstained";
  reason: string | null;
  fy1_pct: string | null;
  fy2_pct: string | null;
  delta_pp: string | null;
  base_pct: string | null;
  disputed_pct: string | null;
  citations: string[];
  sources: { accession: string; url: string; available_at: string }[];
};
type Preview = {
  preview_digest: string;
  model: string | null;
  outbound: object[] | null;
  rows: Row[];
  decision_at: string;
  reason: string | null;
};
type Scenario = { winner: string | null; leaders: string[]; margins_pct: string[] };
type Message = {
  id: string; run_id: string; snapshot_digest: string; retry_id: string;
  actor: string; recipient: string; parent_id: string | null; refs: string[];
  kind: "initial" | "question" | "challenge" | "reply" | "revision";
  claim: string; text: string; round: number;
};
type Study = {
  study_id: string;
  kind: "comparison";
  decision_at: string;
  created_at: string;
  snapshot_digest: string;
  status: Row["status"] | "failed";
  result: Omit<Inputs, "set_ids" | "decision_at"> & {
    rows: Row[]; status: Study["status"]; reason: string | null;
    base: Scenario | null; disputed: Scenario | null; winner: string | null;
    dissent: string | null; reversal: string | null; material: boolean;
    business_quality: string; valuation: string; portfolio_fit: string;
    model: string | null; run_id: string; evidence_digest: string; exchange: Message[];
    usage: { calls: number; repairs: number; tokens: number | null; latency_ms: number; cost: "0" | null };
  };
};

function label(value: string) {
  return value.charAt(0).toUpperCase() + value.slice(1).replaceAll("_", " ");
}

function utc(value: string) {
  return value.replace("T", " ").replace(/Z$/, " UTC");
}

function focus(node: HTMLElement | null) {
  node?.focus();
}

class Mismatch extends Error {}

function verify(study: Study, expectedId?: string) {
  if (study.kind !== "comparison" || !study.study_id || !study.snapshot_digest ||
      (expectedId && study.study_id !== expectedId)) throw new Mismatch();
  const result = study.result;
  if (!result.run_id || !result.evidence_digest || result.criterion !== criterion ||
      result.status !== study.status || result.rows.length !== 3) throw new Mismatch();
  // Peer messages reference the shared evidence, not the enclosing journal receipt.
  const seen = new Set<string>();
  for (const message of result.exchange) {
    if (message.run_id !== result.run_id || message.snapshot_digest !== result.evidence_digest ||
        !message.id || seen.has(message.id) ||
        (message.parent_id === null ? message.kind !== "initial" : !seen.has(message.parent_id))) {
      throw new Mismatch();
    }
    seen.add(message.id);
  }
  return study;
}

async function readStudy(id: string, replay = false) {
  if (!id || id === "." || id === "..") throw new Mismatch();
  const url = `/api/desk/studies/${encodeURIComponent(id)}`;
  return verify(await request<Study>(replay ? `${url}/replay` : url, replay ? {} : undefined), id);
}

function matches(input: Inputs, data: { decision_at: string; rows: Row[] }) {
  return input.decision_at === data.decision_at && data.rows.length === 3 &&
    data.rows.every((row, index) => row.set_id === input.set_ids[index]);
}

function AnnualMargins({ rows }: { rows: Row[] }) {
  return (
    <section className={styles.section} aria-label="Annual operating margins">
      <h3>Annual operating margins</h3>
      <small>Operating income ÷ revenue in USD. Change is in percentage points (pp).</small>
      {rows.map((row, index) => (
        <div className={styles.annual} key={row.set_id}>
          <div className={styles.figures}>
            <h4>{slots[index]} · {row.issuer}</h4>
            {[row.fy1_pct, row.fy2_pct].map((margin, year) => (
              <div key={year}>
                <time dateTime={row.periods[year]}>{row.periods[year]}</time>
                {margin === null ? <small>Unavailable</small> : <strong>{margin}%</strong>}
              </div>
            ))}
            <div className={styles.change}>
              <small>Change</small>
              {row.delta_pp === null ? <small>Unavailable</small> :
                <strong>{Number(row.delta_pp) > 0 ? "+" : ""}{row.delta_pp} pp</strong>}
            </div>
          </div>
          {row.status !== "verified" &&
            <p><strong>{label(row.status)}</strong>{row.reason && `: ${label(row.reason)}`}</p>}
          <details>
            <summary>Sources for {row.issuer}</summary>
            <div className="proof">
              <small>Filing set: {row.set_id} · {row.unit}</small>
              {!row.sources.length && <p>No filings were eligible at this decision time.</p>}
              {row.sources.map(source => (
                <div className={styles.source} key={source.accession}>
                  <strong>{source.accession}</strong>
                  <small>Available {utc(source.available_at)}</small>
                  <code>{source.url}</code>
                </div>
              ))}
              {row.citations.length > 0 && <h4>Fact locations</h4>}
              {row.citations.map(ref => <code key={ref}>{ref}</code>)}
            </div>
          </details>
        </div>
      ))}
    </section>
  );
}

function Exchange({ messages }: { messages: Message[] }) {
  return (
    <section aria-label="Peer exchange" className={styles.section}>
      <h3>Peer exchange</h3>
      {messages.length === 0 && <p>No peer messages were recorded.</p>}
      {messages.map(message => {
        const parent = messages.find(item => item.id === message.parent_id);
        const title = `${label(message.kind)} · ${message.actor} to ${message.recipient}`;
        return (
          <article key={message.id} id={`peer-${message.id}`} tabIndex={-1} aria-label={title}
            className={styles.message}>
            <h4>{title}</h4>
            <small>Round {message.round} · Claim: {label(message.claim)}</small>
            <p dir="auto">{message.text}</p>
            {parent && <a className="link" href={`#peer-${encodeURIComponent(parent.id)}`}>
              See {label(parent.kind)} from {parent.actor}
            </a>}
            <details>
              <summary>References and message IDs</summary>
              <small>Message: {message.id}</small>
              <small>Parent: {message.parent_id ?? "None"}</small>
              <small>Run: {message.run_id}</small>
              <small>Evidence snapshot: {message.snapshot_digest}</small>
              <small>Retry: {message.retry_id}</small>
              {message.refs.map(ref => <code key={ref}>{ref}</code>)}
            </details>
          </article>
        );
      })}
    </section>
  );
}

function leader(scenario: Scenario) {
  return scenario.winner ?? `Tie between ${scenario.leaders.join(" and ")}`;
}

function Findings({ study }: { study: Study }) {
  const { rows, base, disputed, winner, reason, reversal, dissent, usage, mode, model, protocol } = study.result;
  return (
    <>
      <div className="row">
        <h2>{winner ? `Winner: ${winner}` : "No unique winner"}</h2>
        <span className={`verdict ${study.status === "verified" ? "verified" : ""}`}>{label(study.status)}</span>
      </div>
      <p className="as-of">Projected operating margin · As of {utc(study.decision_at)}</p>
      {reason && <p>{reason}</p>}
      {base && disputed && (
        <section className={styles.section} aria-label="Projected operating margins">
          <h3>Projected operating margins</h3>
          <p>The base case holds margins steady. The disputed case changes only {rows[0].issuer} by {study.result.shock_pp} pp.</p>
          <table className={styles.scenarios}>
            <thead><tr><th scope="col">Issuer</th><th scope="col">Base</th><th scope="col">Disputed</th></tr></thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={row.set_id}>
                  <th scope="row">{slots[index]} · {row.issuer}</th>
                  <td>{base.margins_pct[index]}%</td>
                  <td>{disputed.margins_pct[index]}%</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p><strong>Base case:</strong> {leader(base)}</p>
          <p><strong>Disputed case:</strong> {leader(disputed)}</p>
        </section>
      )}
      {dissent && <p><strong>Dissent:</strong> {dissent}</p>}
      {reversal && <p><strong>Reversal condition:</strong> {reversal}</p>}
      <AnnualMargins rows={rows} />
      <dl className={styles.dimensions}>
        <dt>Business quality</dt><dd>{study.result.business_quality}</dd>
        <dt>Valuation</dt><dd>{study.result.valuation}</dd>
        <dt>Portfolio fit</dt><dd>{study.result.portfolio_fit}</dd>
      </dl>
      <Exchange messages={study.result.exchange} />
      <div className={styles.section}>
        <h3>{protocols[protocol]} · {mode === "local" ? "Local only" : `Copilot${model ? ` · ${model}` : ""}`}</h3>
        <small>Recorded usage: {usage.calls} model calls · Repairs: {usage.repairs} · Tokens: {usage.tokens ?? "unknown"}
          {" · "}Latency: {usage.latency_ms} ms · Cost: {usage.cost ?? "unknown"}</small>
        <details>
          <summary>Saved record</summary>
          <small>Saved: {utc(study.created_at)}</small>
          <small>Study: {study.study_id}</small>
          <small>Receipt: {study.snapshot_digest}</small>
          <small>Run: {study.result.run_id}</small>
          <small>Evidence snapshot: {study.result.evidence_digest}</small>
        </details>
      </div>
    </>
  );
}

type Review = Preview & { submission_id?: string };
type Action = "open" | "review" | "confirm" | "replay";

function checkPreview(input: Inputs, preview: Preview) {
  const { model, outbound, preview_digest } = preview;
  const modelEligible = input.mode === "copilot" && preview.rows.every(row =>
    row.status === "verified" && row.periods.join() === preview.rows[0].periods.join());
  if (!preview_digest || !matches(input, preview) ||
      (modelEligible ? !model || !Array.isArray(outbound) || !outbound.length :
        outbound !== null || (input.mode === "local" && model !== null))) throw new Mismatch();
}

function PreviewContent({ input, preview }: { input: Inputs; preview: Review }) {
  return (
    <>
      <h2 tabIndex={-1} ref={focus}>Review comparison</h2>
      <p className="as-of">{utc(preview.decision_at)} · {protocols[input.protocol]}</p>
      <p>Rank by projected operating margin. The base case keeps the last annual margin.
        The disputed case changes only {preview.rows[0].issuer} by <strong>{input.shock_pp} pp</strong>.</p>
      {preview.reason && <p><strong>Limitation:</strong> {preview.reason}</p>}
      <AnnualMargins rows={preview.rows} />
      <div className={styles.section}>
        {preview.outbound ? (
          <>
            <h3>Copilot may send these inputs off this device</h3>
            <p>Model: <strong>{preview.model}</strong></p>
            <p>These are all possible inputs. Later calls depend on earlier replies. Repairs repeat the same input.</p>
            <pre className="proof" aria-label="Outbound payload" tabIndex={0}>
              {JSON.stringify(preview.outbound, null, 2)}
            </pre>
          </>
        ) : <p>{input.mode === "local" ? "Local only. This comparison uses fixed rules without a model call." :
          "The evidence does not qualify for Copilot. No data will be sent."}</p>}
      </div>
    </>
  );
}

export function Comparison() {
  const [sets, setSets] = useState<FilingSet[]>([]);
  const [catalogError, setCatalogError] = useState(false);
  const [input, setInput] = useState<Inputs>({
    set_ids: ["", "", ""], decision_at: "2025-05-03T05:00:00Z", criterion: "",
    shock_pp: "-2.0", protocol: "challenger", mode: "local",
  });
  const [preview, setPreview] = useState<Review>();
  const [study, setStudy] = useState<Study>();
  const [pending, setPending] = useState<Action | undefined>("open");
  const [error, setError] = useState("");
  const [matched, setMatched] = useState(false);
  const active = useRef(false);

  useEffect(() => {
    let cancelled = false;
    active.current = true;
    const record = new URLSearchParams(location.search).get("record");
    Promise.allSettled([
      request<{ sets: FilingSet[] }>(`${endpoint}/catalog`),
      record === null ? undefined : readStudy(record),
    ]).then(([catalog, saved]) => {
      if (cancelled) return;
      const available = catalog.status === "fulfilled" ? catalog.value.sets : [];
      setSets(available);
      setCatalogError(catalog.status === "rejected");
      if (saved.status === "fulfilled" && saved.value) {
        const { result, decision_at } = saved.value;
        setStudy(saved.value);
        setInput({
          set_ids: result.rows.map(row => row.set_id), decision_at,
          criterion: result.criterion, shock_pp: result.shock_pp, protocol: result.protocol, mode: "local",
        });
      } else if (saved.status === "rejected") {
        setError("This saved comparison could not be verified. Check the record link and local journal.");
      } else {
        setInput(current => ({ ...current, set_ids: slots.map((_, i) => available[i]?.set_id ?? "") }));
      }
      setPending(undefined);
    });
    return () => { cancelled = true; active.current = false; };
  }, []);

  function clearSaved() {
    if (new URLSearchParams(location.search).has("record")) history.replaceState(null, "", route);
    setStudy(undefined);
    setMatched(false);
  }

  function edit(changes: Partial<Inputs>) {
    clearSaved();
    setInput({ ...input, ...changes });
    setPreview(undefined);
    setError("");
  }

  const selected = input.set_ids.map(id => sets.find(set => set.set_id === id));
  const complete = selected.every(set => !!set);
  const duplicate = complete && new Set(selected.map(set => set.issuer.toLowerCase())).size < 3;
  const validShock = /^-?(?:0|[1-9]\d{0,2})(?:\.\d{1,6})?$/.test(input.shock_pp) &&
    Math.abs(Number(input.shock_pp)) <= 100;
  const ready = complete && !duplicate && input.decision_at && input.criterion === criterion && validShock;

  async function perform(action: Exclude<Action, "open">) {
    if (pending) return;
    setPending(action);
    setMatched(false);
    setError("");
    try {
      if (action === "review" && ready && !preview) {
        clearSaved();
        const response = await request<Preview>(`${endpoint}/preview`, input);
        if (!active.current) return;
        checkPreview(input, response);
        setPreview({ ...response, submission_id: undefined });
      } else if (action === "confirm" && preview && ready) {
        const submission_id = preview.submission_id ?? crypto.randomUUID();
        setPreview({ ...preview, submission_id });
        const saved = verify(await request<Study>(endpoint, {
          ...input, preview_digest: preview.preview_digest, submission_id,
        }));
        if (!active.current) return;
        const { result } = saved;
        if (result.run_id !== submission_id || result.mode !== input.mode || result.protocol !== input.protocol ||
            result.model !== preview.model || result.shock_pp !== input.shock_pp ||
            !matches(input, { decision_at: saved.decision_at, rows: result.rows })) throw new Mismatch();
        history.replaceState(null, "", `${route}&record=${encodeURIComponent(saved.study_id)}`);
        setStudy(saved);
        setPreview(undefined);
      } else if (action === "replay" && study) {
        const replay = await readStudy(study.study_id, true);
        if (!active.current) return;
        if (replay.snapshot_digest !== study.snapshot_digest || replay.result.run_id !== study.result.run_id ||
            replay.result.evidence_digest !== study.result.evidence_digest) throw new Mismatch();
        setStudy(replay);
        setMatched(true);
      }
    } catch (failure) {
      if (!active.current) return;
      setStudy(undefined);
      const rejected = failure instanceof Mismatch || (failure instanceof Response && failure.status < 500);
      if (action === "confirm" && !rejected) {
        setError("Save not confirmed. Retry to check the same submission.");
      } else {
        setPreview(undefined);
        setError(action === "replay" ? "Replay could not be verified. Reload the saved link or start a new comparison." :
          "The comparison could not be verified. Check the issuers, decision time and local server, then review again.");
      }
    } finally {
      if (active.current) setPending(undefined);
    }
  }

  if (pending === "open") return <p role="status">Opening comparison…</p>;

  return (
    <div className={styles.desk} aria-busy={!!pending}>
      <form className="composer" aria-label="Compare three companies" onSubmit={event => {
        event.preventDefault();
        if (ready && !preview) void perform("review");
      }}>
        <h2>Compare three companies</h2>
        <p>Choose three different issuers. Only filings available at the decision time count.</p>
        {catalogError ? <p role="alert">Could not load the reviewed catalog. Check the local server and reload.</p> :
          sets.length < 3 && <p role="status">New comparisons need at least three reviewed issuers in the local catalog.</p>}
        <fieldset disabled={!!pending || sets.length < 3} className={styles.fields}>
          <div className={styles.issuers}>
            {slots.map((slot, index) => (
              <label key={slot}>Issuer {slot}
                <select required value={input.set_ids[index]} onChange={event => edit({
                  set_ids: input.set_ids.map((id, i) => i === index ? event.target.value : id),
                })}>
                  <option disabled value="">Choose issuer</option>
                  {input.set_ids[index] && !selected[index] &&
                    <option disabled value={input.set_ids[index]}>{study?.result.rows[index].issuer ?? input.set_ids[index]} (saved)</option>}
                  {sets.map(set => (
                    <option key={set.set_id} value={set.set_id}>{set.issuer} · {set.set_id}</option>
                  ))}
                </select>
              </label>
            ))}
          </div>
          {duplicate && <p role="alert">Choose a different issuer for each position.</p>}
          <div className={styles.pair}>
            <label>Decision time (UTC)
              <input type="datetime-local" required step="1" value={input.decision_at.replace(/Z$/, "")}
                onChange={event => {
                  const value = event.target.value;
                  edit({ decision_at: value ? `${value}${value.length === 16 ? ":00" : ""}Z` : "" });
                }} />
            </label>
            <label>Ranking criterion
              <select required value={input.criterion} onChange={event => edit({ criterion: event.target.value })}>
                <option value="" disabled>Choose a criterion</option>
                <option value={criterion}>Projected operating margin</option>
              </select>
            </label>
          </div>
          <div className={styles.assumption}>
            <label>Change for A (percentage points)
              <input type="text" required value={input.shock_pp} aria-invalid={!validShock}
                aria-describedby="comparison-assumption" onChange={event => edit({ shock_pp: event.target.value })} />
            </label>
            <small id="comparison-assumption">{validShock ?
              "The base case holds all margins steady. In the disputed case, only issuer A changes. Use a negative number for a decline." :
              "Enter a number from −100 to 100 with up to six decimal places, such as -2.0."}</small>
          </div>
          <div className={styles.pair}>
            <label>Protocol
              <select value={input.protocol} onChange={event => edit({ protocol: event.target.value as Inputs["protocol"] })}>
                {Object.entries(protocols).map(([key, name]) => <option value={key} key={key}>{name}</option>)}
              </select>
            </label>
            <label>Comparison mode
              <select value={input.mode} onChange={event => edit({ mode: event.target.value as Inputs["mode"] })}>
                <option value="local">Local only</option>
                <option value="copilot">Copilot</option>
              </select>
            </label>
          </div>
          {input.mode === "copilot" && <p>Copilot may send data off this device. Review all possible inputs before confirming.</p>}
          {!preview && <button className="primary" type="submit" disabled={!ready}>
            {pending === "review" ? "Preparing preview…" : "Review comparison"}
          </button>}
        </fieldset>
      </form>
      {error && <p role="alert" tabIndex={-1} ref={focus}>{error}</p>}
      {preview && <section className="answer" aria-label="Comparison preview">
        <PreviewContent input={input} preview={preview} />
        <button className="primary" disabled={!!pending} onClick={() => perform("confirm")}>
          {pending === "confirm" ? "Saving…" : preview.submission_id ? "Retry comparison" : "Confirm comparison"}
        </button>
      </section>}
      {study && <section className="answer" aria-label="Comparison results" tabIndex={-1} ref={focus}>
        <Findings study={study} />
        <a className="link" href={`/?tool=learning&comparison=${encodeURIComponent(study.study_id)}`}>
          Compare review protocols
        </a>
        <button className="link" disabled={!!pending} onClick={() => perform("replay")}>
          {pending === "replay" ? "Checking comparison…" : "Replay comparison"}
        </button>
        {matched && <p role="status">Comparison replay matched.</p>}
      </section>}
    </div>
  );
}
