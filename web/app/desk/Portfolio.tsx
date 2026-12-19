"use client";

import { useEffect, useRef, useState } from "react";
import { request } from "../research";
import { useMarketCatalog, type Feed } from "./MarketCatalog";
import { Metric } from "./Metric";
import styles from "./portfolio.module.css";

const route = "/?tool=portfolio";
const endpoint = "/api/desk/portfolios";
const recordUrl = (id: string) => `${route}&record=${encodeURIComponent(id)}`;
const utc = (time: string) => time.replace("T", " ").replace(/Z$/, " UTC");
const focus = (node: HTMLElement | null) => node?.focus();
type Weight = { issuer: string; pct: string };
type Fund = { kind: "fund"; weights_session: string; weights_available_at: string; weights: Weight[] };
type Instrument = { kind: "direct" } | Fund;
type Holding = { symbol: string; amount: string; unit: string } & Instrument;
type Purchase = {
  name: string; symbol: string; funding: string | null; amount: string; cost: string; score: string;
};
type Alternative = Purchase & (Instrument | { kind?: undefined });
type Policy = {
  name: string; version: string; objective: string; horizon: string; benchmark: string; cap_pct: string;
  cash_floor: string; loss_limit_pct: string; comparison: string; ranking: string; tie: string;
  missing: string; exit: string; max_weight_age_days: string; confirmed: boolean;
};
type Inputs = {
  parent_id: string | null; workspace: "personal" | "fictional"; name: string; decision_at: string;
  session: string; holdings_session: string; available_at: string; feed_id: string; cash: string;
  holdings: Holding[]; policy: Policy; downside: { issuer: string; loss_pct: string; other_loss_pct: string };
  no_change_score: string; alternatives: Alternative[];
};
type Evidence = {
  inputs: Inputs; market_digest: string; policy_digest: string; provider: string; source_sha256: string;
  prices: Record<string, { symbol: string; session: string; close: string; available_at: string;
    revision: number; currency: string; basis: string; feed_id: string }>;
};
type Preview = Evidence & { preview_digest: string; submission_id: string };
type Row = {
  name: string; rank: number | null; score: string; vetoes: string[];
  cash: string | null; total: string | null; loss: string | null; loss_pct: string | null;
  concentration_pct: string | null;
  exposures: Record<string, { direct: string; indirect: string; pct: string }> | null;
};
type Study = {
  study_id: string; kind: string; parent_id: string | null; parent_digest: string | null;
  snapshot_digest: string; decision_at: string; status: string;
  result: Evidence & { method: string; status: string; alternatives: Row[] };
};

const blankChange: Alternative = { name: "", symbol: "", funding: null, amount: "", cost: "", score: "" };
const blank: Inputs = {
  parent_id: null, workspace: "personal", name: "", decision_at: "", session: "", holdings_session: "",
  available_at: "", feed_id: "", cash: "", holdings: [], no_change_score: "", alternatives: [blankChange],
  downside: { issuer: "", loss_pct: "", other_loss_pct: "" },
  policy: { name: "", version: "", objective: "", horizon: "", benchmark: "", cap_pct: "", cash_floor: "",
    loss_limit_pct: "", comparison: "", ranking: "", tie: "", missing: "", exit: "",
    max_weight_age_days: "", confirmed: false },
};
const session = "2025-05-02";
const instant = `${session}T22:00:00Z`;
const example: Inputs = {
  parent_id: null, workspace: "fictional", name: "Practice portfolio", decision_at: instant,
  session, holdings_session: session, available_at: instant, feed_id: "example-eod", cash: "8200",
  holdings: [
    { symbol: "EXAMPLE-02", kind: "direct", unit: "shares", amount: "8" },
    { symbol: "EXAMPLE-INDEX", kind: "fund", unit: "usd", amount: "1000",
      weights_session: session, weights_available_at: instant,
      weights: [{ issuer: "EXAMPLE-02", pct: "40" }, { issuer: "EXAMPLE-03", pct: "60" }] },
  ],
  policy: { name: "Practice limits", version: "1", objective: "Limit drawdown", horizon: "One year",
    benchmark: "Example index", cap_pct: "15", cash_floor: "100", loss_limit_pct: "10",
    comparison: "inclusive", ranking: "highest_score", tie: "share", missing: "block",
    exit: "manual", max_weight_age_days: "0", confirmed: true },
  downside: { issuer: "EXAMPLE-02", loss_pct: "50", other_loss_pct: "10" },
  no_change_score: "1",
  alternatives: [{ name: "Add A", symbol: "EXAMPLE-02", funding: null, amount: "500", cost: "0", score: "9" }],
};

