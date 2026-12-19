import { useState } from "react";
import { pct, signed, usd, type Value } from "./ForecastData";
import { Table } from "./ForecastTable";
import type { Learning } from "./ForecastLearning";
import styles from "./forecast.module.css";

type Direction = "down" | "flat" | "up";
const measures = { mape: "MAPE", direction: "Direction", within10: "Within 10%" };
const scoreColumns = ["MAPE", "Median APE", "MAE (USD)", "Bias", "Direction", "Down recall", "Brier"];
type ScoreValues = {
  mape: Value; median_ape: Value; mae_dollars: Value; bias: Value; direction: Value; down_recall: Value; brier: Value;
};
type Hypothesis = { met: boolean | null } & ({ below: number } | { above: number });
type Scores = ScoreValues & {
  attempted: number; scored: number; coverage: Value; reasons: Record<string, Record<string, number>>;
  within10: Value; observed_up: Value; predicted_up: Value; up_recall: Value; balanced_accuracy: Value;
  false_bull: Value; down_bias: Value; down_mape: Value;
  confusion: Record<Direction, Record<Direction, number>>;
  interval_coverage: Value; interval_width: Value; interval_n: number;
  probability_n: number; probability_disagreements: number; probability_accuracy: Value;
  reliability: { lower: number; upper: number; count: number; mean_probability: Value; hit_rate: Value }[];
  hypotheses?: Record<keyof typeof measures, Hypothesis>;
};
type Pair = {
  n: number; wins: number; losses: number; ties: number; mape_gain: Value;
  probability_n: Value; model: ScoreValues; control: ScoreValues;
};
type Match = Pair & {
  periods: Record<string, Pair>; conditions: Record<string, Pair>;
  uncertainty: { dates: number; mean_gain: Value; standard_error: Value; status: string };
};
export type Summary = {
  models: Record<string, Scores>; periods: Record<string, Record<string, Scores>>;
  conditions: Record<string, string>;
  matched: Record<string, Record<string, Match>>;
  learning?: Learning;
};

function ScoreCells({ score: s }: { score: ScoreValues }) {
  return <>
    <td>{pct(s?.mape)}</td><td>{pct(s?.median_ape)}</td><td>{usd(s?.mae_dollars)}</td>
    <td>{signed(s?.bias)}</td><td>{pct(s?.direction)}</td><td>{pct(s?.down_recall)}</td>
    <td>{s?.brier?.toFixed(4) ?? "—"}</td>
  </>;
}

function Matched({ model, control, match, cut }: { model: string; control: string; match: Match; cut?: string }) {
  const pair = cut ? match.periods[cut] : match;
  if (!pair) return null;
  const uncertainty = match.uncertainty;
  return <section aria-label={`Against ${control}`}>
    <p><strong>Against {control}</strong> ({pair.n} pairs): {pair.wins} wins, {pair.losses} losses,
      {" "}{pair.ties} ties. MAPE improvement: {signed(pair.mape_gain)}.</p>
    <Table name={`Paired scores against ${control}`} columns={["Model", ...scoreColumns]}>
      <tr><th scope="row">{model}</th><ScoreCells score={pair.model} /></tr>
      <tr><th scope="row">{control}</th><ScoreCells score={pair.control} /></tr>
    </Table>
    <small>Brier scores use {pair.probability_n ?? "—"} matched probabilities.</small>
    {!cut && <>
      <Table name={`Watchlist conditions against ${control}`} columns={["Condition", "Pairs", "Wins", "Losses", "Ties", "MAPE gain"]}>
        {Object.entries(match.conditions).map(([label, row]) => <tr key={label}>
          <th scope="row">{label}</th><td>{row.n}</td><td>{row.wins}</td><td>{row.losses}</td>
          <td>{row.ties}</td><td>{signed(row.mape_gain)}</td>
        </tr>)}
      </Table>
      <small>Uncertainty across {uncertainty.dates} date blocks · Mean gain: {signed(uncertainty.mean_gain)}
        {" · "}{uncertainty.standard_error == null ? uncertainty.status : `Standard error: ${pct(uncertainty.standard_error)}`}
      </small>
    </>}
  </section>;
}

