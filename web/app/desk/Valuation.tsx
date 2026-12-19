"use client";

import { useEffect, useRef, useState } from "react";
import { request } from "../research";
import styles from "./valuation.module.css";

const route = "/?tool=valuation";
const endpoint = "/api/desk/valuations";
const recordUrl = (id: string) => `${route}&record=${encodeURIComponent(id)}`;
const utc = (value: string) => value.replace("T", " ").replace(/Z$/, " UTC");
const focus = (node: HTMLElement | null) => node?.focus();

type Feed = { feed_id: string; symbols: string[]; label: string; first_session: string; last_session: string };
type Year = { fcff: string; sensitivity: string };
type Assumptions = {
  years: Year[]; discount_pct: string; growth_pct: string; net_debt: string; shares: string;
  pass_through_pct: string; rate_shock_pp: string; demand_pct: string;
};
type Inputs = {
  feed_id: string; symbol: string; session: string; decision_at: string; share_basis: "as_traded";
  assumptions: Assumptions; parent_id: string | null;
};
type Price = {
  feed_id: string; symbol: string; session: string; available_at: string; close: string;
  basis: string; currency: string; revision: number; open: string; high: string; low: string; volume: number;
};
type Evidence = { inputs: Inputs; price: Price; market_digest: string };
type Preview = Evidence & { preview_digest: string; submission_id?: string };
type Scenario = {
  discount_pct: string; years: { year: number; fcff: string; factor: string; pv: string }[];
  terminal_value: string; terminal_pv: string; enterprise: string; equity: string;
  value_per_share: string; gap_per_share: string;
};
type Study = {
  kind: string; study_id: string; parent_id: string | null; parent_digest: string | null;
  decision_at: string; snapshot_digest: string; status: string;
  result: Evidence & {
    status: string; method: string; provider: string; source_sha256: string; actions: object[];
    base: Scenario; downside: Scenario; sensitivity_per_pct: string;
    break_even_demand_pct: string | null; break_even_reason: string | null;
  };
};

const empty: Inputs = {
  feed_id: "", symbol: "", session: "", decision_at: "", share_basis: "as_traded", parent_id: null,
  assumptions: {
    years: [{ fcff: "", sensitivity: "" }], discount_pct: "", growth_pct: "", net_debt: "", shares: "",
    pass_through_pct: "", rate_shock_pp: "", demand_pct: "",
  },
};
const fictional: Inputs = {
  ...empty, feed_id: "example-eod", symbol: "EXAMPLE-02", session: "2025-05-02", decision_at: "2025-05-02T22:00:00Z",
  assumptions: {
    years: [{ fcff: "100", sensitivity: "1" }, { fcff: "100", sensitivity: "1" }],
    discount_pct: "10", growth_pct: "0", net_debt: "0", shares: "10",
    pass_through_pct: "50", rate_shock_pp: "2", demand_pct: "-10",
  },
};

class Mismatch extends Error {}

function checkEvidence({ inputs, price, market_digest }: Evidence, expected: Inputs) {
  const model = inputs.assumptions;
  const matches = (Object.keys(expected) as (keyof Inputs)[]).every(key =>
    key === "assumptions" || expected[key] === inputs[key]);
  if (!matches || !market_digest || price.symbol !== inputs.symbol || price.feed_id !== inputs.feed_id ||
      price.session !== inputs.session || price.basis !== "as_traded" || price.currency !== "USD" ||
      model.years.length !== expected.assumptions.years.length ||
      !model.years.every((year, i) => year.fcff === expected.assumptions.years[i].fcff &&
        year.sensitivity === expected.assumptions.years[i].sensitivity) ||
      !Object.keys(expected.assumptions).every(key => key === "years" ||
        model[key as keyof Assumptions] === expected.assumptions[key as keyof Assumptions])) throw new Mismatch();
}

