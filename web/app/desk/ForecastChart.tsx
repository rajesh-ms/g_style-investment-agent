import { useState } from "react";
import { cohort, decisionTime, pct, signed, usd, type Case } from "./ForecastData";
import { ScrollRegion, Table } from "./ForecastTable";
import styles from "./forecast.module.css";

type Props = { rows: Case[]; selected: Case; model: string; basis?: string | null; fictional?: boolean };
const calls = { up: "Up", down: "Down", flat: "Flat" };

function fallbackDate(row: Case) {
  const dates = [];
  if (row.observed_cut && row.observed_cut !== row.cut) dates.push(`Start observed ${row.observed_cut}`);
  if (row.observed_end && row.observed_end !== row.end) dates.push(`Close observed ${row.observed_end}`);
  return dates.join(" · ");
}

function Plot({ rows, selected, model }: Props) {
  const [available, setAvailable] = useState(0);
  const series = rows.map(row => {
    const estimate = row.predictions[model];
    return { actual: row.actual, point: estimate?.point, low: estimate?.bear, high: estimate?.bull };
  });
  const values = series.flatMap(Object.values).filter((v): v is number => v != null);
  if (!values.length) return <p>No prices available for this model and stock.</p>;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const left = Math.max(82, usd(max).length * 8 + 16);
  const last = rows.length - 1;
  const width = Math.max(available, left + 32 + Math.max(64, last * 18));
  const span = width - left - 32;
  const x = (i: number) => left + (last ? i * span / last : span / 2);
  const tickStep = Math.max(1, Math.ceil(64 * last / span));
  const y = (price: number) => max === min ? 90 : 158 - (price - min) * 136 / (max - min);
  return <figure className={styles.chart}>
    <figcaption>Actual close (solid squares) · Predicted (dashed line, circles) · Bear to bull (vertical range)</figcaption>
    <ScrollRegion name="Price chart by target date" onWidth={setAvailable}>
      <svg viewBox={`0 0 ${width} 198`} style={{ minWidth: width }} role="img"
        aria-label={`Actual vs predicted prices for ${selected.symbol}, ${model}. Values in the quarterly prices table.`}>
        <rect x={x(rows.indexOf(selected)) - 18} width={36} y={6} height={164} fill="var(--wash)" stroke="none" />
        {[...new Set([max, min])].map(n => <g key={n}>
          <line x1={left - 8} x2={width - 6} y1={y(n)} y2={y(n)} stroke="var(--line)" />
          <text x={left - 14} y={y(n) + 5} textAnchor="end">{usd(n)}</text>
        </g>)}
        {series.map(({ low, high }, i) => low != null && high != null &&
          <line key={i} x1={x(i)} x2={x(i)} y1={y(low)} y2={y(high)} stroke="var(--teal)" strokeOpacity=".32" strokeWidth={8} />)}
        {(["actual", "point"] as const).map(key =>
          <g key={key} stroke={key === "point" ? "var(--teal)" : "var(--ink)"}>
            {series.map((sample, i) => {
              const price = sample[key];
              const prev = series[i - 1]?.[key];
              if (price == null) return null;
              return <g key={i}>
                {prev != null && <line x1={x(i - 1)} y1={y(prev)} x2={x(i)} y2={y(price)}
                  strokeDasharray={key === "point" ? "6 5" : undefined} />}
                {key === "actual" ? <rect x={x(i) - 3} y={y(price) - 3} width={6} height={6} fill="var(--ink)" /> :
                  <circle cx={x(i)} cy={y(price)} r={5} />}
              </g>;
            })}
          </g>)}
        {rows.map((row, i) => (i === last || (i % tickStep === 0 && last - i >= tickStep)) && <text key={row.cut}
          x={x(i)} y={189} textAnchor="middle">{row.end.slice(0, 7)}</text>)}
      </svg>
    </ScrollRegion>
  </figure>;
}

