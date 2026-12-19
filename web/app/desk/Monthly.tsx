import { useEffect, useState } from "react";
import { request } from "../research";
import { pct, signed, usd, utc, type Value } from "./ForecastData";
import { ScrollRegion, Table } from "./ForecastTable";
import desk from "./forecast.module.css";
import styles from "./monthly.module.css";

const endpoint = "/api/desk/monthly";
const historyUrl = "/?tool=monthly";
const link = (id: string) => `${historyUrl}&record=${encodeURIComponent(id)}`;
const origins = {
  fictional: "Fictional rehearsal", reconstruction: "Historical reconstruction",
  as_of: "Historical as-of research", simulated: "Simulated paper", forward: "Forward paper",
};
const actions = {
  develop: "Development", evaluate: "Locked evaluation", register: "Registration",
  settle: "Settlement", correct: "Correction",
};
type Entry = {
  id: string; mode?: keyof typeof origins; action?: keyof typeof actions; status?: string;
  origin?: keyof typeof origins;
  created_at?: string; parent_id?: string; dataset_id?: string; digest?: string;
  result?: Result;
};
type Member = {
  id: string; symbol?: string; issuer?: string; sector?: string; price?: Value; liquidity?: Value;
  momentum?: Value; recent?: Value; volatility?: Value; available_at?: string;
};
type Month = {
  mode?: keyof typeof origins;
  cut?: string; cutoff?: string; first?: string; end?: string; digest?: string;
  complete?: boolean; regime?: string; ideal_equal_return?: Value;
  members?: Member[]; excluded?: { id: string; reason?: string }[];
  rankings?: Record<string, { id: string; score?: Value }[]>; targets?: Record<string, string[] | null>;
};
type Period = {
  cut?: string; equity?: Value;
  daily?: { session?: string; equity?: Value }[];
  complete?: boolean; issues?: string[]; unresolved_weight?: Value;
  gross_return?: Value; net_return?: Value; cost_drag_bps?: Value; traded?: Value; costs?: Value; unfilled?: Value;
  cash_weight?: Value; turnover?: Value; index_return?: Value;
  orders?: { id?: string; session?: string; side?: string; quantity?: Value; price?: Value;
    fee?: Value; status?: string; estimated?: boolean }[];
  quality?: { rho?: Value; coverage?: Value; top_return?: Value; deciles?: Value[]; value_weight_return?: Value };
};
type Account = {
  periods?: Period[];
  summary?: {
    total_return?: Value; max_drawdown?: Value; cagr?: Value; volatility?: Value; sharpe?: Value;
    beta?: Value; recovery_days?: Value; worst_month?: Value; mean_rho?: Value; positive_fraction?: Value;
  };
};
type Result = {
  reason?: string;
  accounts?: Record<string, Account>;
  intents?: Record<string, {
    equity?: Value;
    orders?: { id?: string; side?: string; requested?: Value; quantity?: Value; reference?: Value; limit?: Value }[];
  }>;
  months?: Month[];
  source?: { name?: string; release?: string; locator?: string };
  policy?: { size?: number; top?: number };
  leader?: string; comparator?: string;
  decision?: {
    verdict?: string; reason?: string; mean_gain?: Value; mean_excess?: Value;
    intervals?: Record<string, Value[] | null>; regimes?: Record<string, Value>;
  };
  stresses?: Record<string, Value>;
  recovery_bounds?: { recovery: Value; verdict?: string; equity: Record<string, Value> }[];
  trials?: { model?: string; stage?: string; mean_excess?: Value }[];
  negative_control?: { repetitions?: number; flagged?: boolean; flagged_models?: string[] };
};
const number = (n?: Value) => n == null ? "—" : n.toLocaleString("en-US", { maximumFractionDigits: 6 });

function title(row: Entry) {
  const origin = row.mode && origins[row.mode];
  const source = row.result?.months?.[0]?.mode ?? row.origin;
  const action = row.action && actions[row.action];
  return [origin ?? "Unknown origin", row.mode === "simulated" && source && origins[source],
    action ?? "Unknown action"].filter(Boolean).join(" · ");
}