function verify(study: Study, id?: string) {
  const { result } = study;
  if (study.kind !== "valuation" || !study.study_id || (id && study.study_id !== id) || !study.snapshot_digest ||
      study.status !== "verified" || result.status !== study.status || result.method !== "fcff-year-end-v1" ||
      study.decision_at !== result.inputs.decision_at || result.inputs.parent_id !== study.parent_id ||
      !!study.parent_id !== !!study.parent_digest ||
      result.base.years.length !== result.inputs.assumptions.years.length ||
      result.downside.years.length !== result.base.years.length) throw new Mismatch();
  checkEvidence(result, result.inputs);
  return study;
}

async function read(id: string, replay = false) {
  if (!/^[a-f0-9-]{36}$/.test(id)) throw new Mismatch();
  const url = `/api/desk/studies/${id}`;
  return verify(await request<Study>(replay ? `${url}/replay` : url, replay ? {} : undefined), id);
}

function Editor({ input, feeds, edit }: {
  input: Inputs; feeds: Feed[]; edit: (next: Inputs) => void;
}) {
  const [exampleLoaded, setExampleLoaded] = useState(false);
  const { assumptions: a, parent_id } = input;
  const feed = feeds.find(item => item.feed_id === input.feed_id);
  const update = (patch: Partial<Assumptions>) => edit({ ...input, assumptions: { ...a, ...patch } });
  const number = (label: string, value: string, onChange: (text: string) => void) => (
    <label>{label}
      <input type="text" required value={value} maxLength={26}
        pattern="-?(0|[1-9][0-9]{0,17})(\.[0-9]{1,6})?"
        title="Enter a decimal with up to six decimal places, without commas."
        onChange={event => onChange(event.target.value)} />
    </label>
  );
  const field = (label: string, key: Exclude<keyof Assumptions, "years">) =>
    number(label, a[key], value => update({ [key]: value }));
  function changeYear(index: number, patch: Partial<Year>) {
    update({ years: a.years.map((year, i) => i === index ? { ...year, ...patch } : year) });
  }

  return <>
    <div className="row">
      <h2>{parent_id ? "Change scenario" : "Value a company"}</h2>
      {exampleLoaded ? <a href={route}>Start a blank valuation</a> :
        !parent_id && feeds.some(item => item.feed_id === fictional.feed_id && item.symbols.includes(fictional.symbol)) &&
        <button type="button" className="link" onClick={() => {
          if (input !== empty && !window.confirm("Replace this draft with the fictional example?")) return;
          setExampleLoaded(true);
          edit(fictional);
        }}>Load fictional example</button>}
    </div>
    {parent_id
      ? <p>Change the rate shock or demand. The price and base assumptions stay fixed.{" "}
        <a href={recordUrl(parent_id)}>Open parent valuation</a></p>
      : <p>Compare discounted cash flows with the last published close. Use USD and diluted shares
        on the same as-traded basis as the price.</p>}
    {input.feed_id === fictional.feed_id && <p><strong>Fictional price feed.</strong> For practice only.</p>}
    <fieldset disabled={!!parent_id}>
      <legend>Reference price</legend>
      <div className={styles.pair}>
        <label>Price feed
          <select required disabled={exampleLoaded} value={input.feed_id}
            onChange={event => edit({ ...input, feed_id: event.target.value, symbol: "" })}>
            <option value="">Choose a reviewed feed</option>
            {!feed && input.feed_id && <option value={input.feed_id}>{input.feed_id}</option>}
            {feeds.map(item => <option key={item.feed_id} value={item.feed_id}>{item.label} · {item.feed_id}</option>)}
          </select>
        </label>
        <label>Symbol
          <select required value={input.symbol} disabled={!feed}
            onChange={event => edit({ ...input, symbol: event.target.value })}>
            <option value="">Choose a symbol</option>
            {!feed && input.symbol && <option>{input.symbol}</option>}
            {feed?.symbols.map(symbol => <option key={symbol}>{symbol}</option>)}
          </select>
        </label>
        <label>Price session
          <input type="date" required value={input.session}
            onChange={event => edit({ ...input, session: event.target.value })} />
        </label>
        <label>Decision time (UTC)
          <input type="datetime-local" step="1" required value={input.decision_at.replace(/Z$/, "")}
            onChange={event => {
              const time = event.target.value;
              edit({ ...input, decision_at: time ? `${time}${time.length === 16 ? ":00" : ""}Z` : "" });
            }} />
        </label>
      </div>
      {feed && <small>Coverage: {feed.first_session} to {feed.last_session}. Choose the latest completed session at decision time.</small>}
    </fieldset>
    <fieldset disabled={!!parent_id}>
      <legend>Annual free cash flow to the firm</legend>
      <small>Enter year-end cash flows in USD. Sensitivity is the USD change in that year’s flow for each 1% rise in demand.</small>
      {a.years.map((year, i) => <div key={i} className={styles.pair}>
        {number(`Year ${i + 1} cash flow`, year.fcff, fcff => changeYear(i, { fcff }))}
        {number(`Year ${i + 1} sensitivity`, year.sensitivity, sensitivity => changeYear(i, { sensitivity }))}
      </div>)}
      {!parent_id && <div className="row">
        <button type="button" className="link" disabled={a.years.length >= 30}
          onClick={() => update({ years: [...a.years, { fcff: "", sensitivity: "" }] })}>Add year</button>
        {a.years.length > 1 && <button type="button" className="link"
          onClick={() => update({ years: a.years.slice(0, -1) })}>Remove last year</button>}
      </div>}
    </fieldset>
    <fieldset disabled={!!parent_id}>
      <legend>Base assumptions</legend>
      <div className={styles.pair}>
        {field("Discount rate (%)", "discount_pct")}
        {field("Terminal growth (%)", "growth_pct")}
        {field("Net debt (USD)", "net_debt")}
        {field("Diluted shares (as traded)", "shares")}
      </div>
    </fieldset>
    <fieldset>
      <legend>Downside assumptions</legend>
      <small>A 2 percentage point shock at 50% pass-through raises the discount rate by 1 point.
        Enter a negative demand change for a decline.</small>
      <div className={styles.pair}>
        <fieldset disabled={!!parent_id}>{field("Rate pass-through (%)", "pass_through_pct")}</fieldset>
        {field("Rate shock (percentage points)", "rate_shock_pp")}
        {field("Demand change (%)", "demand_pct")}
      </div>
    </fieldset>
  </>;
}