function Selected({ selected: row, model }: Props) {
  const estimate = row.predictions[model];
  const error = row.errors?.[model];
  const point = estimate?.point;
  const probability = estimate?.probability;
  const fallback = fallbackDate(row);
  return <section aria-label="Selected forecast" className={styles.division}>
    <div className="row">
      <h3>{row.symbol} · <time dateTime={row.cutoff}>{decisionTime(row.cutoff)}</time> to <time>{row.end}</time></h3>
      <strong>{row.cohort && `${cohort(row.cohort)} · `}{row.status}</strong>
    </div>
    {fallback && <p>{fallback}. {row.challenger_reason}. Compatibility controls only;
      excluded from challenger scoring.</p>}
    <dl className={styles.figures}>
      <div><dt>Predicted close</dt><dd>{usd(point)}</dd></div>
      <div><dt>Actual close</dt><dd>{usd(row.actual)}</dd></div>
      <div><dt>Signed miss</dt><dd>{signed(error?.dollars, usd)}</dd></div>
    </dl>
    <p>Starting close: {usd(row.price)} · Miss vs actual: {signed(error?.percentage)}
      {" · "}Return error vs start: {signed(error?.return_error)}</p>
    <dl className={styles.bands}>
      <div><dt>Bear (10th)</dt><dd>{usd(estimate?.bear)}</dd></div>
      <div><dt>Base (50th)</dt><dd>{usd(estimate?.base)}</dd></div>
      <div><dt>Bull (90th)</dt><dd>{usd(estimate?.bull)}</dd></div>
    </dl>
    <p>Probability of increase <strong>{pct(probability)}</strong>
      {" · "}Point direction: {estimate?.direction ? calls[estimate.direction] : "—"}
      {" · "}Probability call: {estimate?.probability_call ? calls[estimate.probability_call] : "—"}</p>
    <small>Pooled calibration: {estimate?.n ?? "—"} settled cases. The range is not a guarantee.</small>
    {row.reason && <p>Case gap: {row.reason}</p>}
    {!estimate ? <p>Model prediction unavailable.</p> : estimate.reason && <p>Model gap: {estimate.reason}</p>}
    {row.original && <Table name="Archived and refitted prices" columns={["Model", "Archived", "Refit"]}>
      {[...new Set([...Object.keys(row.original), model])].map(name =>
        <tr key={name} aria-current={name === model ? "true" : undefined}>
          <th scope="row">{name}</th>
          <td>{usd(row.original?.[name])}</td><td>{usd(row.predictions[name]?.point)}</td>
        </tr>)}
    </Table>}
  </section>;
}

export function ForecastChart(props: Props) {
  const { rows, selected, model, basis, fictional } = props;
  const units = fictional ? "USD, fictional prices"
    : basis === "as_traded" ? "USD, as-traded closes in starting share units"
    : basis === "USD split-adjusted close, dividends excluded" ? "USD, split-adjusted, excluding dividends"
    : "USD, share basis unavailable";
  return <>
    <Selected {...props} />
    <Plot {...props} />
    <small>{units}. Miss = predicted minus actual. A dash means unavailable.</small>
    <ScrollRegion name="Price comparison by quarter">
      <table aria-label="Quarterly prices">
        <thead><tr>{["Target", "Predicted", "Actual", "Miss", "P(up)", "Status"].map(k =>
          <th key={k} scope="col">{k}</th>)}</tr></thead>
        <tbody>{rows.map(row => <tr key={row.cut} aria-current={row === selected ? "true" : undefined}>
          <th scope="row">{row.end}{fallbackDate(row) && <small className={styles.observed}>{fallbackDate(row)}</small>}</th>
          <td>{usd(row.predictions[model]?.point)}</td><td>{usd(row.actual)}</td>
          <td>{signed(row.errors?.[model]?.dollars, usd)}</td><td>{pct(row.predictions[model]?.probability)}</td>
          <td>{row.status}</td>
        </tr>)}</tbody>
      </table>
    </ScrollRegion>
  </>;
}