async function read(id: string | null) {
  if (id === null) {
    const { records } = await request<{ records: Entry[] }>(endpoint);
    if (!Array.isArray(records) || records.some(row => !row?.id)) throw new Error();
    return records;
  }
  if (!/^[\da-f-]{36}$/i.test(id)) throw new Error();
  const record = await request<Entry>(`${endpoint}/${id}`);
  if (record.id !== id) throw new Error();
  return record;
}

const lines = [
  { stroke: "var(--teal)" }, { stroke: "#89460b", strokeDasharray: "8 4" },
  { stroke: "var(--ink)", strokeDasharray: "2 4" },
];

function Portfolio({ result }: { result: Result }) {
  const { accounts = {}, leader, comparator } = result;
  const names = Object.keys(accounts);
  const [selected, setSelected] = useState(leader && names.includes(leader) ? leader : names[0]);
  const [width, setWidth] = useState(0);
  const models = [...new Set([selected, comparator, "equal_weight", ...names])]
    .filter((name): name is string => !!name && names.includes(name)).slice(0, 3);
  const series = models.map(name => {
    const marks = new Map<string, Value>();
    for (const period of accounts[name].periods ?? []) {
      for (const mark of period.daily ?? []) {
        if (mark.session) marks.set(mark.session, mark.equity ?? null);
      }
    }
    return marks;
  });
  const sessions = [...new Set(series.flatMap(marks => [...marks.keys()]))].sort();
  const values = series.flatMap(marks => [...marks.values()]).filter((v): v is number => v != null);
  const low = Math.min(...values), high = Math.max(...values);
  const left = usd(high).length * 8 + 14;
  const span = Math.max(114, width - left - 8);
  const last = sessions.length - 1;
  const x = (i: number) => left + span * (last ? i / last : .5);
  const y = (n: number) => high === low ? 90 : 162 - 144 * (n - low) / (high - low);
  return <section className={desk.division}>
    <div className="row">
      <h2>Portfolio paths</h2>
      {names.length > 3 && <label>Chart account
        <select value={selected} onChange={event => setSelected(event.target.value)}>
          {names.map(name => <option key={name}>{name}</option>)}
        </select>
      </label>}
    </div>
    {names.map(name => accounts[name].periods?.some(p => p.complete === false || p.unresolved_weight) &&
      <p key={name}><strong>{name}: incomplete or unresolved exposure.</strong> Marks are provisional.</p>)}
    {values.length ? <>
      <figure className={desk.chart}>
        <figcaption>Daily equity in USD. When a price is missing, the last adjusted price is carried forward. These values are provisional.
          <span className={desk.legend}>{models.map((name, i) => <span key={name}>
            <svg height="12" aria-hidden="true"><line x1="1" y1="6" x2="25" y2="6" {...lines[i]} /></svg>
            {name}</span>)}</span>
        </figcaption>
        <ScrollRegion name="Portfolio chart" onWidth={setWidth}>
          <svg role="img" aria-label={`Daily equity: ${models.join(", ")}. Exact values in Daily equity.`}
            viewBox={`0 0 ${left + span + 8} 196`}>
            {[...new Set([low, high])].map(n => <g key={n}>
              <line x1={left} x2={left + span} y1={y(n)} y2={y(n)} stroke="var(--line)" />
              <text textAnchor="end" x={left - 8} y={y(n) + 4}>{usd(n)}</text>
            </g>)}
            {series.map((marks, i) => {
              let path = "";
              sessions.forEach((date, j) => {
                const value = marks.get(date);
                if (value == null) return;
                const start = marks.get(sessions[j - 1]) == null;
                path += `${start ? "M" : "L"}${x(j)} ${y(value)}`;
                if (start && marks.get(sessions[j + 1]) == null) path += "h0.1";
              });
              return <path key={models[i]} d={path} {...lines[i]} strokeWidth="2.5" />;
            })}
            <text x={left} y="188" textAnchor="middle">{sessions[0]}</text>
            {last > 0 && <text x={left + span} y="188" textAnchor="end">{sessions[last]}</text>}
          </svg>
        </ScrollRegion>
      </figure>
      <details>
        <summary>Daily equity</summary>
        <Table name="Daily equity" columns={["Session", ...models]}>
          {sessions.map(date => <tr key={date}><th scope="row">{date}</th>
            {series.map((marks, i) => <td key={i}>{usd(marks.get(date))}</td>)}</tr>)}
        </Table>
      </details>
    </> : <p>No daily marks recorded.</p>}
    <Table name="Account summary" columns={["Account", "Total net", "Max drawdown", "Recovery days", "CAGR",
      "Volatility", "Sharpe", "Beta", "Worst month", "Mean rank ρ", "Positive ρ"]}>
      {names.map(name => {
        const s = accounts[name].summary;
        return <tr key={name}><th scope="row">{name}</th>
          <td>{signed(s?.total_return)}</td><td>{pct(s?.max_drawdown)}</td><td>{number(s?.recovery_days)}</td>
          <td>{pct(s?.cagr)}</td><td>{pct(s?.volatility)}</td><td>{number(s?.sharpe)}</td>
          <td>{number(s?.beta)}</td><td>{pct(s?.worst_month)}</td><td>{number(s?.mean_rho)}</td>
          <td>{pct(s?.positive_fraction)}</td></tr>;
      })}
    </Table>
  </section>;
}

