"use client";

import { cohort, completed, defaultRun, focus, link, route, utc } from "./ForecastData";
import { useForecastJournal } from "./ForecastJournal";
import { ForecastRun } from "./ForecastRun";
import { Table } from "./ForecastTable";
import { ForecastReview, modes } from "./ForecastReview";
import styles from "./forecast.module.css";

type Journal = ReturnType<typeof useForecastJournal>;

function RunForm({ journal }: { journal: Journal }) {
  const { catalog, selection, busy, confirmation, edit, preview, current } = journal;
  if (!catalog) return null;
  if (!selection || !catalog.datasets.length) return <p>Import a dataset locally, then reload to preview a run.</p>;
  const dataset = catalog.datasets.find(d => d.id === selection.dataset_id);
  const cuts = dataset?.cuts ?? [];
  const start = selection.cuts[0];
  const end = selection.cuts.at(-1);
  function choose(first: string, last: string) {
    if (dataset) edit({ action: "run", dataset_id: dataset.id, cuts: cuts.filter(c => c >= first && c <= last) });
  }
  return <form className={current ? "answer" : "composer"} onSubmit={event => {
    event.preventDefault();
    if (!confirmation && dataset && selection.cuts.length) void preview(selection);
  }}>
    <h2>{current ? "Start another run" : "How far off were the forecasts when prices fell?"}</h2>
    <fieldset disabled={!!busy} className={styles.fields}>
      <label className={styles.full}>Dataset version
        <select value={selection.dataset_id} onChange={e => {
          const next = catalog.datasets.find(d => d.id === e.target.value);
          if (next) edit(defaultRun(next));
        }}>
          {!dataset && <option disabled value={selection.dataset_id}>Saved version unavailable</option>}
          {catalog.datasets.map(d => <option key={d.id} value={d.id}>{d.name} · {d.id}</option>)}
        </select>
      </label>
      <small className={styles.full}>{dataset ? `${cohort(dataset.mode)} · ${dataset.symbols} stocks · ${dataset.id}` :
        "Choose an available version to start a new run."}</small>
      <label>First signal date
        <select value={start ?? ""} disabled={!cuts.length} onChange={e => choose(e.target.value, end ?? e.target.value)}>
          {cuts.map(c => <option key={c} disabled={!!end && c > end}>{c}</option>)}
        </select>
      </label>
      <label>Last signal date
        <select value={end ?? ""} disabled={!cuts.length} onChange={e => choose(start, e.target.value)}>
          {cuts.map(c => <option key={c} disabled={c < start}>{c}</option>)}
        </select>
      </label>
      <small className={styles.full}>Cutoff at 22:00 UTC on each signal date. Target: the next quarter’s final close.</small>
      {!confirmation && <button className="primary" disabled={!cuts.length || !selection.cuts.length}>Preview run</button>}
    </fieldset>
  </form>;
}

function Confirmation({ journal }: { journal: Journal }) {
  const { confirmation, confirm, discard, busy } = journal;
  if (!confirmation) return null;
  const { draft, preview, retry } = confirmation;
  const features = Object.entries(preview.feature_coverage ?? {});
  const review = draft.action === "review";
  const name = review ? "Review preview" : "Run preview";
  return <section className="answer" aria-label={name} tabIndex={-1} ref={focus}>
    <h2>{name}</h2>
    {retry && <p>Submission ID: <code>{confirmation.id}</code></p>}
    <p>{review ? `${draft.symbol} · ${draft.cut} · ${modes[draft.mode]}` : `Dataset ${draft.dataset_id}`}
      {" · "}{cohort(preview.mode)}</p>
    <p>{preview.rows} rows · {preview.gaps} gaps · Cost: {preview.cost ?? "unknown"}</p>
    <p>Cutoffs (UTC): {preview.cutoffs.map(utc).join(", ")}</p>
    {preview.warning && <p><strong>{preview.warning}</strong></p>}
    {features.length > 0 && <Table name="Feature coverage" columns={["Feature", "Usable rows"]}>
      {features.map(([feature, count]) => <tr key={feature}>
        <th scope="row">{feature}</th><td>{count} of {preview.rows}</td>
      </tr>)}
    </Table>}
    {preview.outbound ? <details open>
      <summary>Permitted outbound content</summary>
      <pre role="region" aria-label="Permitted outbound content" tabIndex={0}>{JSON.stringify(preview.outbound, null, 2)}</pre>
    </details> : <p>No outbound content.</p>}
    <div className="row controls">
      <button className="primary" disabled={!!busy} onClick={confirm}>
        {retry ? "Retry confirmation" : review ? "Confirm review" : "Confirm run"}
      </button>
      <button className="link" disabled={!!busy} onClick={discard}>Cancel preview</button>
    </div>
  </section>;
}

export function Forecast() {
  const journal = useForecastJournal();
  const { current, busy, error, catalog, confirmation, progress, matched, replay } = journal;
  return <div className={styles.desk}>
    <div className="row title">
      <h1>Forecast Lab</h1>
      {current && <a href={route}>New run</a>}
    </div>
    {current && <section key={current.id} className="composer" aria-label="Saved record" tabIndex={-1} ref={focus}>
      <div className="row">
        <strong>{[...new Set([current.mode, current.evidence_mode, current.cohort])]
          .filter((value): value is string => !!value).map(cohort).join(" · ")}</strong>
        <button className="link" disabled={!!busy} onClick={replay}>Verify saved record</button>
      </div>
      <small>{utc(current.created_at)} · Dataset {current.dataset_id}</small>
      {matched && <p role="status" tabIndex={-1} ref={focus}>
        {completed(current) ? "Saved evidence and result verified offline." : "History integrity verified offline."}
      </p>}
      {completed(current) ? current.action === "review" ?
        <ForecastReview review={current} /> :
        <ForecastRun run={current} busy={!!busy} discard={journal.discard}
          preview={journal.preview} hasPreview={!!confirmation} /> :
        <>
          <p role="alert">{current.action} {current.status}. {current.result?.reason ?? current.result?.error}
            {current.result?.done != null && ` Finished steps: ${current.result.done}.`}
            {" "}Check the evidence before previewing another attempt.</p>
          {"parent_id" in current.request && <a href={link(current.request.parent_id)}>Reopen parent run</a>}
        </>}
    </section>}
    {confirmation?.draft.action === "review" && <Confirmation journal={journal} />}
    {busy && <p role="status" ref={focus} tabIndex={-1}>{busy}
      {progress && <> {progress.status}: {progress.done} of {progress.total}
        {progress.total > 0 && <progress aria-label="Forecast progress" value={progress.done} max={progress.total} />}</>}
    </p>}
    {error && <p role="alert" ref={focus} tabIndex={-1}>{error}</p>}
    <RunForm journal={journal} />
    {confirmation?.draft.action === "run" && <Confirmation journal={journal} />}
    {!!catalog?.records.length && <section className="answer" aria-label="Forecast history">
      <h2>Forecast history</h2>
      <ol className={styles.history}>
        {catalog.records.map(item => <li key={item.id}>
          <a href={link(item.id)} aria-current={current?.id === item.id ? "page" : undefined}>
            {{review:"Evidence review",run:"Forecast run",shadow:"Shadow registration",holdout:"Holdout",
              resolve:"Outcome settlement",correct:"Linked correction"}[item.action]} · {utc(item.created_at)}
          </a>
          <small>Receipt: {item.status}{item.review_status && ` · Review: ${item.review_status}`} · {item.dataset_id} · {item.id}</small>
        </li>)}
      </ol>
    </section>}
  </div>;
}
