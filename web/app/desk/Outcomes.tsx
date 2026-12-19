"use client";

import { useEffect, useRef, useState } from "react";
import { request } from "../research";
import styles from "./outcomes.module.css";

const endpoint = "/api/desk/outcomes";
const route = "/?tool=outcomes";
const verifying = "Verifying outcome…";
const focus = (node: HTMLElement | null) => node?.focus();
const utc = (value: string) => value.replace("T", " ").replace(/Z$/, " UTC");
const percent = (value: string | null) => value === null ? "Not available" :
  Number(value).toLocaleString("en-US", { style: "percent", maximumFractionDigits: 4 });
const cohorts = { forward: "Forward shadow", historical: "Historical simulation", simulated: "Clock rehearsal" };
const labels = { register: "registration", resolve: "resolution", observe: "observation", correct: "correction" };
type Cohort = keyof typeof cohorts;
type Action = keyof typeof labels;
type Feed = { feed_id: string; label: string; symbols: string[]; last_session: string };
type Setup = { study_id: string; kind: string; snapshot_digest: string;
  result: { state: string; symbol: string; feed_id: string; triggered_session: string } };
type Terms = {
  action: "register"; mode: "prospective" | "historical"; feed_id: string; setup_id: string | null;
  symbol: string; benchmark: string; start_session: string; horizon_session: string;
  probability: string; target_usd: string; deadline: string; cost_bps: string; process: string;
  rule: "open-close-v1"; tie_policy: "hit"; missing_policy: "expire";
};
type Change = Terms | { action: "resolve"; outcome_id: string; feed_id: string }
  | { action: "observe"; outcome_id: string; actual_net_return: string }
  | { action: "correct"; outcome_id: string; feed_id: string; reason: string };
type Score = {
  entry: string; exit: string; benchmark_entry: string; benchmark_exit: string; sessions: string[];
  hit: boolean; brier: string; net_return: string; benchmark_return: string;
  excess_return: string; comparison: string;
  fill: { favorable: string; adverse: string; drawdown: string } | null;
};
type Result = { score?: Score; reason?: string; actual_net_return?: string; status?: string };
type Review = Result & { inputs: Change; preview_digest: string; parent: string | null;
  cohort?: Cohort; provider?: string; setup_digest?: string; submission_id?: string;
  also_resolving?: { outcome_id: string; feed_id: string }[] };
type Event = Result & { digest: string; parent: string | null; sequence: number; action: Action;
  at: string; feed_id: string | null; evidence_digest: string };
type Receipt = Result & { outcome_id: string; inputs: Terms; cohort: Cohort; provider: string;
  digest: string; registered_at: string; history: Event[]; setup_digest?: string };
type Group = {
  total: number; pending: number; expired: number; abstained: number; resolved: number;
  coverage: string | null; brier: string | null; process_failed: number; setup_count: number;
  mean_net_return: string; mean_benchmark_return: string; mean_excess_return: string;
  mean_cost_bps: string; first_session: string; last_session: string; expectancy: string | null;
  calibration: { band: string; count: number; mean_probability: string; hit_rate: string }[];
};
type Index = { summary: Record<Cohort, Group>; records: { outcome_id: string; symbol: string;
  horizon_session: string; cohort: Cohort; status: string }[] };

const blank: Terms = {
  action: "register", mode: "historical", feed_id: "", symbol: "", benchmark: "", setup_id: null,
  probability: "", target_usd: "", start_session: "", horizon_session: "", cost_bps: "",
  process: "", deadline: "", rule: "open-close-v1", tie_policy: "hit", missing_policy: "expire",
};
const example: Terms = {
  ...blank, feed_id: "example-eod", symbol: "EXAMPLE-02", benchmark: "EXAMPLE-INDEX",
  probability: "0.8", target_usd: "114", cost_bps: "10", process: "reviewed",
  start_session: "2025-05-07", horizon_session: "2025-05-09", deadline: "2025-05-09T22:00:00Z",
};