function Quality({ quality }: { quality?: Period["quality"] }) {
  if (!quality) return <p>Ranking outcomes unavailable for this model and month.</p>;
  const { rho, coverage, top_return, value_weight_return, deciles = [] } = quality;
  const scale = Math.max(...deciles.map(n => Math.abs(n ?? 0))) || 1;
  return <>
    <p>Spearman ρ: {number(rho)} · Coverage: {pct(coverage)} · Top group: {signed(top_return)}
      {" · "}Value-weighted: {signed(value_weight_return)}</p>
    {!!deciles.length && <figure className={styles.deciles}>
      <figcaption>Gross return by decile · D1 ranks highest</figcaption>
      {deciles.map((n, i) => <div key={i}>
        <span>D{i + 1}</span>
        <span className={styles.track} aria-hidden="true">
          {n != null && <span style={{ left: `${50 + Math.min(n, 0) / scale * 50}%`,
            width: `${Math.abs(n) / scale * 50}%`, background: n < 0 ? "#89460b" : "var(--teal)" }} />}
        </span>
        <span>{signed(n)}</span>
      </div>)}
    </figure>}
  </>;
}

function Ledger({ rows, model }: { rows: Record<string, Period>; model: string }) {
  const orders = rows[model]?.orders;
  return <>
    <h3>Monthly accounts</h3>
    <small>Cost drag is gross minus net in basis points. Fills are modeled, not broker trades.</small>
    <Table name="Monthly accounts" columns={["Account", "Gross", "Net", "Cost drag", "Costs", "Unfilled",
      "Traded", "Turnover", "Cash", "Equity", "Unresolved"]}>
      {Object.entries(rows).map(([name, p]) => <tr key={name} aria-current={name === model ? "true" : undefined}>
        <th scope="row">{name}</th><td>{signed(p.gross_return)}</td><td>{signed(p.net_return)}</td>
        <td>{p.cost_drag_bps == null ? "—" : `${number(p.cost_drag_bps)} bp`}</td>
        <td>{usd(p.costs)}</td><td>{usd(p.unfilled)}</td><td>{usd(p.traded)}</td>
        <td>{pct(p.turnover)}</td><td>{pct(p.cash_weight)}</td><td>{usd(p.equity)}</td>
        <td>{pct(p.unresolved_weight)}</td></tr>)}
    </Table>
    {Object.entries(rows).map(([name, p]) => (p.complete === false || !!p.issues?.length) &&
      <p key={name}>{name}: {p.issues?.join(" · ") || "Incomplete account"}</p>)}
    <small>Broad index return: {signed(rows[model]?.index_return)}</small>
    {!!orders?.length && <details>
      <summary>Order details · {model} ({orders.length})</summary>
      <Table name="Order details" columns={["Security", "Session", "Side", "Shares", "Price", "Fee", "Status", "Auction"]}>
        {orders.map((order, i) => <tr key={i}>
          <th scope="row">{order.id ?? "—"}</th><td>{order.session ?? "—"}</td><td>{order.side ?? "—"}</td>
          <td>{number(order.quantity)}</td><td>{usd(order.price)}</td><td>{usd(order.fee)}</td>
          <td>{order.status ?? "—"}</td><td>{order.estimated == null ? "—" : order.estimated ? "Estimated" : "Observed"}</td>
        </tr>)}
      </Table>
    </details>}
  </>;
}