function Reference({ evidence }: { evidence: Evidence }) {
  const { inputs, price } = evidence;
  return <>
    <p><strong>{inputs.symbol}</strong> · {inputs.session} · Reference price: <strong>{price.close} USD</strong> per share</p>
    <p className="as-of">{inputs.feed_id === fictional.feed_id ? "Fictional · " : ""}{inputs.feed_id} · As traded ·
      Decision time: {utc(inputs.decision_at)} · Available: {utc(price.available_at)}</p>
    {inputs.parent_id && <a href={recordUrl(inputs.parent_id)}>Open parent valuation</a>}
  </>;
}

function Parameters({ model }: { model: Assumptions }) {
  return <>
    <p>Discount rate {model.discount_pct}% · Terminal growth {model.growth_pct}% · Net debt {model.net_debt} USD ·
      Diluted shares {model.shares}</p>
    <p>Rate shock {model.rate_shock_pp} percentage points · Pass-through {model.pass_through_pct}% ·
      Demand change {model.demand_pct}%</p>
    <table>
      <caption>Annual assumptions in USD</caption>
      <thead><tr><th scope="col">Year</th><th scope="col">Cash flow</th><th scope="col">Change per 1% demand</th></tr></thead>
      <tbody>{model.years.map((year, i) => <tr key={i}>
        <th scope="row">{i + 1}</th><td>{year.fcff}</td><td>{year.sensitivity}</td>
      </tr>)}</tbody>
    </table>
  </>;
}