function FeedOptions({ feeds }: { feeds: Feed[] }) {
  return <>
    <option value="">Choose a reviewed feed</option>
    {feeds.map(f => <option key={f.feed_id} value={f.feed_id}>
      {f.label} ({f.feed_id}) through {f.last_session}
    </option>)}
  </>;
}

function Editor({ feeds, setup, draft, edit }: {
  feeds: Feed[]; setup?: Setup; draft: Terms; edit: (value: Terms) => void;
}) {
  const symbols = feeds.find(f => f.feed_id === draft.feed_id)?.symbols ?? [];
  const field = (key: keyof Terms, label: string, attrs: React.InputHTMLAttributes<HTMLInputElement> = {}) =>
    <label>{label}<input required value={draft[key] ?? ""} {...attrs}
      onChange={e => edit({ ...draft, [key]: e.target.value })} /></label>;
  const canLoad = feeds.some(f => f.feed_id === example.feed_id) && (!setup ||
    (setup.result.feed_id === example.feed_id && setup.result.symbol === example.symbol &&
      setup.result.triggered_session === "2025-05-06"));
  return <>
    <div className="row">
      <h2>Register a forecast</h2>
      {canLoad && <button type="button" className="link"
        onClick={() => edit({ ...example, setup_id: draft.setup_id })}>Load fictional example</button>}
    </div>
    {setup && <p>{setup.result.symbol} triggered on {setup.result.triggered_session}.
      Choose the next XNYS session for a simulated fill.</p>}
    <p>{draft.mode === "prospective" ? "Register before the start date in UTC, before importing outcome prices."
      : "Historical simulations are excluded from forward results."}</p>
    <div className={styles.grid}>
      <label>Evidence mode
        <select value={draft.mode} onChange={e => edit({ ...draft, mode: e.target.value as Terms["mode"] })}>
          <option value="historical">Historical simulation</option>
          <option value="prospective">Prospective forecast</option>
        </select>
      </label>
      <label>Initial price feed
        <select required disabled={!!setup} value={draft.feed_id}
          onChange={e => edit({ ...draft, feed_id: e.target.value, symbol: "", benchmark: "" })}>
          <FeedOptions feeds={feeds} />
        </select>
      </label>
      {(["symbol", "benchmark"] as const).map(key =>
        <label key={key}>{key === "symbol" ? "Symbol" : "Benchmark"}
          <select required disabled={!symbols.length || (!!setup && key === "symbol")} value={draft[key]}
            onChange={e => edit({ ...draft, [key]: e.target.value })}>
            <option value="">Choose a symbol</option>
            {symbols.map(s => <option key={s}>{s}</option>)}
          </select>
        </label>)}
      {field("target_usd", "Target close (USD)", { inputMode: "decimal" })}
      {field("probability", "Probability (0–1)", { inputMode: "decimal" })}
      {field("start_session", "Start session", { type: "date" })}
      {field("horizon_session", "Horizon session", { type: "date", min: draft.start_session })}
      {field("deadline", "Evidence deadline (UTC)", { placeholder: "YYYY-MM-DDTHH:MM:SSZ" })}
      {field("cost_bps", "Round-trip cost (basis points)", { inputMode: "decimal" })}
      <label>Process review
        <select required value={draft.process} onChange={e => edit({ ...draft, process: e.target.value })}>
          <option value="">Choose a verdict</option>
          <option value="reviewed">Reviewed</option>
          <option value="failed">Failed process check</option>
        </select>
      </label>
    </div>
    <p>Count a hit at or above the target. Use the start open and horizon close for both symbols.
      Set the UTC deadline within seven days after the horizon close.</p>
  </>;
}

function TermsView({ terms: t }: { terms: Terms }) {
  return <>
    <p><strong>{t.symbol} · {t.probability} probability</strong> of closing at or above {t.target_usd} USD.
      {" "}Process: {t.process} (self-assessed).</p>
    <p>{t.start_session} open to {t.horizon_session} close against {t.benchmark}.
      Deduct {t.cost_bps} bps from the symbol return. Benchmark has no costs.</p>
    <small>{t.feed_id} · {t.rule} · USD as traded. Missing evidence expires at {utc(t.deadline)}.
      Corporate actions prevent scoring.</small>
    {t.setup_id && <a href={`/?tool=setups&record=${encodeURIComponent(t.setup_id)}`}>Open setup</a>}
  </>;
}