function Rankings({ month, model }: { month: Month; model: string }) {
  const [query, setQuery] = useState("");
  const term = query.trim().toLowerCase();
  const members = new Map(month.members?.map(m => [m.id, m]));
  const ranking = month.rankings?.[model] ?? [];
  const targets = month.targets?.[model];
  const ranks = new Map(ranking.map(({ id, score }, i) => [id, { rank: i + 1, score }]));
  const names = new Set([...ranks.keys(), ...members.keys(), ...(targets ?? [])]);
  const visible = [...names].filter(id => {
    const member = members.get(id);
    return [id, member?.symbol, member?.issuer, member?.sector].some(s => s?.toLowerCase().includes(term));
  });
  const excluded = month.excluded?.filter(row => [row.id, row.reason?.replaceAll("_", " ")]
    .some(s => s?.toLowerCase().includes(term)));
  return <>
    <h3>Monthly rankings</h3>
    <label>Search members and exclusions
      <input type="search" placeholder="Symbol, ID, issuer, sector or reason" value={query}
        onChange={event => setQuery(event.target.value)} />
    </label>
    <small>Targets show intended selections, not fills. Scores retain their original rank.</small>
    {visible.length ? <Table name="Monthly rankings" columns={["Security", "Rank", "Score", "Target",
      "Issuer", "Sector", "Close", "Liquidity", "Momentum", "Recent", "Volatility", "Available (UTC)"]}>
      {visible.map(id => {
        const m = members.get(id);
        return <tr key={id}>
          <th scope="row">{m?.symbol && `${m.symbol} · `}{id}</th>
          <td>{ranks.get(id)?.rank ?? "—"}</td><td>{number(ranks.get(id)?.score)}</td>
          <td>{targets == null ? "—" : targets.includes(id) ? "Yes" : "No"}</td>
          <td>{m?.issuer ?? "—"}</td><td>{m?.sector ?? "—"}</td><td>{usd(m?.price)}</td><td>{usd(m?.liquidity)}</td>
          <td>{pct(m?.momentum)}</td><td>{pct(m?.recent)}</td><td>{pct(m?.volatility)}</td>
          <td>{m?.available_at ? utc(m.available_at) : "—"}</td>
        </tr>;
      })}
    </Table> : <p>No matching members.</p>}
    {!!excluded?.length && <>
      <h3>Excluded securities</h3>
      <Table name="Excluded securities" columns={["Security ID", "Reason"]}>
        {excluded.map(row => <tr key={row.id}><th scope="row">{row.id}</th>
          <td>{row.reason?.replaceAll("_", " ") ?? "—"}</td></tr>)}
      </Table>
    </>}
  </>;
}