function field(label: string, value: string, change: (s: string) => void,
               kind: "text" | "decimal" | "date" | "datetime-local" | "days" | "symbol" = "text") {
  const time = kind === "datetime-local";
  const numeric = kind === "decimal" || kind === "days";
  return <label>{label}
    <input required type={time || kind === "date" ? kind : "text"} step={time ? 1 : undefined}
      inputMode={numeric ? "decimal" : undefined}
      maxLength={kind === "symbol" ? 64 : 100}
      pattern={kind === "decimal" ? String.raw`(0|[1-9][0-9]{0,17})(\.[0-9]{1,6})?`
        : kind === "days" ? "(0|[1-9][0-9]{0,2})" : undefined}
      title={numeric ? "Use nonnegative values without commas. Amounts allow up to six decimal places." : undefined}
      value={time ? value.replace(/Z$/, "") : value}
      onChange={e => {
        const v = e.target.value;
        change(time && v ? `${v}${v.length === 16 ? ":00" : ""}Z` : kind === "symbol" ? v.toUpperCase() : v);
      }} />
  </label>;
}

function select(label: string, value: string, options: string[][], change: (s: string) => void, disabled = false) {
  return <label>{label}
    <select required disabled={disabled} value={value} onChange={e => change(e.target.value)}>
      <option value="">Choose</option>
      {options.map(([id, name], i) => <option key={i} value={id}>{name}</option>)}
    </select>
  </label>;
}

function replace<T>(items: T[], index: number, next: T) {
  return items.map((item, i) => index === i ? next : item);
}

const instrumentTypes = [["direct", "Direct issuer"], ["fund", "Fund"]];
const emptyFund = (): Fund => ({
  kind: "fund", weights_session: "", weights_available_at: "", weights: [{ issuer: "", pct: "" }],
});

function purchaseOnly({ name, symbol, funding, amount, cost, score }: Alternative): Purchase {
  return { name, symbol, funding, amount, cost, score };
}

function HoldingFields({ holding: h, n, update }: { holding: Holding; n: number; update: (h: Holding) => void }) {
  const title = `Holding ${n}`;
  return <>
    <div className={styles.fields}>
      {field(`${title} symbol`, h.symbol, symbol => update({ ...h, symbol }), "symbol")}
      {select(`${title} type`, h.kind, instrumentTypes, kind => {
        const { symbol, amount, unit } = h;
        update(kind === "direct" ? { symbol, amount, unit, kind } :
          { symbol, amount, unit, ...emptyFund() });
      })}
      {select(`${title} unit`, h.unit, [["shares", "Shares"], ["usd", "Market value (USD)"]],
        unit => update({ ...h, unit }))}
      {field(`${title} amount`, h.amount, amount => update({ ...h, amount }), "decimal")}
    </div>
    {h.kind === "fund" && <FundFields title={`Fund ${n}`} fund={h} update={fund => update({ ...h, ...fund })} />}
  </>;
}

function FundFields({ title, fund: h, update }: { title: string; fund: Fund; update: (fund: Fund) => void }) {
  return <div role="group" aria-label={`${title} constituents`}>
      <div className={styles.fields}>
        {field(`${title} weights session`, h.weights_session, weights_session => update({ ...h, weights_session }), "date")}
        {field(`${title} available (UTC)`, h.weights_available_at,
          weights_available_at => update({ ...h, weights_available_at }), "datetime-local")}
      </div>
      <p>List each underlying issuer once. Use positive weights totaling 100%. Nested funds aren’t supported.</p>
      {h.weights.map((weight, i) => {
        const set = (w: Weight) => update({ ...h, weights: replace(h.weights, i, w) });
        return <div className={styles.fields} key={i}>
          {field(`${title} issuer ${i + 1}`, weight.issuer, issuer => set({ ...weight, issuer }), "symbol")}
          {field(`${title} weight ${i + 1} (%)`, weight.pct, pct => set({ ...weight, pct }), "decimal")}
        </div>;
      })}
      <div className="row">
        <button type="button" className="link" disabled={h.weights.length >= 500}
          onClick={() => update({ ...h, weights: [...h.weights, { issuer: "", pct: "" }] })}>Add issuer</button>
        {h.weights.length > 1 && <button type="button" className="link"
          onClick={() => update({ ...h, weights: h.weights.slice(0, -1) })}>Remove last issuer</button>}
      </div>
  </div>;
}