function Figures({ score: s }: { score: Score }) {
  return <>
    <p><strong>{s.hit ? "Target met" : "Target missed"}</strong> · Brier score {s.brier}
      {" · "}{s.sessions.length} sessions</p>
    <table>
      <caption>Matched prices in USD</caption>
      <thead><tr><th>Series</th><th>Open</th><th>Close</th><th>Return</th></tr></thead>
      <tbody>
        <tr><th scope="row">Symbol, net</th><td>{s.entry}</td><td>{s.exit}</td><td>{percent(s.net_return)}</td></tr>
        <tr><th scope="row">Benchmark</th><td>{s.benchmark_entry}</td><td>{s.benchmark_exit}</td>
          <td>{percent(s.benchmark_return)}</td></tr>
      </tbody>
    </table>
    <p>Excess return: {percent(s.excess_return)} ({s.comparison}).</p>
    {s.fill && <p><strong>Simulated fill</strong> · Adverse excursion {percent(s.fill.adverse)}
      {" · "}Favorable excursion {percent(s.fill.favorable)} · Drawdown {percent(s.fill.drawdown)}</p>}
  </>;
}

function Scorecard({ index }: { index: Index }) {
  return <section className="answer" aria-label="Scorecard">
    <h2>Scorecard</h2>
    <small>Coverage includes every registration. Only resolved forecasts contribute to scores.
      Small samples may be misleading.</small>
    {(Object.keys(cohorts) as Cohort[]).map(key => {
      const g = index.summary[key];
      return <div key={key} className={styles.line}>
        <h3>{cohorts[key]} · {g.total} registered</h3>
        {g.total > 0 && <p>{g.pending} pending · {g.expired} expired · {g.abstained} abstained · {g.resolved} resolved
          {" · "}{percent(g.coverage)} coverage · {g.process_failed} failed process checks</p>}
        {g.resolved > 0 && <>
          <p>{g.first_session} to {g.last_session} · Mean Brier score {g.brier}.
            Mean net return {percent(g.mean_net_return)} vs. {percent(g.mean_benchmark_return)} benchmark.
            Excess {percent(g.mean_excess_return)}. Mean cost {g.mean_cost_bps} bps.</p>
          <p>{g.setup_count} simulated fills · Net expectancy: {percent(g.expectancy)}</p>
          <table><caption>Calibration by probability band</caption>
            <thead><tr><th>Band</th><th>Count</th><th>Mean forecast</th><th>Hit rate</th></tr></thead>
            <tbody>{g.calibration.map(b => <tr key={b.band}><th scope="row">{b.band}</th><td>{b.count}</td>
              <td>{percent(b.mean_probability)}</td><td>{percent(b.hit_rate)}</td></tr>)}</tbody>
          </table>
        </>}
      </div>;
    })}
    {index.records.length > 0 && <nav aria-label="Saved outcomes" className={styles.line}>
      <h3>Saved outcomes</h3>
      {index.records.map(r => <a key={r.outcome_id} href={`${route}&record=${encodeURIComponent(r.outcome_id)}`}>
        {r.symbol} · {r.horizon_session} · {cohorts[r.cohort]} · {r.status} · {r.outcome_id.slice(0, 8)}
      </a>)}
    </nav>}
  </section>;
}

function verified(record: Receipt, id?: string) {
  if (!record.outcome_id || (id && id !== record.outcome_id) || !record.digest ||
      record.history.at(-1)?.digest !== record.digest || record.history[0].action !== "register" ||
      record.history.some((e, i) => e.parent !== (record.history[i - 1]?.digest ?? null)) ||
      (record.status === "resolved") !== !!record.score || record.inputs.rule !== "open-close-v1" ||
      (record.inputs.mode === "historical") !== (record.cohort === "historical")) throw Error();
  return record;
}

