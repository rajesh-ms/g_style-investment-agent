"use client";

import { useEffect, useRef, useState } from "react";
import { request } from "../research";
import styles from "./setups.module.css";

const route = "/?tool=setups";
const endpoint = "/api/desk/setups";
const focus = (element: HTMLElement | null) => element?.focus();
const utc = (time: string) => time.replace("T", " ").replace(/Z$/, " UTC");
const shares = (volume: number) => volume.toLocaleString("en-US");
const policies = {
  tie_policy: "invalidation_first", missing_policy: "withhold", exit_policy: "first_terminal",
} as const;

type Feed = { feed_id: string; label: string; symbols: string[]; first_session: string; last_session: string };
type Selection = { feed_id: string; symbol: string; start_session: string; decision_at: string };
type Draft = Selection & {
  name: string; version: string; trigger_close: string; min_volume: string;
  invalidate_close: string; expiry_sessions: string;
};
type Inputs = Selection & {
  basis: "as_traded";
  rule: typeof policies & {
    name: string; version: number; trigger_close: string; min_volume: number;
    invalidate_close: string; expiry_sessions: number;
  };
};
type Evidence = {
  inputs: Inputs; market_digest: string;
  sources: { provider: string; calendar: string; currency: string; basis: string;
    source_sha256: string; bars_sha256: string; manifest_sha256: string };
};
type Preview = Evidence & { sessions: string[]; preview_digest: string; submission_id?: string };
type Bar = { session: string; close: string; volume: number; available_at: string; revision: number };
type State = "watching" | "invalidated" | "triggered" | "expired";
type Study = {
  study_id: string; kind: string; status: string; decision_at: string; snapshot_digest: string;
  result: Evidence & {
    status: string; method: string; symbol: string; feed_id: string; decision_at: string;
    state: State; triggered_session: string | null;
    chart: Bar[]; timeline: { session: string; state: State }[];
  };
};

const blank: Draft = {
  feed_id: "", symbol: "", start_session: "", decision_at: "", name: "", version: "",
  trigger_close: "", min_volume: "", invalidate_close: "", expiry_sessions: "",
};
const fictional: Draft = {
  feed_id: "example-eod", symbol: "EXAMPLE-02", start_session: "2025-05-05",
  decision_at: "2025-05-06T22:00:00Z", name: "Fictional breakout", version: "1",
  trigger_close: "110", min_volume: "1000", invalidate_close: "90", expiry_sessions: "3",
};

function inputsFor(draft: Draft): Inputs {
  const { feed_id, symbol, start_session, decision_at, name, trigger_close, invalidate_close } = draft;
  return {
    feed_id, symbol, start_session, decision_at, basis: "as_traded",
    rule: { name, trigger_close, invalidate_close, version: Number(draft.version),
      min_volume: Number(draft.min_volume), expiry_sessions: Number(draft.expiry_sessions), ...policies },
  };
}

function Editor({ draft, feeds, edit }: { draft: Draft; feeds: Feed[]; edit: (draft: Draft) => void }) {
  const feed = feeds.find(item => item.feed_id === draft.feed_id);
  const change = (key: keyof Draft, value: string) => edit({ ...draft, [key]: value });
  const field = (key: keyof Draft, label: string, attrs: React.InputHTMLAttributes<HTMLInputElement>) =>
    <label>{label}
      <input required {...attrs} value={draft[key]} onChange={e => change(key, e.target.value)} />
    </label>;
  const price = { inputMode: "decimal", pattern: "(0|[1-9][0-9]{0,11})(\\.[0-9]{1,6})?",
    title: "Positive USD amount with up to six decimal places." } as const;
  const exampleAvailable = feeds.some(item =>
    item.feed_id === fictional.feed_id && item.symbols.includes(fictional.symbol));
  return <>
    <div className="row">
      <h2>Track a conditional setup</h2>
      {exampleAvailable && <button type="button" className="link" onClick={() => edit(fictional)}>
        Load fictional example
      </button>}
    </div>
    <p>Check historical closes against one rule. A trigger does not place an order or record a fill.</p>
    <div className={styles.grid}>
      <label>Price feed
        <select required value={draft.feed_id} onChange={e => edit({ ...draft, feed_id: e.target.value, symbol: "" })}>
          <option value="">Choose a reviewed feed</option>
          {feeds.map(item => <option key={item.feed_id} value={item.feed_id}>{item.label} ({item.feed_id})</option>)}
        </select>
      </label>
      <label>Symbol
        <select required disabled={!feed} value={draft.symbol} onChange={e => change("symbol", e.target.value)}>
          <option value="">Choose a symbol</option>
          {feed?.symbols.map(symbol => <option key={symbol}>{symbol}</option>)}
        </select>
      </label>
      {field("start_session", "First session", { type: "date", min: feed?.first_session, max: feed?.last_session })}
      {field("decision_at", "Decision time (UTC)", { maxLength: 32, "aria-describedby": "setup-time" })}
    </div>
    <small id="setup-time">Use YYYY-MM-DDTHH:MM:SSZ. Include 1–30 XNYS sessions through the last completed close.</small>
    <fieldset className={styles.rule}>
      <legend>Close and volume rule</legend>
      <div className={styles.grid}>
        {field("name", "Rule name", { maxLength: 80, pattern: ".*\\S.*" })}
        {field("version", "Rule version", { type: "number", min: 1, max: 9999 })}
        {field("trigger_close", "Trigger at or above (USD)", price)}
        {field("min_volume", "Minimum volume (shares)", { type: "number", min: 0, max: 1e12 })}
        {field("invalidate_close", "Invalidate at or below (USD)", price)}
        {field("expiry_sessions", "Expire after (sessions)", { type: "number", min: 1, max: 30 })}
      </div>
    </fieldset>
    <small>Both trigger conditions must hold at the same close. Invalidation takes priority, then trigger, then expiry.</small>
  </>;
}