function importPortfolio(text: string, draft: Inputs): Inputs {
  const data = JSON.parse(text);
  function strings(obj: Record<string, unknown>, keys: string[]) {
    if (!obj || !keys.every(k => typeof obj[k] === "string" && (obj[k] as string).length <= 100))
      throw new Error();
  }
  strings(data, ["name", "cash", "holdings_session", "available_at"]);
  if (!Array.isArray(data.holdings) || data.holdings.length > 50) throw new Error();
  const holdings: Holding[] = data.holdings.map((h: Holding) => {
    strings(h, ["kind", "symbol", "unit", "amount"]);
    const { symbol, unit, amount } = h;
    if (!["shares", "usd"].includes(unit)) throw new Error();
    if (h.kind === "direct") {
      if ("weights" in h || "weights_session" in h || "weights_available_at" in h) throw new Error();
      return { kind: h.kind, symbol, unit, amount };
    }
    if (h.kind !== "fund" || !Array.isArray(h.weights) || !h.weights.length || h.weights.length > 500)
      throw new Error();
    strings(h, ["weights_session", "weights_available_at"]);
    const weights = h.weights.map(w => {
      strings(w, ["issuer", "pct"]);
      return { issuer: w.issuer, pct: w.pct };
    });
    return { kind: h.kind, symbol, unit, amount, weights,
      weights_session: h.weights_session, weights_available_at: h.weights_available_at };
  });
  const policy = { ...draft.policy, confirmed: false };
  if (data.policy !== undefined) {
    if (!data.policy || typeof data.policy !== "object" || Array.isArray(data.policy)) throw new Error();
    for (const key of Object.keys(policy) as (keyof Policy)[]) {
      if (key === "confirmed") continue;
      policy[key] = data.policy[key] ?? "";
      strings(policy, [key]);
    }
  }
  return { ...draft, name: data.name, cash: data.cash, holdings_session: data.holdings_session,
    available_at: data.available_at, holdings, policy };
}

