import { useEffect, useRef, useState } from "react";
import { cohort, decisionTime, link, utc, type Case, type Evidence, type ReviewDraft, type Run } from "./ForecastData";
import { ForecastChart } from "./ForecastChart";
import { ForecastLearning } from "./ForecastLearning";
import { ForecastScores } from "./ForecastScores";
import { ForecastStrategies } from "./ForecastStrategies";
import { ScrollRegion } from "./ForecastTable";
import { modes } from "./ForecastReview";
import styles from "./forecast.module.css";

function Source({ entry }: { entry: Evidence }) {
  const url = [entry.url, entry.locator, entry.source].find(value => value && /^https?:\/\//i.test(value));
  return <>
    <code>{url ? <a href={url} rel="noreferrer" target="_blank">{entry.source}</a> : entry.source}</code>
    {entry.locator && entry.locator !== url && <code> · {entry.locator}</code>}
    {entry.available_at && <small>Available {utc(entry.available_at)}</small>}
    <details>
      <summary>Source record</summary>
      <pre role="region" aria-label={`Source record: ${entry.label}`} tabIndex={0}>{JSON.stringify(entry, null, 2)}</pre>
    </details>
  </>;
}

function Sources({ row, open }: { row: Case; open: boolean }) {
  const heading = useRef<HTMLElement>(null);
  useEffect(() => {
    if (open && location.hash === "#evidence") heading.current?.focus();
  }, [open]);
  return <details id="evidence" open={open} className={styles.division}>
    <summary ref={heading}>Source evidence</summary>
    <p>{row.symbol} · {decisionTime(row.cutoff)}</p>
    {row.evidence.length ? <ScrollRegion name="Evidence by input">
      <table aria-label="Source evidence" className={styles.evidence}>
        <thead><tr>{["Input", "Value", "Source and locator"].map(name =>
          <th key={name} scope="col">{name}</th>)}</tr></thead>
        <tbody>{row.evidence.map((entry, i) => <tr key={`${entry.id}-${i}`}>
          <th scope="row">{entry.label}<small>{entry.period}</small></th>
          <td>{entry.value == null ? "Unavailable" : String(entry.value)} {entry.unit}</td>
          <td><Source entry={entry} /></td>
        </tr>)}</tbody>
      </table>
    </ScrollRegion> : <p>No eligible observations for this stock and date.</p>}
  </details>;
}

type Props = {
  run: Run; busy: boolean; hasPreview: boolean; discard: () => void;
  preview: (draft: ReviewDraft) => void;
};

export function ForecastRun({ run, busy, hasPreview, discard, preview }: Props) {
  const { cases, summary, manifest } = run.result;
  const evidenceMode = run.evidence_mode ?? run.mode;
  const [params] = useState(() => new URLSearchParams(location.search));
  const [search, setSearch] = useState("");
  const [stock, setStock] = useState(params.get("symbol") ?? "");
  const [quarter, setQuarter] = useState(params.get("cut") ?? "");
  const [mode, setMode] = useState<ReviewDraft["mode"]>("none");
  const models = Object.keys(summary.models);
  const [model, setModel] = useState(() => {
    const requested = params.get("model");
    if (requested && models.includes(requested)) return requested;
    return models.includes("combined") ? "combined" : models[0] ?? "";
  });
  const stocks = [...new Set(cases.map(row => row.symbol))].sort()
    .filter(symbol => symbol.toLowerCase().includes(search.trim().toLowerCase()));
  const symbol = stock || stocks[0];
  const rows = cases.filter(row => row.symbol === symbol).sort((a, b) => a.cut.localeCompare(b.cut));
  const selected = quarter ? rows.find(row => row.cut === quarter) :
    rows.filter(row => row.status === "resolved").at(-1) ?? rows.at(-1);

  function changeStock(value: string) {
    discard();
    setStock(value);
    setQuarter("");
    history.replaceState(null, "", link(run.id));
  }

  return <>
    {run.request.action === "correct" && <p>Linked correction · <a href={link(run.request.parent_id)}>Open parent record</a></p>}
    {run.result.cohort && run.mode !== run.result.cohort && <p>{cohort(run.result.cohort)}</p>}
    {evidenceMode === "reconstruction" &&
      <p>Fixed watchlist with survivorship risk. Historical prices may be revised and source vintages incomplete.</p>}
    <ForecastStrategies run={run} busy={busy} />
    <h2 id="stock-forecasts" tabIndex={-1}>Actual vs predicted</h2>
    <fieldset className={styles.fields} disabled={busy}>
      <label>Search stocks
        <input type="search" value={search} autoComplete="off"
          onChange={e => { setSearch(e.target.value); changeStock(""); }} />
      </label>
      <label>Stock
        <select value={symbol ?? ""} disabled={!stocks.length} onChange={e => changeStock(e.target.value)}>
          {!stocks.includes(symbol) && <option value={symbol ?? ""} disabled>Choose a stock</option>}
          {stocks.map(name => <option key={name}>{name}</option>)}
        </select>
      </label>
      <label>Forecast model
        <select value={model} disabled={!models.length} onChange={e => { discard(); setModel(e.target.value); }}>
          {!models.length && <option value="">No predictions</option>}
          {models.map(name => <option key={name}>{name}</option>)}
        </select>
      </label>
      <label>Signal quarter
        <select value={selected?.cut ?? ""} disabled={!rows.length} onChange={e => {
          discard();
          setQuarter(e.target.value);
          history.replaceState(null, "", link(run.id));
        }}>
          {!selected && <option value="" disabled>Choose a date</option>}
          {rows.map(row => <option key={row.cut} value={row.cut}>{row.cut} · {row.status}</option>)}
        </select>
      </label>
    </fieldset>
    {selected ? <>
      <ForecastChart rows={rows} model={model} selected={selected} basis={run.basis}
        fictional={evidenceMode === "fictional"} />
      <Sources key={`${symbol}-${selected.cut}`} row={selected}
        open={params.get("symbol") === symbol && params.get("cut") === selected.cut} />
      <section className={styles.division}>
        <h3>Review the evidence for {symbol} · {selected.cut}</h3>
        <p>Compare independent assessments without changing the forecast.</p>
        <fieldset className={styles.fields} disabled={busy}>
          <label>Review mode
            <select value={mode} onChange={e => { discard(); setMode(e.target.value as ReviewDraft["mode"]); }}>
              {Object.entries(modes).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
            </select>
          </label>
          {!hasPreview && <button className="primary" onClick={() =>
            preview({ action: "review", parent_id: run.id, symbol, cut: selected.cut, mode })}>Preview review</button>}
        </fieldset>
      </section>
      {model && <ForecastScores summary={summary} model={model} cut={selected.cut} />}
      {model && summary.learning && <ForecastLearning id={run.id} model={model} learning={summary.learning} />}
    </> : <p role="status">{cases.length ? "No matching forecast. Check the stock or signal date." :
      "This run has no forecast cases. Check the inputs and dates."}</p>}
    <details className={styles.division}>
      <summary>Saved model versions and parameters</summary>
      <pre role="region" aria-label="Saved model versions and parameters" tabIndex={0}>{JSON.stringify(manifest, null, 2)}</pre>
    </details>
  </>;
}