function Inspector({ result }: { result: Result }) {
  const { months = [], accounts = {} } = result;
  const intents = Object.keys(accounts).length ? undefined : result.intents;
  const cuts = [...new Set([...months.map(m => m.cut),
    ...Object.values(accounts).flatMap(a => a.periods?.map(p => p.cut) ?? [])]
    .filter((cut): cut is string => !!cut))].sort();
  const [cut, setCut] = useState(months[0]?.cut ?? cuts[0]);
  const [choice, setChoice] = useState(result.leader);
  if (!cut && !Object.keys(intents ?? {}).length) return null;
  const month = months.find(m => m.cut === cut);
  const rows: Record<string, Period> = {};
  for (const [name, account] of Object.entries(accounts)) {
    const period = account.periods?.find(p => p.cut === cut);
    if (period) rows[name] = period;
  }
  const models = [...new Set([...Object.keys(intents ?? {}), ...Object.keys(month?.rankings ?? {}),
    ...Object.keys(month?.targets ?? {}), ...Object.keys(rows)])];
  const model = choice && models.includes(choice) ? choice : models[0] ?? "";
  const intent = intents?.[model];
  const carried = !month && !!rows[model];
  const pending = result.decision?.verdict === "pending" || (carried && !rows[model].quality);
  return <section className={desk.division} aria-label="Monthly inspector">
    <h2>Monthly inspector</h2>
    <div className={desk.fields}>
      {cut && <label>Decision month
        <select value={cut} onChange={event => setCut(event.target.value)}>
          {cuts.map(date => <option key={date}>{date}</option>)}
        </select>
      </label>}
      <label>Ranking model
        <select disabled={!model} value={model} onChange={event => setChoice(event.target.value)}>
          {!model && <option value="">Unavailable</option>}
          {models.map(name => <option key={name}>{name}</option>)}
        </select>
      </label>
    </div>
    {carried && <p>Carried account period. No snapshot for this month in this record.</p>}
    {month && <>
      <p>Cutoff: {month.cutoff ? utc(month.cutoff) : "—"} · Regime: {month.regime ?? "—"}</p>
      <small>Entry {month.first ?? "—"} · Exit {month.end ?? "—"}</small>
      <p><strong>{month.complete == null ? "Coverage unknown" : month.complete ? "Complete roster" : "Incomplete roster"}</strong>
        {" · "}{month.members?.length ?? "—"} members · {month.excluded?.length ?? "—"} excluded</p>
      {month.digest && <small>Snapshot: <code>{month.digest}</code></small>}
    </>}
    {intent && <>
      <h3>Registered intent · {model}</h3>
      <p>Equity at registration: {usd(intent.equity)}. Intended orders are not fills.</p>
      {intent.orders?.length ? <Table name="Registered intent"
        columns={["Security", "Side", "Requested", "Capped shares", "Reference", "Limit"]}>
        {intent.orders.map((order, i) => <tr key={i}>
          <th scope="row">{order.id ?? "—"}</th><td>{order.side ?? "—"}</td>
          <td>{number(order.requested)}</td><td>{number(order.quantity)}</td>
          <td>{usd(order.reference)}</td><td>{usd(order.limit)}</td>
        </tr>)}
      </Table> : <p>{intent.orders ? "No intended orders." : "Orders unavailable."}</p>}
    </>}
    {!!Object.keys(rows).length && <Ledger key={`${cut}:${model}`} rows={rows} model={model} />}
    {month?.ideal_equal_return != null && <p>Ideal equal weight: {signed(month.ideal_equal_return)}
      {" · "}Executed net: {signed(rows.equal_weight?.net_return)}</p>}
    {pending && model !== "equal_weight" ? <p>Ranking outcomes pending settlement.</p> :
      <Quality quality={rows[model]?.quality} />}
    {month && <Rankings key={cut} month={month} model={model} />}
  </section>;
}

function Evidence({ result }: { result: Result }) {
  const { decision, stresses, trials, negative_control: control, recovery_bounds: bounds = [] } = result;
  const accounts = [...new Set(bounds.flatMap(row => Object.keys(row.equity)))];
  return <>
    {!!bounds.length && <section className={desk.division}>
      <h2>Recovery bounds</h2>
      <p>Estimated ending equity in USD at each assumed payout, as a share of the last adjusted price.</p>
      <Table name="Recovery bounds" columns={["Assumed recovery", "Verdict", ...accounts]}>
        {bounds.map(row => <tr key={row.recovery}>
          <th scope="row">{pct(row.recovery)}</th><td>{row.verdict ?? "—"}</td>
          {accounts.map(name => <td key={name}>{usd(row.equity[name])}</td>)}
        </tr>)}
      </Table>
    </section>}
    {(decision?.intervals || decision?.regimes || stresses || control) && <section className={desk.division}>
      <h2>Decision evidence</h2>
      <p>Monthly net gain over the simpler rule. Intervals show the middle 95% of block resamples.</p>
      <dl className={styles.measures}>
        {Object.entries(decision?.intervals ?? {}).map(([length, range]) =>
          <div key={length}><dt>Block: {length} months</dt>
            <dd>{range ? `${signed(range[0])} to ${signed(range[1])}` : "—"}</dd></div>)}
        {Object.entries(decision?.regimes ?? {}).map(([name, gain]) =>
          <div key={name}><dt>Index: {name}</dt><dd>{signed(gain)}</dd></div>)}
        {Object.entries(stresses ?? {}).map(([name, gain]) =>
          <div key={name}><dt>Stress: {name.replaceAll("_", " ")}</dt><dd>{signed(gain)}</dd></div>)}
      </dl>
      {control && <p>Negative control: {control.repetitions ?? "—"} shuffles · {control.flagged == null
        ? "result unavailable" : control.flagged ? "flagged for investigation" : "not flagged"}
        {!!control.flagged_models?.length && `: ${control.flagged_models.join(", ")}`}</p>}
    </section>}
    {!!trials?.length && <section className={desk.division}>
      <h2>Trial history</h2>
      <Table name="Trial history" columns={["Model", "Stage", "Mean excess vs equal weight"]}>
        {trials.map((trial, i) => <tr key={i}><th scope="row">{trial.model ?? "—"}</th>
          <td>{trial.stage ?? "—"}</td><td>{signed(trial.mean_excess)}</td></tr>)}
      </Table>
    </section>}
  </>;
}