function ReceiptView({ record }: { record: Receipt }) {
  return <>
    <h2 tabIndex={-1} ref={focus}>{record.inputs.symbol} · {record.status}</h2>
    <p>{cohorts[record.cohort]} · Registered {utc(record.registered_at)}</p>
    <TermsView terms={record.inputs} />
    {record.reason && <p>{record.reason}</p>}
    {record.score && <Figures score={record.score} />}
    {record.actual_net_return && <p>Voluntary actual return: {percent(record.actual_net_return)}.
      Self-reported and excluded from scores.</p>}
    {record.history.filter(e => e.action === "correct").map(e => <div className={styles.line} key={e.digest}>
      <h3>Correction · {utc(e.at)}</h3>
      <p>{e.reason}. Original result retained for scoring.</p>
      {e.score && <Figures score={e.score} />}
    </div>)}
    <details>
      <summary>Evidence and receipt history</summary>
      <small>Provider: {record.provider} · XNYS</small>
      {record.setup_digest && <small>Setup snapshot: {record.setup_digest}</small>}
      {record.history.map(e => <div key={e.digest} className={styles.line}>
        <strong>#{e.sequence} · {labels[e.action]} · {utc(e.at)}</strong>
        {e.feed_id && <small>{e.feed_id} · Evidence SHA-256: {e.evidence_digest}</small>}
        <small>Receipt: {e.digest}</small>
        {e.parent && <small>Previous receipt: {e.parent}</small>}
      </div>)}
    </details>
  </>;
}

function NextActions({ record, feeds, review, reset }: {
  record: Receipt; feeds: Feed[]; review: (change: Change) => void; reset: () => void;
}) {
  const { outcome_id, inputs } = record;
  const [actual, setActual] = useState("");
  const [reason, setReason] = useState("");
  const fixed = record.status === "pending" && inputs.mode === "historical";
  const [feed, setFeed] = useState(fixed ? inputs.feed_id : "");
  const compatible = feeds.filter(f => f.symbols.includes(inputs.symbol) && f.symbols.includes(inputs.benchmark));
  const select = <label>Outcome feed
    <select required value={feed} disabled={fixed} onChange={e => { reset(); setFeed(e.target.value); }}>
      <FeedOptions feeds={compatible} />
    </select>
  </label>;
  if (record.status === "pending") return <form className={styles.line} onSubmit={e => {
    e.preventDefault(); review({ action: "resolve", outcome_id, feed_id: feed });
  }}>
    {select}
    <button className="primary" type="submit">Review resolution</button>
  </form>;
  if (record.status !== "resolved") return null;
  return <>
    {!record.actual_net_return && <form className={styles.line} onSubmit={e => {
      e.preventDefault(); review({ action: "observe", outcome_id, actual_net_return: actual });
    }}>
      <h3>Voluntary observation</h3>
      <label>Actual net return (fraction)
        <input required value={actual} onChange={e => { reset(); setActual(e.target.value); }} />
      </label>
      <small>Optional. For a 2% loss enter -0.02. Do not include account details.</small>
      <button className="link" type="submit">Review observation</button>
    </form>}
    <details className={styles.line}>
      <summary>Link a correction</summary>
      <form onSubmit={e => {
        e.preventDefault(); review({ action: "correct", outcome_id, feed_id: feed, reason });
      }}>
        {select}
        <label>Reason for correction
          <input required maxLength={240} value={reason} onChange={e => { reset(); setReason(e.target.value); }} />
        </label>
        <button className="link" type="submit">Review correction</button>
      </form>
    </details>
  </>;
}

async function failureMessage(error: unknown) {
  if (error instanceof Response && error.status === 409) {
    const problem = await error.json().catch(() => null);
    if (typeof problem?.detail === "string") return problem.detail;
  }
  if (error instanceof Response && error.status === 422)
    return "Check distinct symbols, decimal values, session dates and the UTC deadline. Use YYYY-MM-DDTHH:MM:SSZ.";
  return "Outcome could not be verified. Check the saved link and local evidence, then reload.";
}