function Terms({ evidence }: { evidence: Evidence }) {
  const { inputs, sources } = evidence;
  const { rule } = inputs;
  return <>
    <p><strong>{rule.name} · v{rule.version}</strong> for {inputs.symbol} from {inputs.start_session}.
      {" "}Decision time: {utc(inputs.decision_at)}.</p>
    <p>Invalidate at a close of {rule.invalidate_close} USD or less. Otherwise trigger at
      {" "}{rule.trigger_close} USD or more with at least {shares(rule.min_volume)} shares.
      {" "}Expire after {rule.expiry_sessions} {rule.expiry_sessions === 1 ? "session" : "sessions"}.</p>
    <p>{sources.provider} · {inputs.feed_id} · {sources.calendar} · As traded in USD.</p>
    <small>Use the first publication on each session date (UTC). Stop at the first terminal close.
      Missing data or a split blocks the review.</small>
  </>;
}

function Chart({ bars, selected }: { bars: Bar[]; selected: number }) {
  const prices = bars.map(b => Number(b.close));
  const low = Math.min(...prices);
  const high = Math.max(...prices);
  const maximum = Math.max(...bars.map(b => b.volume));
  const x = (i: number) => 300 * (i + 0.5) / bars.length;
  const y = (price: number) => low === high ? 50 : 90 - 80 * (price - low) / (high - low);
  const width = Math.min(32, 180 / bars.length);
  return <figure className={styles.figure} role="img"
    aria-label={`Close and volume from ${bars[0].session} through ${bars.at(-1)!.session}. Values in session history.`}>
    <div className={styles.axes}>
      <span>Close (USD)<strong>{low === high ? bars[0].close : `${low}–${high}`}</strong></span>
      <span>Shares<strong>0–{shares(maximum)}</strong></span>
    </div>
    <div>
      <svg viewBox="0 0 300 180" preserveAspectRatio="none" aria-hidden="true">
        <path d="M0 102H300 M0 179H300" stroke="var(--line)" />
        <line x1={x(selected)} x2={x(selected)} y1="0" y2="178" strokeDasharray="3 4" />
        <polyline points={prices.map((p, i) => `${x(i)},${y(p)}`).join(" ")} stroke="var(--teal)" />
        {bars.map((bar, i) => {
          const height = maximum ? 64 * bar.volume / maximum : 0;
          return <g key={bar.session}>
            <circle cx={x(i)} cy={y(prices[i])} r={selected === i ? 4 : 2}
              fill={selected === i ? "var(--ink)" : "var(--paper)"} stroke="var(--teal)" />
            <rect x={x(i) - width / 2} y={178 - height} width={width} height={height}
              fill={selected === i ? "var(--ink)" : "var(--teal)"} stroke="none" />
          </g>;
        })}
      </svg>
      <div className={styles.dates}>
        <span>{bars[0].session}</span>{bars.length > 1 && <span>{bars.at(-1)!.session}</span>}
      </div>
    </div>
  </figure>;
}