function Statement({ result }: { result: Study["result"] }) {
  const { base, downside, break_even_demand_pct, break_even_reason } = result;
  const row = (label: string, left: string, right: string) => (
    <tr><th scope="row">{label}</th><td>{left}</td><td>{right}</td></tr>
  );
  return <>
    <div className={styles.values}>
      <div><small>Base · USD/share</small><strong>{base.value_per_share}</strong></div>
      <div><small>Downside · USD/share</small><strong>{downside.value_per_share}</strong></div>
    </div>
    <p>These are modeled values, not promised returns. The downside case reflects your shocks,
      which can also raise the valuation.</p>
    <p><strong>Break-even demand change: </strong>{break_even_demand_pct !== null ? `${break_even_demand_pct}%`
      : break_even_reason === "all_demand_levels" ? "Every level matches the price." : "No level matches the price."}</p>
    <p>At the stressed rate of {downside.discount_pct}%, each additional 1% of demand changes value by
      {" "}{result.sensitivity_per_pct} USD per share. Break-even holds that rate fixed and solves for the
      total demand change from base. This linear estimate can fall outside realistic demand levels.</p>
    <table>
      <caption>Discounted cash flows in USD</caption>
      <thead><tr><th scope="col">Calculation</th><th scope="col">Base</th><th scope="col">Downside</th></tr></thead>
      <tbody>{row("Discount rate", `${base.discount_pct}%`, `${downside.discount_pct}%`)}</tbody>
      {base.years.map((year, i) => {
        const stressed = downside.years[i];
        return <tbody key={year.year}>
          {row(`Year ${year.year} cash flow`, year.fcff, stressed.fcff)}
          {row("Discount factor", year.factor, stressed.factor)}
          {row("Present value", year.pv, stressed.pv)}
        </tbody>;
      })}
      <tbody>
        {row("Terminal value", base.terminal_value, downside.terminal_value)}
        {row("Terminal present value", base.terminal_pv, downside.terminal_pv)}
        {row("Enterprise value", base.enterprise, downside.enterprise)}
        {row("Equity value", base.equity, downside.equity)}
        {row("Value per share", base.value_per_share, downside.value_per_share)}
        {row("Value less price per share", base.gap_per_share, downside.gap_per_share)}
      </tbody>
    </table>
    <small>Year-end flows and terminal value are discounted to the decision time. Totals use unrounded values.</small>
    <details>
      <summary>Assumptions and method</summary>
      <Parameters model={result.inputs.assumptions} />
      <p>Multiply the rate shock by pass-through to get the change in discount rate. Add demand change
        times annual sensitivity to each cash flow. Divide year n by (1 + rate)ⁿ.</p>
      <p>Terminal value equals final cash flow × (1 + growth) ÷ (rate − growth). Add its present value
        to the discounted flows, subtract net debt and divide by diluted shares.</p>
    </details>
  </>;
}

function EvidenceDetails({ study }: { study: Study }) {
  const { result } = study;
  const { price } = result;
  return <details>
    <summary>Price evidence</summary>
    <div className="proof">
      <p>{result.provider} · {price.feed_id} · Revision {price.revision}</p>
      <p>{price.session} · Open {price.open} · High {price.high} · Low {price.low} · Close {price.close} USD ·
        Volume {price.volume} shares</p>
      <small>Corporate actions in snapshot: {result.actions.length ? JSON.stringify(result.actions) : "None"}</small>
      <small>Source SHA-256: {result.source_sha256}</small>
      <small>Market snapshot: {result.market_digest}</small>
      <small>Method: {result.method}</small>
      <small>Study: {study.study_id}</small>
      <small>Receipt: {study.snapshot_digest}</small>
      {study.parent_digest && <small>Parent receipt: {study.parent_digest}</small>}
    </div>
  </details>;
}

type Action = "open" | "review" | "confirm" | "replay";