function Hypotheses({ score }: { score: Scores }) {
  const targets = score.hypotheses;
  if (!targets) return null;
  return <Table name="Hypotheses" columns={["Hypothesis", "Observed", "Result"]}>
    {(Object.keys(measures) as (keyof typeof measures)[]).map(key => {
      const target = targets[key];
      return <tr key={key}>
        <th scope="row">{measures[key]} {"below" in target ? `below ${pct(target.below)}` : `above ${pct(target.above)}`}</th>
        <td>{pct(score[key])}</td>
        <td>{target.met == null ? "Unavailable" : target.met ? "Met" : "Not met"}</td>
      </tr>;
    })}
  </Table>;
}

function Diagnostics({ score: s }: { score: Scores }) {
  const gaps = Object.entries(s.reasons).flatMap(([status, counts]) =>
    Object.entries(counts).map(([reason, count]) => `${status}: ${reason} (${count})`));
  return <section className={styles.division} aria-label="Downside and calibration">
    <h3>Downside and calibration</h3>
    <p>On actual declines, the model called a decline {pct(s.down_recall)} of the time.
      {" "}False bull rate: {pct(s.false_bull)}. Signed bias: {signed(s.down_bias)}. MAPE: {pct(s.down_mape)}.</p>
    <p>Observed interval coverage: {pct(s.interval_coverage)} across {s.interval_n} ranges.
      {" "}Mean width: {usd(s.interval_width)}.</p>
    <p>Brier score: {s.brier?.toFixed(4) ?? "—"} across {s.probability_n} probability estimates.
      {" "}Call accuracy: {pct(s.probability_accuracy)}. Point and probability disagreed {s.probability_disagreements} times.</p>
    <details>
      <summary>Direction and reliability</summary>
      <p>Predicted up: {pct(s.predicted_up)} · Observed up: {pct(s.observed_up)} · Up recall: {pct(s.up_recall)}
        {" · "}Balanced accuracy: {pct(s.balanced_accuracy)} · Within 10%: {pct(s.within10)}</p>
      <Table name="Direction counts" columns={["Actual", "Called down", "Called flat", "Called up"]}>
        {Object.entries(s.confusion).map(([direction, counts]) => <tr key={direction}>
          <th scope="row">{direction}</th><td>{counts.down}</td><td>{counts.flat}</td><td>{counts.up}</td>
        </tr>)}
      </Table>
      {s.reliability.length ? <Table name="Reliability" columns={["P(up) band", "Cases", "Mean P(up)", "Observed up"]}>
        {s.reliability.map(b => <tr key={b.lower}><th scope="row">{pct(b.lower)}–{pct(b.upper)}</th>
          <td>{b.count}</td><td>{pct(b.mean_probability)}</td><td>{pct(b.hit_rate)}</td></tr>)}
      </Table> : <p>No scored probabilities for this selection.</p>}
    </details>
    <details>
      <summary>Coverage and gaps · {s.scored} of {s.attempted} scored</summary>
      <p>{gaps.join(" · ") || "All attempts scored."}</p>
    </details>
  </section>;
}

export function ForecastScores({ summary, model, cut }: { summary: Summary; model: string; cut: string }) {
  const [single, setSingle] = useState(false);
  const scores = single ? summary.periods[cut] : summary.models;
  const selected = scores?.[model];
  return <section className={styles.division}>
    <div className="row">
      <h2>Model comparison</h2>
      <label>Score period
        <select value={single ? "one" : "all"} onChange={e => setSingle(e.target.value === "one")}>
          <option value="all">All quarters</option>
          <option value="one">Selected: {cut}</option>
        </select>
      </label>
    </div>
    <p>All stocks, including gaps. MAPE is mean absolute percentage error. Positive bias means estimates ran high.</p>
    {single && <small>Watchlist condition: {summary.conditions[cut]}</small>}
    <Table name="Model comparison" columns={["Model", "Scored", "Coverage", ...scoreColumns]}>
      {Object.entries(scores ?? {}).map(([name, s]) => <tr key={name} aria-current={name === model ? "true" : undefined}>
        <th scope="row">{name}</th><td>{s.scored}/{s.attempted}</td><td>{pct(s.coverage)}</td>
        <ScoreCells score={s} />
      </tr>)}
    </Table>
    {selected && <Hypotheses score={selected} />}
    <h3>Matched results for {model}</h3>
    {Object.entries(summary.matched[model] ?? {}).map(([name, match]) =>
      <Matched key={name} model={model} control={name} match={match} cut={single ? cut : undefined} />)}
    {selected && <Diagnostics score={selected} />}
    <p>These results do not authorize a release. <a href="/?tool=learning">Open Learning</a></p>
  </section>;
}
