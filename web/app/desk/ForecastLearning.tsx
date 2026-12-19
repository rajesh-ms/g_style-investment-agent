import type { MouseEvent } from "react";
import { link, signed } from "./ForecastData";
import styles from "./forecast.module.css";

type Miss = {
  symbol: string; cut: string; end: string; model: string; percentage: number;
  cause: string; reference: string | null;
};
type Regression = Miss & { control: string; mape_gain: number };
export type Learning = {
  counts: Record<string, Record<string, number>>;
  exemplars: Miss[]; regressions: Regression[];
  proposals: { model: string; cause: string; version: number; proposal: string }[];
};

// A regression and an exemplar can share a URL. Native fragment navigation
// won't remount the report or reopen a disclosure the reader has closed.
function reopenEvidence(event: MouseEvent<HTMLAnchorElement>) {
  if (event.currentTarget.href !== location.href || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  const evidence = document.querySelector<HTMLDetailsElement>("#evidence");
  if (!evidence) return;
  event.preventDefault();
  evidence.open = true;
  evidence.querySelector("summary")?.focus();
}

function Example({ id, item }: { id: string; item: Miss | Regression }) {
  const { symbol, cut, model } = item;
  const query = new URLSearchParams({ symbol, cut, model });
  const regression = "control" in item;
  return <li>
    <a href={`${link(id)}&${query}#evidence`} onClick={reopenEvidence}>
      {regression ? `Regression vs ${item.control}` : "Exemplar"} · {symbol} · {cut}
    </a>
    <small>Target {item.end} · Miss: {signed(item.percentage)}
      {regression && ` · MAPE gain: ${signed(item.mape_gain)}`}
      {" · "}{item.cause.replaceAll("_", " ")}{item.reference && ` · ${item.reference}`}</small>
  </li>;
}

export function ForecastLearning({ id, model, learning }: { id: string; model: string; learning: Learning }) {
  const counts = Object.entries(learning.counts[model] ?? {});
  const exemplars = learning.exemplars.filter(item => item.model === model);
  const regressions = learning.regressions.filter(item => item.model === model);
  const proposals = learning.proposals.filter(item => item.model === model);
  return <section aria-label="Forecast learning" className={styles.division}>
    <h2>Forecast learning · {model}</h2>
    <p>All quarters · {counts.map(([cause, n]) =>
      `${cause.replaceAll("_", " ")}: ${n} ${n === 1 ? "miss" : "misses"}`).join(" · ") || "No recorded misses."}</p>
    {proposals.length > 0 && <>
      <h3>Proposals for independent evaluation</h3>
      {proposals.map(p => <p key={p.cause}>{p.cause.replaceAll("_", " ")} · v{p.version}: {p.proposal}</p>)}
    </>}
    {exemplars.length > 0 && <>
      <h3>Largest miss by cause</h3>
      <ul className={styles.history}>{exemplars.map(item =>
        <Example key={item.cause} id={id} item={item} />)}</ul>
    </>}
    <h3>Regressions ({regressions.length})</h3>
    {regressions.length > 0 && <ul className={`${styles.history} ${styles.scroll}`}>
      {regressions.map(item => <Example key={`${item.symbol}-${item.cut}-${item.control}`} id={id} item={item} />)}
    </ul>}
  </section>;
}