function History({ study, matched }: { study: Study; matched: boolean }) {
  const { timeline, chart, sources, market_digest, method } = study.result;
  const [step, setStep] = useState(timeline.length - 1);
  const bar = chart[step];
  return <>
    <Chart bars={chart} selected={step} />
    <p role="status" className={styles.current}>
      {matched && "Replay matched. "}<strong>{bar.session} · {timeline[step].state}</strong>
      {" · "}{bar.close} USD · {shares(bar.volume)} shares
    </p>
    <div className={styles.steps}>
      <button className="link" disabled={!step} onClick={() => setStep(step - 1)}>Previous session</button>
      <span>{step + 1} of {timeline.length}</span>
      <button className="link" disabled={step === timeline.length - 1} onClick={() => setStep(step + 1)}>
        Next session
      </button>
    </div>
    <table>
      <caption>Session history</caption>
      <thead><tr><th scope="col">Date</th><th scope="col">Close (USD)</th>
        <th scope="col">Shares</th><th scope="col">State</th></tr></thead>
      <tbody>{chart.map((point, i) =>
        <tr key={point.session} aria-current={step === i ? "step" : undefined}>
          <th scope="row">{point.session}</th><td>{point.close}</td>
          <td>{shares(point.volume)}</td><td>{timeline[i].state}</td>
        </tr>)}</tbody>
    </table>
    <details>
      <summary>Price evidence</summary>
      <div className="proof">
        {chart.map(point => <small key={point.session}>{point.session} · Revision {point.revision} ·
          Published {utc(point.available_at)}</small>)}
        <small>Source SHA-256: {sources.source_sha256}</small>
        <small>Bars SHA-256: {sources.bars_sha256}</small>
        <small>Manifest SHA-256: {sources.manifest_sha256}</small>
        <small>Market evidence: {market_digest}</small>
        <small>Method: {method}</small>
        <small>Study: {study.study_id}</small>
        <small>Receipt: {study.snapshot_digest}</small>
      </div>
    </details>
  </>;
}

class Mismatch extends Error {}

// Match the journal's microsecond precision without rounding via JS Date.
function canonicalUtc(value: string) {
  return value.replace(/\+00:00$/, "Z").replace(/\.(\d{1,6})Z$/, (_, fraction: string) =>
    Number(fraction) === 0 ? "Z" : `.${fraction.padEnd(6, "0")}Z`);
}

function checkInputs(evidence: Evidence, expected: Inputs) {
  const { inputs, sources } = evidence;
  if (!evidence.market_digest || sources.basis !== "as_traded" || sources.currency !== "USD" ||
      sources.calendar !== "XNYS" || inputs.feed_id !== expected.feed_id || inputs.symbol !== expected.symbol ||
      inputs.start_session !== expected.start_session || inputs.basis !== "as_traded" ||
      inputs.decision_at !== canonicalUtc(expected.decision_at) ||
      (Object.keys(expected.rule) as (keyof Inputs["rule"])[]).some(k => inputs.rule[k] !== expected.rule[k]))
    throw new Mismatch();
}

function verify(study: Study, id?: string) {
  const { result } = study;
  if (study.kind !== "setup" || !study.study_id || (id && id !== study.study_id) ||
      !study.snapshot_digest || study.status !== "verified" || result.status !== study.status ||
      result.method !== "setup-close-v1" || study.decision_at !== result.decision_at ||
      result.chart.length !== result.timeline.length || !result.chart.length ||
      result.chart[0].session !== result.inputs.start_session ||
      result.timeline.some((row, i) => row.session !== result.chart[i].session) ||
      result.state !== result.timeline.at(-1)?.state ||
      result.triggered_session !== (result.state === "triggered" ? result.chart.at(-1)?.session : null))
    throw new Mismatch();
  checkInputs(result, { ...result.inputs, feed_id: result.feed_id, symbol: result.symbol,
    decision_at: result.decision_at, rule: { ...result.inputs.rule, ...policies } });
  return study;
}

async function read(id: string, replay = false) {
  if (!/^[a-f0-9-]{36}$/.test(id)) throw new Mismatch();
  const url = `/api/desk/studies/${id}`;
  return verify(await request<Study>(replay ? `${url}/replay` : url, replay ? {} : undefined), id);
}

type Action = "review" | "confirm" | "replay";

