"use client";

import { useEffect, useRef, useState } from "react";
import { request } from "../research";
import styles from "./backtest.module.css";

const endpoint = "/api/desk/backtests";
const route = "/?tool=backtest";
const link = (id: string) => `${route}&record=${encodeURIComponent(id)}`;
const focus = (node: HTMLElement | null) => node?.focus();
const utc = (s: string) => s.replace("T", " ").replace(/Z$/, " UTC");
type Feed = { feed_id: string; label: string; first_session: string; last_session: string; symbols: string[] };
type Exit = { session: string; known_at: string; source: string; kind: string; recovery: string | null };
type Member = { symbol: string; entered: string; known_at: string; source: string; exit: Exit | null };
type Signal = { symbol: string; period: string; available_at: string; change_pp: string; source: string };
type Dataset = {
  feed_id: string; start: string; holdout: string; end: string; universe: string;
  benchmark: string; members: Member[]; signals: Signal[];
};
const policies = {
  tie: "symbol_asc", allocation: "one_winner", funding: "cash", fill: "next_open", basis: "as_traded",
  rounding: "whole_down", dividends: "cash_effective", splits: "before_open", delisting: "cash_recovery",
  exit: "rotate_or_exit", missing: "exclude_signal_block_price", final: "mark_close",
};
const emptyRule = {
  name: "", version: "", threshold_pp: "", ranking: "", comparison: "", cash: "", fee: "",
  slippage_bps: "", calendar: "", cutoff: "",
};
type Draft = typeof emptyRule;
type Rule = Omit<Draft, "version"> & typeof policies & { version: number };
type Interval = "training" | "holdout" | "seen";
type Bar = { session: string; revision: number; available_at: string; volume: number };
type Entry = {
  session: string; event: string; symbol: string; price: string; shares: number; position: number;
  cash: string; net: string; fee: string; slippage: string; source: Bar | Exit;
};
type Account = {
  value: string; mark: string; symbol: string | null; shares: number; cash: string;
  ledger: Entry[]; final_bar: Bar | null;
};
type Step = { session: string; cutoff: string; fill: string };
type Decision = Step & { winner: string | null; eligible: Signal[]; excluded: (Partial<Signal> & { reason: string })[] };
type Receipt = {
  kind: string; action: string; study_id: string; parent_id: string | null; sequence: number;
  snapshot_digest: string; method: string; status: string; created_at: string;
  result: {
    dataset?: Dataset; manifest: string; source_sha256: string; bars_sha256: string; provider: string;
    experiment_id: string; rule: Rule; interval: Interval; already_seen: boolean;
    start: string; end: string; schedule: Step[]; reason?: string; attempt?: string;
    strategy: Account; benchmark: Account; decisions: Decision[]; market_digest: string;
  };
};
const emptyMember: Member = { symbol: "", entered: "", known_at: "", source: "", exit: null };
const emptySignal: Signal = { symbol: "", period: "", available_at: "", change_pp: "", source: "" };
const blank: Dataset = {
  feed_id: "", start: "", holdout: "", end: "", universe: "", benchmark: "",
  members: [emptyMember], signals: [emptySignal],
};
const example: Dataset = {
  feed_id: "example-eod", start: "2025-01-31", holdout: "2025-03-31", end: "2025-05-09",
  universe: "dated", benchmark: "EXAMPLE-INDEX",
  members: ["EXAMPLE-02", "EXAMPLE-03"].map(symbol => ({
    symbol, entered: "2025-01-31", known_at: "2025-01-30T21:00:00Z", source: `Fictional roster: ${symbol}`, exit: null,
  })),
  signals: ["EXAMPLE-02", "EXAMPLE-03"].map((symbol, i) => ({
    symbol, period: "2024-12-31", available_at: "2025-01-31T21:00:00Z", change_pp: i ? "1" : "2",
    source: `Fictional observation: ${symbol}`,
  })),
};
const sampleRule = {
  name: "Fictional margin change", version: "1", threshold_pp: "0", ranking: "highest", comparison: "gte",
  cash: "5000", fee: "1", slippage_bps: "0", calendar: "month_end", cutoff: "close",
};
const labels = { training: "Training", holdout: "Locked holdout", seen: "Already seen · exploration" };
const field = (label: string, value: string, onChange: (v: string) => void,
  props: React.InputHTMLAttributes<HTMLInputElement> = {}) =>
  <label>{label}<input required maxLength={160} {...props} value={value} onChange={e => onChange(e.target.value)} /></label>;