function Report({ record }: { record: Entry }) {
  const result = record.result ?? {};
  const { source, policy, leader, comparator, decision } = result;
  return <article className="answer">
    <div className="row">
      <h2>{title(record)}</h2>
      <strong>{record.status ?? "Status unavailable"}</strong>
    </div>
    {record.created_at && <p className="as-of">{utc(record.created_at)}</p>}
    <p>{record.mode !== "forward" && "Not forward evidence. "}Paper research only. No trading authority.</p>
    {record.parent_id && <a href={link(record.parent_id)}>Parent record</a>}
    <details>
      <summary>Source and record</summary>
      <p>{source?.name ?? "Source unavailable"} · Release {source?.release ?? "—"}</p>
      <code>{source?.locator ?? "No locator"}</code>
      <small>Dataset: {record.dataset_id ?? "—"}</small>
      <small>Record: {record.id}</small>
      <small>Digest: <code>{record.digest ?? "—"}</code></small>
    </details>
    <section className={desk.division}>
      <div className="row">
        <h2>{leader ?? "Decision"}{policy && ` · Top ${policy.top ?? "—"} of ${policy.size ?? "—"}`}</h2>
        <span className="verdict">{decision?.verdict === "paper" ? "Paper observation only" :
          decision?.verdict ?? "No verdict recorded"}</span>
      </div>
      {(decision?.reason || result.reason) && <p>{decision?.reason || result.reason}</p>}
      {decision && ("mean_gain" in decision || "mean_excess" in decision) && <dl className={styles.measures}>
        <div><dt>Mean net gain vs {comparator ?? "simpler rule"}</dt><dd>{signed(decision.mean_gain)}</dd></div>
        <div><dt>Mean net excess vs equal weight</dt><dd>{signed(decision.mean_excess)}</dd></div>
      </dl>}
      <small>A dash means unavailable. Returns are monthly unless noted.</small>
    </section>
    {!!Object.keys(result.accounts ?? {}).length && <Portfolio result={result} />}
    <Inspector result={result} />
    <Evidence result={result} />
  </article>;
}

export function Monthly() {
  const id = new URLSearchParams(location.search).get("record");
  const [data, setData] = useState<Entry[] | Entry | null>();
  useEffect(() => {
    let active = true;
    read(id).then(result => { if (active) setData(result); })
      .catch(() => { if (active) setData(null); });
    return () => { active = false; };
  }, [id]);

  return <div className={desk.desk}>
    <div className="row title">
      <h1>Monthly selection</h1>
      <span className="origin">Read-only journal</span>
    </div>
    {id !== null && <a href={historyUrl}>Monthly history</a>}
    {data === undefined && <p role="status">Opening monthly journal…</p>}
    {data === null && <p role="alert">Could not load monthly {id === null ? "history" : "record"}. Check the link and local server, then reload.</p>}
    {Array.isArray(data) ? data.length ? <section className="composer">
      <h2>Monthly history</h2>
      <ul className={desk.history}>{data.map(row => <li key={row.id}>
        <div className="row">
          <a href={link(row.id)}>{title(row)}</a>
          <strong>{row.status ?? "Status unavailable"}</strong>
        </div>
        <small>{row.created_at && utc(row.created_at)} · {row.id}</small>
      </li>)}</ul>
    </section> : <section className="composer">
      <h2>No saved monthly records</h2>
      <p>For a fictional rehearsal, run this command from the project folder, then reload this page.</p>
      <pre><code>python -m research.monthly demo</code></pre>
    </section> : data && <Report record={data} />}
  </div>;
}