function Editor({ input, feeds, edit, swap, load }: {
  input: Inputs; feeds: Feed[] | undefined; edit: (input: Inputs) => void; swap: () => void; load: (file: File) => void;
}) {
  const { policy: p, downside: d, holdings, alternatives } = input;
  const practice = input.workspace === "fictional";
  const feed = feeds?.find(f => f.feed_id === input.feed_id);
  const symbols = feed?.symbols.map(s => [s, s]) ?? [];
  const update = (patch: Partial<Inputs>) => edit({ ...input, ...patch, policy: {
    ...(patch.policy ?? p), confirmed: practice,
  } });
  const rule = (patch: Partial<Policy>) => update({ policy: { ...p, ...patch } });
  return <>
    <div className="row">
      <h2>{practice ? "Fictional workspace" : "Check portfolio fit"}</h2>
      <button type="button" className="link" onClick={swap}>
        {practice ? "Return to my draft" : "Load fictional example"}
      </button>
    </div>
    <p>{practice ? "Practice only. These holdings, limits and scores are fictional." :
      "Compare purchases with keeping your holdings and cash. Use a nickname, never an account number."}</p>
    {input.parent_id && <a href={recordUrl(input.parent_id)}>Open parent portfolio</a>}
    {!practice && <details open>
      <summary>Load local holdings and optional policy</summary>
      <label>Load portfolio JSON
        <input type="file" accept=".json,application/json" onChange={e => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (file) load(file);
        }} />
      </label>
      <small>Replaces holdings and cash. Review the dated inputs before saving. The file stays on this device.</small>
    </details>}
    <fieldset>
      <legend>Portfolio at the close</legend>
      <div className={styles.fields}>
        {field("Portfolio name", input.name, name => update({ name }))}
        {field("Decision time (UTC)", input.decision_at, decision_at => update({ decision_at }), "datetime-local")}
        {select("Price feed", input.feed_id, feeds?.map(f => [f.feed_id, `${f.label} · ${f.feed_id}`]) ?? [],
          feed_id => update({ feed_id }), !feeds?.length)}
        {field("Price session", input.session, session => update({ session }), "date")}
        {field("Holdings session", input.holdings_session, holdings_session => update({ holdings_session }), "date")}
        {field("Holdings available (UTC)", input.available_at, available_at => update({ available_at }), "datetime-local")}
        {field("Cash (USD)", input.cash, cash => update({ cash }), "decimal")}
        {field("No change score", input.no_change_score, no_change_score => update({ no_change_score }), "decimal")}
      </div>
      {feeds?.length === 0 && <p role="status">Import a reviewed {practice ? "fictional" : "personal"} price feed locally and reload.</p>}
      {feed && <small>{feed.first_session} to {feed.last_session}. Use the last completed session for both dates.</small>}
      <p>Enter each symbol once. Use as-traded shares or the market value at that close.
        For cash only, leave the holdings list empty.</p>
      {holdings.map((h, i) => <div key={i} className={styles.entry}>
        <HoldingFields holding={h} n={i + 1} update={next => update({ holdings: replace(holdings, i, next) })} />
        <button type="button" className="link" onClick={() => update({ holdings: holdings.filter((_, j) => i !== j) })}>
          Remove holding {i + 1}
        </button>
      </div>)}
      <button type="button" className="link" disabled={holdings.length >= 50}
        onClick={() => update({ holdings: [...holdings, { kind: "direct", amount: "", symbol: "", unit: "shares" }] })}>
        Add holding
      </button>
    </fieldset>
    <fieldset>
      <legend>Funded alternatives</legend>
      <p>Each purchase starts from the same portfolio. The selected source covers the purchase and its cost.
        Enter your own scores on one scale, including no change.</p>
      <p>Held symbols use their existing type and fund weights. For a new symbol, choose its type.
        Use the same type and dated weights each time you buy it.</p>
      {alternatives.map((a, i) => {
        const set = (next: Alternative) => update({ alternatives: replace(alternatives, i, next) });
        const change = (patch: Partial<Purchase>) => set({ ...a, ...patch });
        const held = holdings.find(h => h.symbol && h.symbol === a.symbol);
        const n = i + 1;
        return <div key={i} className={styles.entry}>
          <div className={`${styles.fields} ${styles.purchase}`}>
            {field(`Alternative ${n} name`, a.name, name => change({ name }))}
            {select(`Purchase ${n} symbol`, a.symbol, symbols, symbol => set({ ...purchaseOnly(a), symbol }))}
            {select(`Purchase ${n} type`, held?.kind ?? a.kind ?? "", instrumentTypes, kind => {
              const base = purchaseOnly(a);
              if (kind === "fund") set({ ...base, ...emptyFund() });
              else set(kind === "direct" ? { ...base, kind } : base);
            }, !!held || !a.symbol)}
            {field(`Purchase ${n} (USD)`, a.amount, amount => change({ amount }), "decimal")}
            {select(`Funding ${n}`, a.funding ?? "_cash",
              [["_cash", "Cash"], ...holdings.filter(h => h.symbol).map(h => [h.symbol, `Sell ${h.symbol}`])],
              funding => change({ funding: funding === "_cash" ? null : funding }))}
            {field(`Cost ${n} (USD)`, a.cost, cost => change({ cost }), "decimal")}
            {field(`Score ${n}`, a.score, score => change({ score }), "decimal")}
          </div>
          {a.kind === "fund" && <FundFields title={`Purchase ${n}`} fund={a} update={fund => set({ ...a, ...fund })} />}
          {alternatives.length > 1 && <button type="button" className="link"
            onClick={() => update({ alternatives: alternatives.filter((_, j) => i !== j) })}>Remove alternative {n}</button>}
        </div>;
      })}
      <button type="button" className="link" disabled={alternatives.length >= 12}
        onClick={() => update({ alternatives: [...alternatives, blankChange] })}>Add alternative</button>
    </fieldset>
    <fieldset>
      <legend>Shared downside scenario</legend>
      <p>Stress an issuer, not a fund. Enter losses as positive percentages. Cash is unchanged.</p>
      <div className={styles.fields}>
        {field("Stressed issuer", d.issuer, issuer => update({ downside: { ...d, issuer } }), "symbol")}
        {field("Issuer loss (%)", d.loss_pct, loss_pct => update({ downside: { ...d, loss_pct } }), "decimal")}
        {field("Other issuers’ loss (%)", d.other_loss_pct,
          other_loss_pct => update({ downside: { ...d, other_loss_pct } }), "decimal")}
      </div>
    </fieldset>
    <fieldset>
      <legend>Investment policy</legend>
      <div className={styles.fields}>
        {field("Policy name", p.name, name => rule({ name }))}
        {field("Policy version", p.version, version => rule({ version }))}
        {field("Objective", p.objective, objective => rule({ objective }))}
        {field("Horizon", p.horizon, horizon => rule({ horizon }))}
        {field("Benchmark", p.benchmark, benchmark => rule({ benchmark }))}
        {field("Maximum fund weight age (days)", p.max_weight_age_days,
          max_weight_age_days => rule({ max_weight_age_days }), "days")}
        {field("Issuer cap (%)", p.cap_pct, cap_pct => rule({ cap_pct }), "decimal")}
        {field("Cash floor (USD)", p.cash_floor, cash_floor => rule({ cash_floor }), "decimal")}
        {field("Downside loss limit (%)", p.loss_limit_pct, loss_limit_pct => rule({ loss_limit_pct }), "decimal")}
        {select("Limit comparison", p.comparison, [["inclusive", "Allow equality"], ["strict", "Exclude equality"]],
          comparison => rule({ comparison }))}
        {select("Rank eligible alternatives", p.ranking,
          [["highest_score", "Highest score"], ["lowest_loss", "Lowest downside loss %"]], ranking => rule({ ranking }))}
        {select("Ties", p.tie, [["share", "Share rank"], ["prefer_no_change", "Prefer no change"]],
          tie => rule({ tie }))}
        {select("Missing evidence", p.missing, [["block", "Block comparison"]], missing => rule({ missing }))}
        {select("Exit policy", p.exit, [["manual", "Manual review only"]], exit => rule({ exit }))}
      </div>
      {!practice && <label className={styles.confirm}>
        <input type="checkbox" required checked={p.confirmed}
          onChange={e => edit({ ...input, policy: { ...p, confirmed: e.target.checked } })} />
        I confirm this policy, each limit and the ranking rules for this comparison.
      </label>}
    </fieldset>
  </>;
}

