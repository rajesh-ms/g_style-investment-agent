import { useState } from "react";
import { pct, signed, usd, type Run, type StrategyReport } from "./ForecastData";
import { ScrollRegion, Table } from "./ForecastTable";
import styles from "./forecast.module.css";

function label(id: string, benchmark: string) {
  if (id === "basket_hold") return "Basket hold";
  if (id === "benchmark_hold") return `${benchmark} hold`;
  if (id === "flat") return "flat (forecast only)";
  return id;
}

function PortfolioChart({ report, model }: { report: StrategyReport; model: string }) {
  const [available, setAvailable] = useState(0);
  const { quarters, models, benchmark } = report;
  const series = [
    { id: model, color: "var(--teal)", dash: undefined },
    { id: "basket_hold", color: "var(--ink)", dash: "7 5" },
    { id: "benchmark_hold", color: "var(--subtle)", dash: "1 5" },
  ].map(line => ({ ...line, name: label(line.id, benchmark), values: models[line.id]?.values }));
  if (!quarters.length || series.some(s => s.values?.length !== quarters.length)) {
    return <p>Quarter-end values are unavailable for this comparison.</p>;
  }
  const values = series.flatMap(s => s.values);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const left = Math.max(80, usd(max).length * 8 + 16);
  const last = quarters.length - 1;
  const width = Math.max(available, left + 110);
  const span = width - left - 32;
  const x = (i: number) => left + (last ? i * span / last : span / 2);
  const y = (value: number) => min === max ? 72 : 128 - (value - min) * 112 / (max - min);
  const step = Math.max(1, Math.ceil(68 * last / span));
  return <>
    <figure className={styles.chart}>
      <figcaption>
        Portfolio value at target quarter end (USD)
        <span className={styles.legend} aria-live="polite">
          {series.map(s => <span key={s.id}>
            <svg width="26" height="8" aria-hidden="true">
              <line x1="2" x2="24" y1="4" y2="4" stroke={s.color} strokeWidth={2.5} strokeDasharray={s.dash} />
            </svg>
            {s.name} <strong>{usd(s.values[last])}</strong>
          </span>)}
        </span>
      </figcaption>
      <ScrollRegion name="Portfolio chart by target date" onWidth={setAvailable}>
        <svg role="img" viewBox={`0 0 ${width} 162`} style={{ minWidth: width }}
          aria-label={`Quarter-end portfolio value in USD: ${model} vs basket hold and ${benchmark} hold. See Quarter-end values.`}>
          {[...new Set([max, min])].map(n => <g key={n}>
            <line x1={left - 4} x2={width - 4} y1={y(n)} y2={y(n)} stroke="var(--line)" strokeWidth={1} />
            <text x={left - 10} y={y(n) + 4} textAnchor="end">{usd(n)}</text>
          </g>)}
          {series.map(s => <g key={s.id} stroke={s.color}>
            <polyline points={s.values.map((v, i) => `${x(i)},${y(v)}`).join(" ")}
              strokeDasharray={s.dash} strokeWidth={s.dash ? 2 : 2.8} />
            {s.values.map((v, i) => <circle key={i} cx={x(i)} cy={y(v)} r={s.dash ? 2 : 3} fill={s.color} />)}
          </g>)}
          {quarters.map((q, i) => (last - i) % step === 0 &&
            <text key={q.end} x={x(i)} y={156} textAnchor="middle">{q.end.slice(0, 7)}</text>)}
        </svg>
      </ScrollRegion>
    </figure>
    <details>
      <summary>Quarter-end values</summary>
      <Table name="Quarter-end values" columns={["Target end", series[0].name, "Return", "MAPE", "Scored",
        series[1].name, series[2].name]}>
        {quarters.map((q, i) => <tr key={q.end}>
          <th scope="row">{q.end}</th>
          <td>{usd(series[0].values[i])}</td>
          <td>{signed(models[model].periods?.[i]?.return)}</td>
          <td>{pct(models[model].periods?.[i]?.mape)}</td>
          <td>{models[model].periods?.[i]?.scored ?? "—"}</td>
          <td>{usd(series[1].values[i])}</td><td>{usd(series[2].values[i])}</td>
        </tr>)}
      </Table>
    </details>
  </>;
}

export function ForecastStrategies({ run, busy }: { run: Run; busy: boolean }) {
  const [reportId, setReportId] = useState("");
  const [choice, setChoice] = useState("combined");
  if (!run.digest || !Array.isArray(run.strategy_reports)) return null;
  const reports = run.strategy_reports.filter(r => r?.parent_id === run.id && r.parent_digest === run.digest);
  const report = reports.find(r => r.id === reportId) ?? reports[0];
  if (!report) return null;
  const { models, benchmark, symbols } = report;
  const strategies = Object.keys(models).filter(id =>
    id !== "flat" && id !== "basket_hold" && id !== "benchmark_hold" && models[id].values.length);
  const model = strategies.includes(choice) ? choice : strategies[0];

  return <section className={styles.division} aria-labelledby="strategy-heading">
    <h2 id="strategy-heading">VectorBT strategy comparison</h2>
    <p>Basket scores and returns only. <a href="#stock-forecasts">View full-panel stock forecasts</a></p>
    <fieldset className={styles.fields} disabled={busy}>
      {reports.length > 1 && <label>Strategy report
        <select value={report.id} onChange={e => setReportId(e.target.value)}>
          {reports.map((r, i) => <option key={r.id} value={r.id}>
            {i + 1} · {r.benchmark} · {r.symbols.length} stocks
          </option>)}
        </select>
      </label>}
      {model && <label>Strategy model
        <select value={model} onChange={e => setChoice(e.target.value)}>
          {strategies.map(id => <option key={id}>{id}</option>)}
        </select>
      </label>}
    </fieldset>
    <small>Basket: {symbols.join(", ")} · Benchmark: {benchmark}</small>
    <small>{report.first} to {report.last} · {report.sessions} sessions · {usd(report.initial_cash)} initial cash</small>
    {model && <PortfolioChart report={report} model={model} />}
    <Table name="Strategy scores" columns={[
      "Strategy", "Return", "CAGR", "Max drawdown", "Orders", "Scored", "MAPE", "Direction", "Within 10%",
    ]}>
      {Object.entries(models).map(([id, score]) =>
        <tr key={id} aria-current={id === model ? "true" : undefined}>
          <th scope="row">{label(id, benchmark)}</th>
          <td>{signed(score.total_return)}</td><td>{signed(score.cagr)}</td>
          <td>{pct(score.max_drawdown)}</td><td>{score.orders ?? "—"}</td>
          <td>{score.scored}</td><td>{pct(score.mape)}</td>
          <td>{pct(score.direction)}</td><td>{pct(score.within10)}</td>
        </tr>)}
    </Table>
    <small>If the forecast exceeds the signal close, the strategy buys at the first open of the target quarter
      and holds until the next rebalance. Otherwise it holds cash.</small>
    <small>Equal initial sleeves, fractional split-adjusted units, no dividends or cash yield.
      {" "}{usd(report.fee)} per fill · {report.slippage_bps} bps slippage · {report.engine}</small>
  </section>;
}