export function Setups() {
  const [feeds, setFeeds] = useState<Feed[]>([]);
  const [draft, setDraft] = useState(blank);
  const [preview, setPreview] = useState<Preview>();
  const [study, setStudy] = useState<Study>();
  const [pending, setPending] = useState<Action | "open" | undefined>("open");
  const [error, setError] = useState("");
  const [matched, setMatched] = useState(false);
  const active = useRef(false);

  useEffect(() => {
    active.current = true;
    let cancelled = false;
    const id = new URLSearchParams(location.search).get("record");
    Promise.allSettled([
      request<{ feeds: Feed[] }>("/api/desk/market/catalog"),
      id === null ? undefined : read(id),
    ]).then(([catalog, saved]) => {
      if (cancelled) return;
      if (catalog.status === "fulfilled") setFeeds(catalog.value.feeds);
      if (saved.status === "fulfilled") setStudy(saved.value);
      else setError("Saved setup could not be verified. Check the link and local archive.");
      setPending(undefined);
    });
    return () => { cancelled = true; active.current = false; };
  }, []);

  function edit(next: Draft) {
    if (new URLSearchParams(location.search).has("record")) history.replaceState(null, "", route);
    setDraft(next);
    setPreview(undefined);
    setError("");
  }

  async function perform(action: Action) {
    if (pending) return;
    setPending(action);
    setError("");
    setMatched(false);
    try {
      if (action === "review") {
        const inputs = inputsFor(draft);
        const next = await request<Preview>(`${endpoint}/preview`, inputs);
        if (!active.current) return;
        checkInputs(next, inputs);
        if (!next.preview_digest || next.sessions[0] !== inputs.start_session) throw new Mismatch();
        setPreview({ ...next, submission_id: undefined });
      } else if (action === "confirm" && preview) {
        const submission_id = preview.submission_id ?? crypto.randomUUID();
        setPreview({ ...preview, submission_id });
        const saved = verify(await request<Study>(endpoint, {
          ...preview.inputs, preview_digest: preview.preview_digest, submission_id,
        }));
        if (!active.current) return;
        checkInputs(saved.result, preview.inputs);
        if (saved.result.market_digest !== preview.market_digest) throw new Mismatch();
        history.replaceState(null, "", `${route}&record=${encodeURIComponent(saved.study_id)}`);
        setStudy(saved);
        setPreview(undefined);
      } else if (action === "replay" && study) {
        const replay = await read(study.study_id, true);
        if (!active.current) return;
        if (replay.snapshot_digest !== study.snapshot_digest || replay.result.market_digest !== study.result.market_digest)
          throw new Mismatch();
        setStudy(replay);
        setMatched(true);
      }
    } catch (failure) {
      if (!active.current) return;
      const rejected = failure instanceof Mismatch || (failure instanceof Response && failure.status < 500);
      if (action === "confirm" && !rejected) {
        setError("Save not confirmed. Retry to check the same submission.");
      } else {
        setPreview(undefined);
        setStudy(undefined);
        if (action === "replay") {
          setError("Replay could not be verified. Check the local archive and reload the saved link.");
        } else if (failure instanceof Response && failure.status === 422) {
          setError("Check the UTC time and rule. Use positive prices and whole numbers for version, volume and expiry.");
        } else {
          setError("Check the feed, symbol and session dates. Each close needs same-day evidence by the cutoff. Review again.");
        }
      }
    } finally {
      if (active.current) setPending(undefined);
    }
  }

  if (pending === "open") return <p role="status">Opening setup…</p>;
  return <div className={styles.desk} aria-busy={!!pending}>
    {!study && <form className="composer" aria-label="Setup rule" onSubmit={event => {
      event.preventDefault();
      if (!preview && feeds.length) void perform("review");
    }}>
      {!feeds.length && <p role="status">No reviewed prices available. Check the local market import and reload.</p>}
      <fieldset disabled={!!pending || !feeds.length}>
        <Editor draft={draft} feeds={feeds} edit={edit} />
        {!preview && <div className={styles.actions}>
          <button type="submit" className="primary">{pending === "review" ? "Preparing preview…" : "Review setup"}</button>
        </div>}
      </fieldset>
    </form>}
    {error && <p role="alert" tabIndex={-1} ref={focus}>{error}</p>}
    {preview && <section className="answer" aria-label="Setup preview">
      <h2 tabIndex={-1} ref={focus}>Review setup</h2>
      <Terms evidence={preview} />
      <p>Review window: {preview.sessions.length} {preview.sessions.length === 1 ? "close" : "closes"} through
        {" "}{preview.sessions.at(-1)}. Confirm to save this rule and its historical replay locally.</p>
      <div className={styles.actions}>
        <button className="primary" disabled={!!pending} onClick={() => perform("confirm")}>
          {pending === "confirm" ? "Saving…" : preview.submission_id ? "Retry setup" : "Confirm setup"}
        </button>
      </div>
    </section>}
    {study && <section className="answer" aria-label="Setup replay" tabIndex={-1} ref={focus}>
      <h2>{study.result.symbol} · {study.result.state}</h2>
      <p>Historical replay only. No order or fill was recorded.</p>
      <Terms evidence={study.result} />
      <History study={study} matched={matched} />
      <div className={styles.actions}>
        <a href={route}>New setup</a>
        <button className="link" disabled={!!pending} onClick={() => perform("replay")}>
          {pending === "replay" ? "Checking…" : "Replay setup"}
        </button>
        {study.result.state === "triggered" &&
          <a href={`/?tool=outcomes&setup=${encodeURIComponent(study.study_id)}`}>Review outcome</a>}
      </div>
    </section>}
  </div>;
}
