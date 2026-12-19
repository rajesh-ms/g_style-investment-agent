import { decisionTime, link, type Review } from "./ForecastData";
import styles from "./forecast.module.css";

export const modes = { none: "No review", local: "Local rules (offline)", copilot: "Copilot (opt in)" };
type View = {
  side: "bull" | "bear"; abstain: boolean; support: string[]; contradiction: string[];
  change_if: string; target?: string | null;
};
type Arm = {
  views: View[]; challenge?: View; reply?: View; dissent: string[][];
  quality: {
    disagreement: boolean; abstentions: number;
    unsupported_claims: number | null; missed_contradictions: number | null;
  };
};
export type ReviewResult = {
  mode: keyof typeof modes; status: string; missing: string[];
  factors: Record<string, { factor: string; state: string; pivot: number }>;
  arms: Partial<Record<"none" | "single" | "sealed" | "challenged", Arm>>;
  usage: { calls: number; tokens: number | null; cost: string | null; latency_ms: number };
};
const names = { none: "No review", single: "Single assessment", sealed: "Sealed assessments",
  challenged: "Challenge and reply" };

function References({ ids }: { ids: string[] }) {
  if (!ids.length) return <>None</>;
  return <>{ids.map((id, i) => <span key={id}>{i > 0 && ", "}
    <a href={`#factor-${encodeURIComponent(id)}`}>{id}</a></span>)}</>;
}

function Assessment({ view, title }: { view: View; title?: string }) {
  return <div className={styles.assessment}>
    <h4>{title && `${title} · `}{view.side === "bull" ? "Bull" : "Bear"}{view.abstain && " · Abstained"}</h4>
    {view.target !== undefined && <p>Target: <References ids={view.target ? [view.target] : []} /></p>}
    <p>Support: <References ids={view.support} /></p>
    <p>Contradictory evidence: <References ids={view.contradiction} /></p>
    <p>Change the view if: {view.change_if}.</p>
  </div>;
}

export function ForecastReview({ review }: { review: Review }) {
  const { parent_id, symbol, cut } = review.request;
  const { mode, usage, status, arms, factors, missing } = review.result;
  const target = `${link(parent_id)}&${new URLSearchParams({ symbol, cut })}#evidence`;
  return <section aria-label="Evidence review">
    <h2>Evidence review · {symbol}</h2>
    <p><time dateTime={review.cutoff}>{decisionTime(review.cutoff)}</time> · {modes[mode]} · {status}</p>
    <a href={target}>Open reviewed evidence</a>
    <p>These assessments cannot change the forecast. Reviewer agreement does not measure price accuracy.</p>
    <small>{usage.calls} calls · Tokens: {usage.tokens ?? "unknown"} · Cost: {usage.cost ?? "unknown"}
      {" · "}Provider time: {usage.latency_ms} ms</small>
    {(Object.keys(names) as (keyof typeof names)[]).map(key => {
      const arm = arms[key];
      if (!arm) return null;
      const quality = arm.quality;
      return <section key={key} className={styles.division}>
        <h3>{names[key]}</h3>
        {key === "none" ? <p>Original forecast without reviewer input.</p> : <>
          <small>Abstentions: {quality.abstentions} · Unsupported claims: {quality.unsupported_claims ?? "ungraded"}
            {" · "}Missed contradictions: {quality.missed_contradictions ?? "ungraded"}</small>
          <div className={styles.assessments}>
            {arm.challenge && arm.reply ? <>
              <Assessment view={arm.challenge} title="Challenge" />
              <Assessment view={arm.reply} title="Reply" />
            </> : arm.views.map((view, i) => <Assessment view={view} key={i} />)}
          </div>
          {quality.disagreement && <p><strong>Unresolved dissent:</strong>{" "}
            {arm.dissent.map((refs, i) => <span key={i}>{i > 0 && " versus "}
              <References ids={refs} /></span>)}</p>}
        </>}
      </section>;
    })}
    <h3>Reviewed factors</h3>
    <p>Missing: {missing.join(", ") || "None"}</p>
    <dl className={styles.factors}>{Object.entries(factors).map(([id, f]) =>
      <div key={id} id={`factor-${id}`} tabIndex={-1}>
        <dt>{id} · {f.factor}</dt><dd>{f.state} {f.pivot}</dd>
      </div>)}</dl>
  </section>;
}