function instrumentSummary(instrument: Instrument) {
  if (instrument.kind === "direct") return "Direct issuer";
  return `Fund weights on ${instrument.weights_session}, available ${utc(instrument.weights_available_at)}: ` +
    instrument.weights.map(w => `${w.issuer} ${w.pct}%`).join(", ");
}

function Review({ evidence }: { evidence: Evidence }) {
  const { inputs: i, prices } = evidence;
  const { policy: p, downside: d } = i;
  return <>
    <p><strong>{i.name}</strong> · {i.workspace === "fictional" ? "Fictional workspace" : "Personal workspace"} ·
      Decision time: {utc(i.decision_at)}</p>
    <p>Holdings on {i.holdings_session}, available {utc(i.available_at)}. Cash: {i.cash} USD.
      No change score: {i.no_change_score}.</p>
    {i.holdings.map(h => <p key={h.symbol}>
      <strong>{h.symbol}</strong> · {h.amount} {h.unit === "shares" ? "shares" : "USD"}
      {" · "}{instrumentSummary(h)}
    </p>)}
    <h3>As-traded closes · {i.session} · {evidence.provider} · {i.feed_id}</h3>
    {Object.values(prices).map(q => <p key={q.symbol}>{q.symbol}: {q.close} USD · Revision {q.revision} ·
      Available {utc(q.available_at)}</p>)}
    <h3>Purchases and funding</h3>
    {i.alternatives.map(a => <p key={a.name}><strong>{a.name}</strong> · {a.amount} USD of {a.symbol} plus
      {" "}{a.cost} USD cost from {a.funding ? `selling ${a.funding}` : "cash"} · Score {a.score}
      {" · "}{a.kind ? instrumentSummary(a) : "Uses existing holding"}</p>)}
    <h3>{p.name} · Version {p.version}</h3>
    <p>{p.objective} · Horizon: {p.horizon} · Benchmark: {p.benchmark}</p>
    <p>Issuer cap {p.cap_pct}%, cash floor {p.cash_floor} USD, loss limit {p.loss_limit_pct}%.
      Equality {p.comparison === "inclusive" ? "allowed" : "excluded"}. Fund weights up to {p.max_weight_age_days} days old.</p>
    <p>Rank by {p.ranking === "highest_score" ? "highest score" : "lowest downside loss percentage"}.
      {" "}{p.tie === "share" ? "Share tied ranks." : "Prefer no change on ties."} Missing evidence blocks comparison.
      Manual exit review only.</p>
    <p>Scenario: {d.issuer} loses {d.loss_pct}%, other issuers lose {d.other_loss_pct}%. Cash is unchanged.</p>
    <small>Policy fingerprint: {evidence.policy_digest}</small>
    <small>Source SHA-256: {evidence.source_sha256}</small>
    <small>Market snapshot: {evidence.market_digest}</small>
  </>;
}