export function Outcomes() {
  const [feeds, setFeeds] = useState<Feed[]>([]);
  const [index, setIndex] = useState<Index>();
  const [draft, setDraft] = useState(blank);
  const [setup, setSetup] = useState<Setup>();
  const [record, setRecord] = useState<Receipt>();
  const [preview, setPreview] = useState<Review>();
  const [busy, setBusy] = useState("Opening outcomes…");
  const [error, setError] = useState("");
  const [matched, setMatched] = useState(false);
  const [blocked, setBlocked] = useState(false);
  const active = useRef(false);

  useEffect(() => {
    active.current = true;
    let cancelled = false;
    async function open() {
      const params = new URLSearchParams(location.search);
      const id = params.get("record");
      const parent = params.get("setup");
      if ((id !== null && parent !== null) ||
          [id, parent].some(v => v !== null && !/^[a-f0-9-]{36}$/.test(v))) throw Error();
      const [catalog, all, saved, trigger] = await Promise.all([
        request<{ feeds: Feed[] }>("/api/desk/market/catalog"), request<Index>(endpoint),
        id ? request<Receipt>(`${endpoint}/${id}`) : undefined,
        parent ? request<Setup>(`/api/desk/studies/${parent}`) : undefined,
      ]);
      if (cancelled) return;
      if (saved && id) setRecord(verified(saved, id));
      if (trigger) {
        if (trigger.study_id !== parent || trigger.kind !== "setup" ||
            !trigger.snapshot_digest || trigger.result.state !== "triggered") throw Error();
        setSetup(trigger);
        setDraft({ ...blank, setup_id: parent, symbol: trigger.result.symbol, feed_id: trigger.result.feed_id });
      }
      setFeeds(catalog.feeds);
      setIndex(all);
    }
    open().catch(() => {
      if (!cancelled) {
        setError("Outcome or setup could not be verified. Check the link, trigger and archive.");
        setBlocked(true);
      }
    }).finally(() => { if (!cancelled) setBusy(""); });
    return () => { cancelled = true; active.current = false; };
  }, []);

  function reset() {
    setPreview(undefined);
    setError("");
    setMatched(false);
  }

  async function review(change: Change) {
    if (busy) return;
    reset();
    setBusy("Checking evidence…");
    try {
      const next = await request<Review>(`${endpoint}/preview`, change);
      if (!active.current) return;
      if (!next.preview_digest || next.parent !== (record?.digest ?? null) ||
          (setup && !record && next.setup_digest !== setup.snapshot_digest) ||
          Object.entries(change).some(([k, v]) => next.inputs[k as keyof Change] !== v)) throw Error();
      setPreview({ ...next, submission_id: undefined });
    } catch (error) {
      if (active.current) setError(await failureMessage(error));
    } finally {
      if (active.current) setBusy("");
    }
  }

  async function save() {
    if (!preview || busy) return;
    const submission_id = preview.submission_id ?? crypto.randomUUID();
    setPreview({ ...preview, submission_id });
    setBusy("Saving receipt…");
    setError("");
    try {
      const saved = verified(await request<Receipt>(endpoint, {
        ...preview.inputs, preview_digest: preview.preview_digest, submission_id,
      }), record?.outcome_id);
      const step = saved.history.at(-1);
      if (step?.parent !== preview.parent || step.action !== preview.inputs.action) throw Error();
      if (!active.current) return;
      history.replaceState(null, "", `${route}&record=${encodeURIComponent(saved.outcome_id)}`);
      setRecord(saved);
      setPreview(undefined);
      setIndex(undefined);
      const refreshed = await request<Index>(endpoint).catch(() => undefined);
      if (active.current) {
        setIndex(refreshed);
        if (!refreshed) setError("Receipt saved. Reload to verify the scorecard.");
      }
    } catch (error) {
      if (!active.current) return;
      if (error instanceof Response && error.status < 500) {
        setPreview(undefined);
        setError(await failureMessage(error));
      } else setError("Save not confirmed. Retry the same submission to check its receipt.");
    } finally {
      if (active.current) setBusy("");
    }
  }

  async function replay() {
    if (!record || busy) return;
    reset();
    setIndex(undefined);
    setBusy(verifying);
    try {
      const next = verified(await request<Receipt>(`${endpoint}/${record.outcome_id}/replay`, {}), record.outcome_id);
      if (next.digest !== record.digest) throw Error();
      if (!active.current) return;
      // A deadline can change the projection without appending a receipt.
      setRecord(next);
      const refreshed = await request<Index>(endpoint);
      if (!active.current) return;
      if (refreshed.records.find(r => r.outcome_id === next.outcome_id)?.status !== next.status) throw Error();
      setIndex(refreshed);
      setMatched(true);
    } catch {
      if (!active.current) return;
      setRecord(undefined);
      setIndex(undefined);
      setBlocked(true);
      setError("Outcome could not be verified. Reload to check for a newer receipt or missing evidence.");
    } finally {
      if (active.current) setBusy("");
    }
  }

  if (blocked) return <><p role="alert">{error}</p><a href={route}>New forecast</a></>;
  if (!index && !record) return <p role="status">{busy}</p>;
  return <div className={styles.desk} aria-busy={!!busy}>
    {record ? <section className="composer" aria-label="Outcome receipt">
      {busy !== verifying && <ReceiptView record={record} />}
      <div className="row">
        <a href={route}>New forecast</a>
        <button className="link" disabled={!!busy} onClick={replay}>Replay outcome</button>
      </div>
      {matched && <p role="status">Replay matched the saved receipt.</p>}
      <fieldset disabled={!!busy}>
        <NextActions key={`${record.digest}:${record.status}`} feeds={feeds} record={record} reset={reset} review={review} />
      </fieldset>
    </section> : <form className="composer" aria-label="Register a forecast" onSubmit={e => {
      e.preventDefault(); if (!preview) void review(draft);
    }}>
      {!feeds.length && <p role="status">Import a reviewed daily feed and reload to register a forecast.</p>}
      <fieldset disabled={!!busy || !feeds.length}>
        <Editor draft={draft} setup={setup} feeds={feeds} edit={value => { reset(); setDraft(value); }} />
        {!preview && <button className="primary" type="submit">Review registration</button>}
      </fieldset>
    </form>}
    {busy && <p role="status">{busy}</p>}
    {error && <p role="alert" ref={focus} tabIndex={-1}>{error}</p>}
    {preview && <section className="answer" aria-label="Outcome preview">
      <h2 ref={focus} tabIndex={-1}>Review {labels[preview.inputs.action]}</h2>
      {preview.inputs.action === "register" && preview.cohort && <>
        <p>{cohorts[preview.cohort]} · {preview.provider}</p>
        <TermsView terms={preview.inputs} />
      </>}
      {preview.inputs.action !== "register" && record && <p>{record.inputs.symbol}
        {" · "}{record.inputs.start_session} to {record.inputs.horizon_session}
        {"feed_id" in preview.inputs && ` · ${preview.inputs.feed_id}`}</p>}
      {preview.status && <p>After confirmation: {preview.status}.</p>}
      {preview.also_resolving && <>
        <p>Confirm all {preview.also_resolving.length + 1} eligible forecasts in this group.
          Scores appear only after confirmation.</p>
        {preview.also_resolving.map(peer => <small key={peer.outcome_id}>
          Also included: {peer.outcome_id.slice(0, 8)} · {peer.feed_id}
        </small>)}
      </>}
      {preview.reason && <p>{preview.reason}</p>}
      {preview.score && <Figures score={preview.score} />}
      {preview.actual_net_return && <p>Voluntary actual return (fraction): {preview.actual_net_return}</p>}
      <p>Confirm to append a local receipt. No trade will be placed.</p>
      <div className="row">
        <button className="link" disabled={!!busy} onClick={reset}>Cancel preview</button>
        <button className="primary" disabled={!!busy} onClick={save}>
          {preview.submission_id ? "Retry" : "Confirm"} {labels[preview.inputs.action]}
        </button>
      </div>
    </section>}
    {index && <Scorecard index={index} />}
  </div>;
}