export function Valuation() {
  const [feeds, setFeeds] = useState<Feed[]>([]);
  const [input, setInput] = useState(empty);
  const [preview, setPreview] = useState<Preview>();
  const [study, setStudy] = useState<Study>();
  const [pending, setPending] = useState<Action | undefined>("open");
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
      else setError("Saved valuation could not be verified. Check the link and the local archive.");
      setPending(undefined);
    });
    return () => { cancelled = true; active.current = false; };
  }, []);

  function edit(next: Inputs) {
    if (new URLSearchParams(location.search).has("record")) history.replaceState(null, "", route);
    setStudy(undefined);
    setPreview(undefined);
    setMatched(false);
    setError("");
    setInput(next);
  }

  async function perform(action: Exclude<Action, "open">) {
    if (pending) return;
    setPending(action);
    setError("");
    setMatched(false);
    try {
      if (action === "review" && !preview) {
        const next = await request<Preview>(`${endpoint}/preview`, input);
        if (!active.current) return;
        checkEvidence(next, input);
        if (!next.preview_digest) throw new Mismatch();
        setPreview({ ...next, submission_id: undefined });
      } else if (action === "confirm" && preview) {
        const submission_id = preview.submission_id ?? crypto.randomUUID();
        setPreview({ ...preview, submission_id });
        const saved = verify(await request<Study>(endpoint, {
          ...input, preview_digest: preview.preview_digest, submission_id,
        }));
        if (!active.current) return;
        checkEvidence(saved.result, input);
        if (saved.result.market_digest !== preview.market_digest || saved.result.price.close !== preview.price.close)
          throw new Mismatch();
        history.replaceState(null, "", recordUrl(saved.study_id));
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
          setInput(empty);
          setError("Replay could not be verified. Check the local archive and reload the saved link.");
        } else if (failure instanceof Response && failure.status === 422) {
          setError("Check the annual inputs and positive shares. Terminal growth must exceed −100% and be below both discount rates.");
        } else {
          setError("Check the feed, latest price session and UTC cutoff. For a linked scenario, change the rate shock or demand. Review again.");
        }
      }
    } finally {
      if (active.current) setPending(undefined);
    }
  }

  if (pending === "open") return <p role="status">Opening valuation…</p>;
  const ready = !!feeds.length || !!input.parent_id;
  return <div className={styles.desk} aria-busy={!!pending}>
    {!study && <form className="composer" aria-label="Cash flow valuation" onSubmit={event => {
      event.preventDefault();
      if (ready && !preview) void perform("review");
    }}>
      {!ready && <p role="status">No reviewed prices available. Check the local market import and reload.</p>}
      <fieldset disabled={!!pending || !ready}>
        <Editor input={input} feeds={feeds} edit={edit} />
        {!preview && <div className={styles.actions}>
          <button className="primary" type="submit">{pending === "review" ? "Preparing preview…" : "Review valuation"}</button>
        </div>}
      </fieldset>
    </form>}
    {error && <p role="alert" tabIndex={-1} ref={focus}>{error}</p>}
    {preview && <section className="answer" aria-label="Valuation preview">
      <h2 tabIndex={-1} ref={focus}>Review valuation</h2>
      <Reference evidence={preview} />
      <Parameters model={preview.inputs.assumptions} />
      <p>Confirm to save the price evidence and assumptions in a new local research run.</p>
      <div className={styles.actions}>
        <button className="primary" disabled={!!pending} onClick={() => perform("confirm")}>
          {pending === "confirm" ? "Saving…" : preview.submission_id ? "Retry valuation" : "Confirm valuation"}
        </button>
      </div>
    </section>}
    {study && <section className="answer" aria-label="Valuation results" tabIndex={-1} ref={focus}>
      <div className="row">
        <h2>Value per share</h2>
        <span className="verdict verified">Calculation verified</span>
      </div>
      <Reference evidence={study.result} />
      <Statement result={study.result} />
      <EvidenceDetails study={study} />
      <div className={styles.actions}>
        <a href={route}>New valuation</a>
        <button className="link" disabled={!!pending} onClick={() => perform("replay")}>
          {pending === "replay" ? "Checking…" : "Replay valuation"}
        </button>
        <button className="primary" disabled={!!pending}
          onClick={() => edit({ ...study.result.inputs, parent_id: study.study_id })}>Change scenario</button>
      </div>
      {matched && <p role="status">Valuation replay matched.</p>}
    </section>}
  </div>;
}