function Statement({ study }: { study: Study }) {
  const { inputs: i, alternatives: rows } = study.result;
  const leaders = rows.filter(r => r.rank === 1);
  return <>
    <h2>{i.name} · {i.workspace === "fictional" ? "Fictional comparison" : "Portfolio fit"}</h2>
    <p>{i.policy.name} · Version {i.policy.version} · {utc(study.decision_at)}</p>
    <p><strong>{leaders.length ? `First under this policy: ${leaders.map(r => r.name).join(", ")}`
      : "No alternative meets all limits."}</strong> Ranked by {i.policy.ranking === "highest_score"
        ? "highest score" : "lowest downside loss percentage"} after applying limits.</p>
    <div className={styles.scroll} tabIndex={0} role="region" aria-label="Scrollable risk table">
      <table>
        <caption>Before and after · USD</caption>
        <thead><tr><th scope="col">Alternative</th><th scope="col">Score</th><th scope="col">Rank</th>
          <th scope="col">Largest issuer</th><th scope="col">Cash</th><th scope="col">Total</th>
          <th scope="col">Downside loss</th></tr></thead>
        <tbody>{rows.map(r => <tr key={r.name}>
          <th scope="row">{r.name}</th>
          <Metric label="Score">{r.score}</Metric>
          <Metric label="Rank">{r.rank ?? "Veto"}</Metric>
          <Metric label="Largest issuer">{r.concentration_pct === null ? "—" : `${r.concentration_pct}%`}</Metric>
          <Metric label="Cash">{r.cash ?? "—"}</Metric>
          <Metric label="Total">{r.total ?? "—"}</Metric>
          <Metric label="Downside loss">{r.loss === null ? "—" : `${r.loss} (${r.loss_pct}%)`}</Metric>
        </tr>)}</tbody>
      </table>
    </div>
    <small>Scenario: {i.downside.issuer} loses {i.downside.loss_pct}%, all other issuers lose {i.downside.other_loss_pct}%.
      Unfunded purchases have no after values. Ranks and limits use unrounded figures.</small>
    {rows.map((r, index) => <div key={r.name} className={styles.breakdown}>
      <h3>{r.name} · {r.rank === null ? "Excluded" : `Rank ${r.rank}`}</h3>
      {index > 0 && <p>{i.alternatives[index - 1].amount} USD of {i.alternatives[index - 1].symbol} plus
        {" "}{i.alternatives[index - 1].cost} USD cost from {i.alternatives[index - 1].funding ?? "cash"}.</p>}
      {r.vetoes.map(reason => <p key={reason}><strong>{reason}</strong></p>)}
      {r.exposures && <div className={styles.scroll} tabIndex={0} role="region" aria-label={`${r.name} exposures`}>
        <table>
          <caption>Issuer exposure · USD and % of total</caption>
          <thead><tr><th scope="col">Issuer</th><th scope="col">Direct</th><th scope="col">Via funds</th>
            <th scope="col">Weight</th></tr></thead>
          <tbody>{Object.entries(r.exposures).map(([issuer, e]) => <tr key={issuer}>
            <th scope="row">{issuer}</th>
            <Metric label="Direct">{e.direct}</Metric>
            <Metric label="Via funds">{e.indirect}</Metric>
            <Metric label="Weight">{e.pct}%</Metric>
          </tr>)}</tbody>
        </table>
      </div>}
    </div>)}
    <p>Hypothetical purchases at the selected close. Holdings, weights and losses are supplied assumptions.
      No orders or forecasts.</p>
    <details>
      <summary>Policy, holdings and price evidence</summary>
      <Review evidence={study.result} />
      <small>Method: {study.result.method} · Study: {study.study_id}</small>
      <small>Receipt: {study.snapshot_digest}</small>
      {study.parent_digest && <small>Parent receipt: {study.parent_digest}</small>}
    </details>
  </>;
}