const select = (label: string, value: string, onChange: (v: string) => void, options: Record<string, string>) =>
  <label>{label}<select required value={value} onChange={e => onChange(e.target.value)}>
    <option value="">Choose…</option>
    {Object.entries(options).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
  </select></label>;
const choices = (symbols: string[]) => Object.fromEntries(symbols.map(s => [s, s]));

function DatasetEditor({ feeds, data, edit, load }: {
  feeds: Feed[]; data: Dataset; edit: (data: Dataset) => void; load: () => void;
}) {
  const feed = feeds.find(f => f.feed_id === data.feed_id);
  const session = { type: "date", min: feed?.first_session, max: feed?.last_session };
  const change = (patch: Partial<Dataset>) => edit({ ...data, ...patch });
  const member = (index: number, patch: Partial<Member>) =>
    change({ members: data.members.map((m, i) => i === index ? { ...m, ...patch } : m) });
  const observation = (index: number, patch: Partial<Signal>) =>
    change({ signals: data.signals.map((s, i) => i === index ? { ...s, ...patch } : s) });
  return <>
    <div className="row">
      <h2>Reserve the final interval</h2>
      {feeds.some(f => f.feed_id === example.feed_id) &&
        <button type="button" className="link" onClick={load}>Load fictional example</button>}
    </div>
    <p>Freeze the evidence and dates before trying any rules. The final interval stays sealed until you lock
      a training trial. Dates cannot overlap another experiment in this journal.</p>
    <div className={styles.grid}>
      {select("Reviewed prices", data.feed_id, feed_id => change({ feed_id, benchmark: "", members: [emptyMember], signals: [emptySignal] }),
        Object.fromEntries(feeds.map(f => [f.feed_id, `${f.label} (${f.feed_id})`])))}
      {select("Benchmark", data.benchmark, benchmark => change({ benchmark }), choices(feed?.symbols ?? []))}
      {field("First training session", data.start, start => change({ start }), session)}
      {field("First holdout session", data.holdout, holdout => change({ holdout }), session)}
      {field("Final session", data.end, end => change({ end }), session)}
      {select("Universe", data.universe, universe => change({ universe }),
        { dated: "Dated membership", fixed: "Fixed basket illustration" })}
    </div>
    <small>Use XNYS sessions, including a rebalance and the next open on each side. Enter UTC timestamps as
      YYYY-MM-DDTHH:MM:SSZ. Fixed baskets start together and have no exits.</small>
    {data.members.map((m, i) => <fieldset key={i}>
      <legend>Member {i + 1}</legend>
      <div className={styles.grid}>
        {select("Symbol", m.symbol, symbol => member(i, { symbol }), choices(feed?.symbols ?? []))}
        {field("Entry session", m.entered, entered => member(i, { entered }), { type: "date" })}
        {field("Membership known (UTC)", m.known_at, known_at => member(i, { known_at }))}
        {field("Membership source", m.source, source => member(i, { source }))}
        {select("Exit event", m.exit?.kind ?? "none", kind => member(i, { exit: kind === "none" ? null :
          { kind, session: "", known_at: "", source: "", recovery: kind === "delist" ? "" : null } }),
        { none: "No exit", leave: "Leave at open", delist: "Delist for cash" })}
        {m.exit && <>
          {field("Exit session", m.exit.session, session => member(i, { exit: { ...m.exit!, session } }), session)}
          {field("Exit known (UTC)", m.exit.known_at, known_at => member(i, { exit: { ...m.exit!, known_at } }))}
          {field("Exit source", m.exit.source, source => member(i, { exit: { ...m.exit!, source } }))}
          {m.exit.kind === "delist" && field("Recovery per share (USD)", m.exit.recovery ?? "",
            recovery => member(i, { exit: { ...m.exit!, recovery } }))}
        </>}
        {data.members.length > 1 && <button type="button" className="link"
          onClick={() => change({ members: data.members.filter((_, j) => j !== i) })}>Remove member {i + 1}</button>}
      </div>
    </fieldset>)}
    <button type="button" className="link" disabled={data.members.length >= 12}
      onClick={() => change({ members: [...data.members, emptyMember] })}>Add member</button>
    <h3>Supplied operating margin changes</h3>
    <p>Enter comparable changes in percentage points. These observations are supplied by you, not verified filings.
      Add corrections as new observations with their own publication time.</p>
    {data.signals.map((s, i) => <fieldset key={i}>
      <legend>Observation {i + 1}</legend>
      <div className={styles.grid}>
        {select("Member symbol", s.symbol, symbol => observation(i, { symbol }), choices(data.members.map(m => m.symbol).filter(Boolean)))}
        {field("Period end", s.period, period => observation(i, { period }), { type: "date" })}
        {field("Available (UTC)", s.available_at, available_at => observation(i, { available_at }))}
        {field("Change (pp)", s.change_pp, change_pp => observation(i, { change_pp }))}
        {field("Observation source", s.source, source => observation(i, { source }))}
        <button type="button" className="link" onClick={() => change({ signals: data.signals.filter((_, j) => j !== i) })}>
          Remove observation {i + 1}</button>
      </div>
    </fieldset>)}
    <div className="row">
      <button type="button" className="link" disabled={data.signals.length >= 500}
        onClick={() => change({ signals: [...data.signals, emptySignal] })}>Add observation</button>
      <button className="primary">Freeze intervals</button>
    </div>
  </>;
}

function RuleEditor({ rule, edit }: { rule: Draft; edit: (rule: Draft) => void }) {
  const change = (key: keyof Draft) => (v: string) => edit({ ...rule, [key]: v });
  return <div className={styles.grid}>
    {field("Rule name", rule.name, change("name"))}
    {field("Rule version", rule.version, change("version"), { type: "number", min: 1, max: 9999 })}
    {select("Margin change", rule.comparison, change("comparison"), { gte: "At least", lte: "At most" })}
    {field("Threshold (pp)", rule.threshold_pp, change("threshold_pp"))}
    {select("Rank eligible changes", rule.ranking, change("ranking"), { highest: "Highest first", lowest: "Lowest first" })}
    {select("Rebalance", rule.calendar, change("calendar"), { month_end: "Last session of month", week_end: "Last session of week" })}
    {select("Signal cutoff", rule.cutoff, change("cutoff"), { close: "XNYS close", "22_utc": "22:00 UTC" })}
    {field("Starting cash (USD)", rule.cash, change("cash"))}
    {field("Fixed fee (USD)", rule.fee, change("fee"))}
    {field("Adverse slippage (bp)", rule.slippage_bps, change("slippage_bps"))}
  </div>;
}

function Evidence({ frozen }: { frozen: Receipt }) {
  const { dataset: d, provider, manifest, source_sha256, bars_sha256 } = frozen.result;
  if (!d) return null;
  return <>
    <p><strong>{d.universe === "fixed" ? "Fixed basket illustration" : "Dated universe · supplied membership"}</strong>
      {" · "}{d.feed_id} · {provider} · XNYS · Benchmark: {d.benchmark}</p>
    <p>Training starts {d.start}. Holdout: {d.holdout} through {d.end}.</p>
    <details>
      <summary>Frozen members, observations and sources</summary>
      <div className="proof">
        {d.members.map(m => <p key={m.symbol}><strong>{m.symbol}</strong> entered {m.entered}.
          {" "}{m.source}, known {utc(m.known_at)}.
          {m.exit && <> Exit: {m.exit.kind} on {m.exit.session}, {m.exit.source}, known {utc(m.exit.known_at)}.
            {m.exit.recovery !== null && ` Recovery ${m.exit.recovery} USD per share.`}</>}</p>)}
        {d.signals.map((s, i) => <p key={i}>{s.symbol} · {s.period} · {s.change_pp} pp ·
          {" "}{s.source}, available {utc(s.available_at)}</p>)}
        <small>Membership and observations are supplied, not independently verified.</small>
        <small>Manifest SHA-256: {manifest}</small>
        <small>Source SHA-256: {source_sha256}</small>
        <small>Bars SHA-256: {bars_sha256}</small>
      </div>
    </details>
  </>;
}

function Terms({ plan }: { plan: Receipt["result"] }) {
  const r = plan.rule;
  return <>
    <p><strong>{r.name} · v{r.version}</strong> · {plan.start} through {plan.end}</p>
    <p>Choose the {r.ranking} eligible operating margin change {r.comparison === "gte" ? "at least" : "at most"}
      {" "}{r.threshold_pp} pp at {r.calendar === "month_end" ? "month" : "week"} end.
      {" "}Use the latest reported period and revision available by {r.cutoff === "close" ? "the XNYS close" : "22:00 UTC"}.
      Break ties by ascending symbol. Exclude missing signals.</p>
    <p>Each account starts with {r.cash} USD. Trade at the next as-traded open with {r.slippage_bps} bp
      adverse slippage and {r.fee} USD per fill. Sell first, then buy as many whole shares as cash permits.
      Keep the same winner, exit to cash if none qualifies. Buy and hold the benchmark from the first fill date.</p>
    <p>Apply splits before dividends on carried shares. Credit cash on the effective date.
      Sell departures at the open or take the stated delisting recovery. Missing prices block results.
      Mark remaining shares at the final close. Settle to cents, half up.</p>
    <details>
      <summary>{plan.schedule.length} scheduled decisions · first open {plan.schedule[0].fill}</summary>
      {plan.schedule.map(step => <small key={step.session}>{utc(step.cutoff)} → {step.fill} open</small>)}
    </details>
  </>;
}

function Ledger({ title, account }: { title: string; account: Account }) {
  return <>
    <h3>{title} · {account.value} USD</h3>
    <p>{account.cash} USD cash{account.symbol && <> plus {account.shares} {account.symbol} at {account.mark} USD
      on {account.final_bar?.session}</>}.</p>
    <small className={styles.cue}>Scroll horizontally for fees, positions and cash. The session stays in view.</small>
    <div className={styles.scroll} tabIndex={0} role="region" aria-label={`${title} cash movements`}>
      <table aria-label={`${title} ledger`}>
        <thead><tr>{["Session", "Event", "Symbol", "Shares", "Open / rate", "Fee", "Slip", "Net USD", "Position", "Cash USD"]
          .map(col => <th key={col} scope="col">{col}</th>)}</tr></thead>
        <tbody>{account.ledger.map((e, i) => <tr key={i}>
          <th scope="row">{e.session}</th><td>{e.event}</td><td>{e.symbol}</td><td>{e.shares}</td>
          <td>{e.price}</td><td>{e.fee}</td><td>{e.slippage}</td><td>{e.net}</td><td>{e.position}</td><td>{e.cash}</td>
        </tr>)}</tbody>
      </table>
      {!account.ledger.length && <p>No transactions. Cash retained.</p>}
    </div>
    <details>
      <summary>{title} price and action evidence</summary>
      {account.ledger.map((e, i) => <small key={i}>{e.session} · {e.symbol} · {e.event} ·
        {" "}{"available_at" in e.source ? `${utc(e.source.available_at)}${e.source.revision ?
          ` · revision ${e.source.revision} · volume ${e.source.volume}` : ""}` :
          `${e.source.source} · ${utc(e.source.known_at)}`}</small>)}
      {account.final_bar && <small>Mark: {utc(account.final_bar.available_at)} · revision {account.final_bar.revision}</small>}
    </details>
  </>;
}

function Reconciliation({ plan }: { plan: Receipt["result"] }) {
  return <>
    <Ledger title="Strategy" account={plan.strategy} />
    <Ledger title="Benchmark" account={plan.benchmark} />
    <details>
      <summary>Ranking and exclusions by decision time</summary>
      {plan.decisions.map(d => <div className="proof" key={d.session}>
        <strong>{utc(d.cutoff)} · {d.winner ?? "Cash"}</strong>
        {d.eligible.map((s, i) => <small key={i}>{i + 1}. {s.symbol} · {s.change_pp} pp · {s.period} ·
          {" "}{s.source}, {utc(s.available_at)}</small>)}
        {d.excluded.map((s, i) => <small key={i}>{s.symbol}: {s.reason}
          {s.available_at && ` · ${s.change_pp} pp · ${s.source}, ${utc(s.available_at)}`}</small>)}
      </div>)}
    </details>
    <small>Market snapshot: {plan.market_digest}</small>
  </>;
}

const journal = () => request<{ events: Receipt[] }>(endpoint).then(r => r.events);
async function loadCatalog(): Promise<Feed[] | null> {
  try {
    const { feeds } = await request<{ feeds: Feed[] }>("/api/desk/market/catalog");
    const text = (v: unknown) => typeof v === "string" && v.trim().length > 0;
    if (!Array.isArray(feeds) || !feeds.every(f => f && text(f.feed_id) && text(f.label) &&
      text(f.first_session) && text(f.last_session) && Array.isArray(f.symbols) &&
      f.symbols.length > 0 && f.symbols.every(text))) return null;
    return feeds;
  } catch {
    return null;
  }
}

async function read(id: string, replay = false) {
  if (!/^[\da-f-]{36}$/.test(id)) throw Error();
  const saved = await request<Receipt>(`${endpoint}/${id}${replay ? "/replay" : ""}`, replay ? {} : undefined);
  if (saved.kind !== "backtest" || saved.method !== "cash-rotation-v1" || !saved.snapshot_digest ||
      saved.study_id !== id) throw Error();
  return saved;
}

export function Backtest() {
  const [feeds, setFeeds] = useState<Feed[] | null>();
  const [events, setEvents] = useState<Receipt[]>([]);
  const [current, setCurrent] = useState<Receipt>();
  const [data, setData] = useState(blank);
  const [draft, setDraft] = useState(emptyRule);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState("Opening history…");
  const [error, setError] = useState("");
  const [matched, setMatched] = useState(false);
  const active = useRef(false);
  const retry = useRef({ key: "", id: "" });
  const experiment = current?.action === "freeze" ? current.study_id : current?.result.experiment_id;
  const frozen = events.find(e => e.study_id === experiment && e.action === "freeze");
  const related = events.filter(e => experiment && e.result.experiment_id === experiment);
  const locked = related.find(e => e.action === "lock");
  const consumed = related.find(e => e.action === "simulation" && e.result.interval === "holdout");
  const preview = current?.action === "preview" ? current : undefined;
  const record = current?.action === "simulation" ? current : undefined;
  const closed = preview && (related.some(e => e.parent_id === preview.study_id &&
    ["simulation", "reject"].includes(e.action)) || (locked && preview.result.interval === "training")
    || (consumed && preview.result.interval === "holdout"));
  const editable = frozen && !record && (!locked || consumed) && preview?.result.interval !== "holdout";

  useEffect(() => {
    active.current = true;
    let cancelled = false;
    const id = new URLSearchParams(location.search).get("record");
    Promise.all([journal(), loadCatalog(),
      id === null ? undefined : read(id)]).then(([history, catalog, saved]) => {
      if (cancelled) return;
      setEvents(history);
      setFeeds(catalog);
      if (saved) {
        if (saved.snapshot_digest !== history.find(e => e.study_id === id)?.snapshot_digest) throw Error();
        setCurrent(saved);
        const rule = saved.result.rule;
        if (rule) setDraft({ ...rule, version: String(rule.version) });
      }
    }).catch(() => {
      if (!cancelled) setError("Could not verify this record. Check the link and local evidence.");
    }).finally(() => { if (!cancelled) setBusy(""); });
    return () => { cancelled = true; active.current = false; };
  }, []);

  function show(next: Receipt) {
    setCurrent(next);
    setMatched(false);
    setError("");
    setReason("");
    history.replaceState(null, "", link(next.study_id));
  }

  function edit(next: Draft) {
    if (preview && frozen) {
      if (next.version === draft.version) next.version = String(Number(next.version) + 1);
      show(frozen);
    }
    setDraft(next);
    setError("");
  }

  async function submit(path: string, body: object) {
    if (busy) return;
    setBusy("Checking journal…");
    setError("");
    setMatched(false);
    try {
      const key = JSON.stringify([path, body]);
      if (retry.current.key !== key) retry.current = { key, id: crypto.randomUUID() };
      const saved = await request<Receipt>(endpoint + path, { ...body, submission_id: retry.current.id });
      const list = await journal();
      if (!active.current) return;
      if (saved.kind !== "backtest" || saved.method !== "cash-rotation-v1" || !saved.snapshot_digest ||
          saved.snapshot_digest !== list.find(e => e.study_id === saved.study_id)?.snapshot_digest ||
          (path !== "/freeze" && saved.result.experiment_id !== experiment) ||
          (path === "" && saved.parent_id !== preview?.study_id)) throw Error();
      retry.current.key = "";
      setEvents(list);
      show(saved);
    } catch (failure) {
      if (!active.current) return;
      if (failure instanceof Response && failure.status < 500) {
        retry.current.key = "";
        const message = await failure.json().catch(() => null);
        const list = await journal().catch(() => null);
        if (!active.current) return;
        if (list) setEvents(list);
        setError(typeof message?.detail === "string" ? message.detail : "Check the dates, observations and rule.");
      } else setError("Save not confirmed. Retry without changes to check the same submission.");
    } finally {
      if (active.current) setBusy("");
    }
  }

  async function replay(saved: Receipt) {
    setBusy("Replaying simulation…");
    setMatched(false);
    setError("");
    try {
      const reopened = await read(saved.study_id, true);
      if (reopened.snapshot_digest !== saved.snapshot_digest) throw Error();
      if (active.current) {
        setCurrent(reopened);
        setMatched(true);
      }
    } catch {
      if (active.current) {
        setCurrent(undefined);
        setError("Replay could not be verified. Check the archived evidence and reload.");
      }
    } finally {
      if (active.current) setBusy("");
    }
  }

  if (busy === "Opening history…") return <p role="status">{busy}</p>;
  const reference = { preview_id: preview?.study_id, preview_digest: preview?.snapshot_digest };
  return <div className={styles.desk} aria-busy={!!busy}>
    <p className={styles.notice}>Historical simulation only. No live performance, orders or trading authority.</p>
    {busy && <p role="status">{busy}</p>}
    {!frozen && <form className="composer" onSubmit={e => {
      e.preventDefault();
      void submit("/freeze", { dataset: data });
    }}>
      {feeds === null && <p role="alert">Could not verify the market catalog. Check the local archive and reload.</p>}
      {feeds?.length === 0 && <p role="status">Import a reviewed price feed locally, then reload.</p>}
      <fieldset disabled={!!busy || !feeds?.length}>
        <DatasetEditor feeds={feeds ?? []} data={data} edit={next => { setData(next); setDraft(emptyRule); setError(""); }}
          load={() => { setData(example); setDraft(sampleRule); setError(""); }} />
      </fieldset>
    </form>}
    {frozen && !record && <section className="composer">
      <h2 key={current?.study_id} tabIndex={-1} ref={focus}>{consumed ? "Already seen · exploration" :
        locked ? "Rule locked" : "Training rule"}</h2>
      <Evidence frozen={frozen} />
      {editable && <form onSubmit={e => {
        e.preventDefault();
        if (!preview) void submit("/preview", { experiment_id: experiment, interval: consumed ? "seen" : "training",
          rule: { ...policies, ...draft, version: Number(draft.version) } });
      }}>
        <fieldset disabled={!!busy}>
          <RuleEditor rule={draft} edit={edit} />
          <small>Use a new version for changed terms. Cash and fees use up to two decimal places.</small>
          {!preview && <button className="primary" type="submit">Preview trial</button>}
        </fieldset>
      </form>}
      {locked && !consumed && !preview && <>
        <p>{locked.result.rule.name} · v{locked.result.rule.version}. The next preview shows terms and dates only.</p>
        <button className="primary" disabled={!!busy} onClick={() => submit("/preview",
          { experiment_id: experiment, interval: "holdout" })}>Preview holdout</button>
      </>}
    </section>}
    {error && <p role="alert" tabIndex={-1} ref={focus}>{error}</p>}
    {preview && <section className="answer" aria-label="Simulation preview" tabIndex={-1} ref={focus}>
      <h2>{labels[preview.result.interval]} preview</h2>
      <Terms plan={preview.result} />
      {closed ? <p>Preview closed. Open a record from history.</p> : <>
        {preview.result.interval === "holdout" &&
          <p>This consumes the interval even if evidence fails. Later explorations will be marked already seen.</p>}
        <button className="primary" disabled={!!busy} onClick={() => submit("", reference)}>
          {preview.result.interval === "holdout" ? "Consume holdout once" : "Confirm simulation"}</button>
        {preview.result.interval !== "holdout" && <div className={styles.grid}>
          {field("Rejection reason", reason, setReason, { maxLength: 300, disabled: !!busy })}
          <button className="link" disabled={!!busy || !reason.trim()}
            onClick={() => submit("/reject", { ...reference, reason })}>Reject variant</button>
        </div>}
      </>}
    </section>}
    {record && frozen && <section className="answer" aria-label="Simulation record" tabIndex={-1} ref={focus}>
      <div className="row">
        <h2>{labels[record.result.interval]}</h2>
        <span className="verdict">Simulation only</span>
      </div>
      {matched && <p role="status">Replay matched the saved evidence and result.</p>}
      <Evidence frozen={frozen} />
      {record.status === "verified" ? <Reconciliation plan={record.result} /> :
        <p role="alert">Simulation failed: {record.result.reason}</p>}
      <Terms plan={record.result} />
      <small>{record.method} · Receipt {record.snapshot_digest}</small>
      {!locked && record.status === "verified" &&
        <p>Locking ends training. Only this exact rule can open the final interval.</p>}
      <div className="row">
        <button className="link" disabled={!!busy} onClick={() => replay(record)}>Replay simulation</button>
        {!locked && record.status === "verified" && <button className="primary" disabled={!!busy}
          onClick={() => submit("/lock", { trial_id: record.study_id })}>Lock this rule</button>}
        {locked && !consumed ? <a href={link(locked.study_id)}>Open locked rule</a> :
          <button className="link" disabled={!!busy} onClick={() => {
            setDraft({ ...record.result.rule, version: String(record.result.rule.version + 1) });
            show(frozen);
          }}>{consumed ? "Explore already seen interval" : "Try another version"}</button>}
      </div>
    </section>}
    {!!events.length && <section className="answer" aria-label="Trial history">
      <div className="row"><h2>Trial history</h2><a href={route}>New experiment</a></div>
      <ol className={styles.history}>
        {events.slice().reverse().map(e => {
          const r = e.result;
          return <li key={e.study_id}>
            <div>
              <a href={link(e.study_id)} aria-current={current?.study_id === e.study_id ? "page" : undefined}>
                #{e.sequence} · {r.attempt ?? e.action} {r.interval && `· ${labels[r.interval]}`}
                {r.rule && ` · ${r.rule.name} v${r.rule.version}`}
                {r.dataset && ` · ${r.dataset.feed_id} · ${r.dataset.start} to ${r.dataset.end}`}
              </a>
              <small>{utc(e.created_at)} · {e.status}{r.reason && ` · ${r.reason}`}</small>
            </div>
            {e.parent_id && <a href={link(e.parent_id)}>Parent</a>}
          </li>;
        })}
      </ol>
    </section>}
  </div>;
}