class Mismatch extends Error {}

function same(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) !== Array.isArray(b))
    return false;
  return Object.keys(a).length === Object.keys(b).length &&
    Object.entries(a).every(([k, v]) => Object.hasOwn(b, k) && same(v, (b as Record<string, unknown>)[k]));
}

function checkEvidence(e: Evidence, inputs: Inputs) {
  const symbols = new Set([...inputs.holdings, ...inputs.alternatives].map(h => h.symbol));
  if (!same(inputs, e.inputs) || !e.market_digest || Object.keys(e.prices).length !== symbols.size)
    throw new Mismatch();
  for (const s of symbols) {
    const price = e.prices[s];
    if (!price || price.symbol !== s || price.session !== inputs.session || price.feed_id !== inputs.feed_id ||
        price.currency !== "USD" || price.basis !== "as_traded") throw new Mismatch();
  }
}

function verify(study: Study, id?: string) {
  const r = study.result;
  if (study.kind !== "portfolio" || !study.study_id || (id && id !== study.study_id) || !study.snapshot_digest ||
      study.status !== "verified" || r.status !== study.status || r.method !== "portfolio-fit-v1" ||
      study.decision_at !== r.inputs.decision_at || study.parent_id !== r.inputs.parent_id ||
      !!study.parent_id !== !!study.parent_digest || r.alternatives.length !== r.inputs.alternatives.length + 1 ||
      r.alternatives[0].name !== "No change" ||
      r.inputs.alternatives.some((a, index) => a.name !== r.alternatives[index + 1].name)) throw new Mismatch();
  checkEvidence(r, r.inputs);
  return study;
}

async function read(id: string, replay = false) {
  if (!/^[a-f0-9-]{36}$/.test(id)) throw new Mismatch();
  const url = `/api/desk/studies/${id}`;
  return verify(await request<Study>(replay ? `${url}/replay` : url, replay ? {} : undefined), id);
}

type Action = "review" | "save" | "replay";

export function Portfolio() {
  const [input, setInput] = useState(blank);
  const [draft, setDraft] = useState(blank);
  const { feeds, notice } = useMarketCatalog();
  const [preview, setPreview] = useState<Preview>();
  const [study, setStudy] = useState<Study>();
  const [pending, setPending] = useState<Action | "open" | "import" | null>("open");
  const [retry, setRetry] = useState(false);
  const [matched, setMatched] = useState(false);
  const [error, setError] = useState("");
  const active = useRef(false);

  useEffect(() => {
    active.current = true;
    let cancelled = false;
    const id = new URLSearchParams(location.search).get("record");
    const opening = id === null ? Promise.resolve(undefined) : read(id);
    opening.then(saved => {
      if (!cancelled) setStudy(saved);
    }, () => {
      if (!cancelled) setError("Saved portfolio could not be verified. Check the link and the local archive.");
    }).finally(() => { if (!cancelled) setPending(null); });
    return () => { cancelled = true; active.current = false; };
  }, []);

  function edit(next: Inputs) {
    if (new URLSearchParams(location.search).has("record")) history.replaceState(null, "", route);
    setStudy(undefined);
    setPreview(undefined);
    setRetry(false);
    setMatched(false);
    setError("");
    // A holding edit or local import can make a previously new symbol held.
    const alternatives = next.alternatives.map(a =>
      a.kind && next.holdings.some(h => h.symbol === a.symbol) ? purchaseOnly(a) : a);
    setInput({ ...next, alternatives });
  }

  function swap() {
    if (input.workspace === "personal") {
      setDraft(input);
      edit(example);
    } else edit(draft);
  }

  async function load(file: File) {
    setPending("import");
    setPreview(undefined);
    setRetry(false);
    try {
      if (file.size > 2_000_000) throw new Error();
      const next = importPortfolio(await file.text(), input);
      if (active.current) edit(next);
    } catch {
      if (active.current) setError("Check your portfolio JSON and the 2 MB size limit. Your draft is unchanged.");
    } finally {
      if (active.current) setPending(null);
    }
  }

  async function run(action: Action) {
    if (pending) return;
    setPending(action);
    setError("");
    setMatched(false);
    try {
      if (action === "review") {
        const review = await request<Preview>(`${endpoint}/preview`, input);
        if (!active.current) return;
        checkEvidence(review, input);
        if (!review.preview_digest) throw new Mismatch();
        setPreview({ ...review, submission_id: crypto.randomUUID() });
      } else if (action === "save" && preview) {
        const saved = verify(await request<Study>(endpoint, {
          ...input, submission_id: preview.submission_id, preview_digest: preview.preview_digest,
        }));
        if (!active.current) return;
        checkEvidence(saved.result, input);
        if (saved.result.market_digest !== preview.market_digest || !same(saved.result.prices, preview.prices) ||
            saved.result.policy_digest !== preview.policy_digest || saved.result.provider !== preview.provider ||
            saved.result.source_sha256 !== preview.source_sha256)
          throw new Mismatch();
        history.replaceState(null, "", recordUrl(saved.study_id));
        setStudy(saved);
        setPreview(undefined);
      } else if (action === "replay" && study) {
        const replay = await read(study.study_id, true);
        if (!active.current) return;
        if (!same(replay, study)) throw new Mismatch();
        setMatched(true);
      }
    } catch (failure) {
      if (!active.current) return;
      if (action === "save" && !(failure instanceof Mismatch) &&
          (!(failure instanceof Response) || failure.status >= 500)) {
        setRetry(true);
        setError("Save not confirmed. Retry to check the same submission.");
      } else {
        setPreview(undefined);
        setStudy(undefined);
        setRetry(false);
        if (action === "replay") {
          setError("Portfolio replay could not be verified. Check the archive and reload the saved link.");
        } else if (failure instanceof Response && failure.status === 422) {
          setError("Check policy confirmation, positive amounts, unique names and holdings. Use one type per symbol and the same dated weights totaling 100% for each fund.");
        } else {
          setError("Check the latest price session, holdings session, UTC availability, fund dates and parent. Review again.");
        }
      }
    } finally {
      if (active.current) setPending(null);
    }
  }

  if (pending === "open") return <>{notice}<p role="status">Opening portfolio…</p></>;
  const practice = input.workspace === "fictional";
  const available = feeds?.filter(f => (f.feed_id === example.feed_id) === practice);
  const ready = available?.some(f => f.feed_id === input.feed_id);
  return <div className={styles.desk} aria-busy={!!pending}>
    {notice}
    {!study && <form className="composer" aria-label="Portfolio fit" onSubmit={e => {
      e.preventDefault();
      if (ready && !preview) void run("review");
    }}>
      <fieldset disabled={!!pending}>
        <Editor input={input} feeds={available} edit={edit} swap={swap} load={load} />
        {!preview && <div className={styles.actions}>
          <button className="primary" type="submit" disabled={!ready}>{pending === "review" ? "Reviewing…" : "Review portfolio"}</button>
        </div>}
      </fieldset>
    </form>}
    {error && <p role="alert" tabIndex={-1} ref={focus}>{error}</p>}
    {preview && <section className="answer" aria-label="Portfolio preview">
      <h2 tabIndex={-1} ref={focus}>Review portfolio</h2>
      <Review evidence={preview} />
      <p>Save the inputs, evidence and comparison in your local journal. No orders will be placed.</p>
      <div className={styles.actions}>
        <button className="primary" disabled={!!pending} onClick={() => run("save")}>
          {pending === "save" ? "Saving…" : retry ? "Retry comparison" : "Save comparison"}
        </button>
      </div>
    </section>}
    {study && <section className="answer" aria-label="Portfolio results" tabIndex={-1} ref={focus}>
      <Statement study={study} />
      {study.parent_id && <a href={recordUrl(study.parent_id)}>Open parent portfolio</a>}
      <div className={styles.actions}>
        <a href={route}>New portfolio</a>
        {study.result.inputs.workspace === "fictional" && draft !== blank &&
          <button className="link" disabled={!!pending} onClick={() => edit(draft)}>Return to my draft</button>}
        <button className="link" disabled={!!pending} onClick={() => run("replay")}>
          {pending === "replay" ? "Checking…" : "Replay portfolio"}
        </button>
        <button className="primary" disabled={!!pending} onClick={() => {
          const original = study.result.inputs;
          edit({ ...original, parent_id: study.study_id,
            policy: { ...original.policy, confirmed: original.workspace === "fictional" } });
        }}>Revise portfolio</button>
      </div>
      {matched && <p role="status">Portfolio replay matched.</p>}
    </section>}
  </div>;
}
