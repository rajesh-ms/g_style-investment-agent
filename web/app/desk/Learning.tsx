"use client";

import { useEffect, useRef, useState } from "react";
import { request } from "../research";
import { Metric } from "./Metric";
import styles from "./learning.module.css";

const endpoint = "/api/desk/learning";
const route = "/?tool=learning";
const protocols = {
  single: "Single analyst", parallel: "Sealed parallel", targeted: "Targeted questions", challenger: "Challenger",
};
type Protocol = keyof typeof protocols;
const arms = Object.keys(protocols) as Protocol[];
type Inputs = {
  comparison_id: string; additional_ids: string[]; repetitions: number; calls: number; mode: "local" | "copilot";
};
type Comparison = { study_id: string; decision_at: string; issuers: string[]; shock_pp: string };
type Case = Comparison & {
  snapshot_digest: string; parent_digest: string; refs: string[]; margins_pct: (string | null)[];
  base: string[]; disputed: string[]; gap: string | null;
};
type Slot = { protocol: Protocol; case: number; repetition: number };
type Plan = {
  inputs: Inputs; preview_digest: string; model: string | null; cases: Case[]; version: string; grader: string;
  order: Slot[]; budget: { calls: number; seconds: number; repairs: number };
  outbound: (Record<Protocol, object[]> | null)[] | null;
};
type Usage = { calls: number | null; tokens: number | null; repairs: number | null; cost: "0" | null; latency_ms: number | null };
type Totals = Usage & {
  attempts: number; covered: number; blocked: number; failures: number; abstentions: number;
  unsupported: number; disputes: number; resolved_disputes: number; regressions: number; introduced_errors: number;
  gained_disputes: number; lost_disputes: number;
};
type Trial = Slot & {
  run_id: string; snapshot_digest: string; baseline_id: string; model: string | null;
  status: "failed" | "blocked" | "completed"; reason: string | null; usage: Usage; prompt_digest: string | null;
  grade: { cause: string | null; finding: string; selected: string[]; missing: string[]; unsupported: boolean };
  regression: boolean; difference: { covered: number; calls: number | null; tokens: number | null; latency_ms: number | null };
  attempts: { actor: string; kind: string; outcome: string; repair: boolean; tokens: number | null }[];
  exchange: { actor: string; kind: string; text: string; run_id: string; snapshot_digest: string }[];
};
type Study = {
  study_id: string; kind: "learning"; parent_id: string; parent_digest: string; snapshot_digest: string;
  created_at: string; status: string; result: Plan & Totals & {
    run_id: string; status: string; trials: Trial[]; protocols: Record<Protocol, Totals>;
  };
};
type Cohort = {
  total: number; pending: number; expired: number; abstained: number; resolved: number; process_failed: number;
  coverage: string | null; brier: string | null; mean_net_return: string | null; mean_excess_return: string | null;
  first_session: string | null; last_session: string | null; setup_count: number; expectancy: string | null;
};
type Score = { n: number; draft_correct: number; failures: number; coverage: string; published_errors: number };
type Unfinished = {
  submission_id: string; preview_digest: string; inputs: Inputs; model: string | null;
  scheduled: number; recorded: number; failures: number; unconfirmed: Slot | null;
};
type Context = {
  unfinished: Unfinished[];
  comparisons: Comparison[];
  followups: { study_id: string; parent_id: string; decision_at: string }[];
  holdouts: { candidate_id: string; study_id: string; mode: string | null; model: string | null;
    status: string; scores: { baseline: Score; candidate: Score } | null }[] | null;
  outcomes: Record<"forward" | "historical" | "simulated", Cohort> | null;
};

const utc = (value: string) => value.replace("T", " ").replace(/Z$/, " UTC");
const focus = (node: HTMLElement | null) => node?.focus();
const signed = (value: number | null) => value === null ? "unknown" : value > 0 ? `+${value}` : String(value);
const fraction = (value: string | null) => value === null ? "unavailable" :
  Number(value).toLocaleString("en-US", { style: "percent", maximumFractionDigits: 2 });

function checkPlan(plan: Plan, input: Inputs) {
  const ids = [input.comparison_id, ...input.additional_ids];
  if (!plan.preview_digest || plan.inputs.mode !== input.mode || plan.inputs.repetitions !== input.repetitions ||
      plan.budget.calls !== input.calls || plan.cases.length !== ids.length ||
      plan.cases.some((c, i) => c.study_id !== ids[i]) || plan.order.length !== ids.length * input.repetitions * 4 ||
      (input.mode === "local" ? plan.model !== null || plan.outbound !== null :
        !plan.model || plan.cases.some((c, i) => !c.gap && arms.some(p => !plan.outbound?.[i]?.[p].length)))) {
    throw new Error();
  }
}

function verify(study: Study, id?: string) {
  const r = study.result;
  if (study.kind !== "learning" || !study.study_id || !study.snapshot_digest || (id && study.study_id !== id) ||
      study.parent_id !== r.cases[0].study_id || study.parent_digest !== r.cases[0].parent_digest ||
      study.status !== r.status || r.attempts !== r.order.length || r.trials.length !== r.attempts) throw new Error();
  checkPlan(r, r.inputs);
  r.trials.forEach((t, i) => {
    const s = r.order[i];
    if (t.case !== s.case || t.protocol !== s.protocol || t.repetition !== s.repetition || t.model !== r.model ||
        t.snapshot_digest !== r.cases[t.case - 1].snapshot_digest ||
        t.exchange.some(m => m.run_id !== t.run_id || m.snapshot_digest !== t.snapshot_digest)) throw new Error();
  });
  return study;
}

async function read(id: string, replay = false) {
  if (!/^[\da-f-]{36}$/i.test(id)) throw new Error();
  const url = `/api/desk/studies/${id}`;
  return verify(await request<Study>(replay ? `${url}/replay` : url, replay ? {} : undefined), id);
}

function Cases({ plan }: { plan: Plan }) {
  return <>
    {plan.cases.map((item, i) => <div key={item.study_id} className={styles.section}>
      <div className="row">
        <h3>Case {i + 1} · A changes by {item.shock_pp} pp</h3>
        <a className="link" href={`/?tool=compare&record=${item.study_id}`}>Open comparison {i + 1}</a>
      </div>
      <small>{utc(item.decision_at)}</small>
      <p>{item.issuers.map((name, j) =>
        `${"ABC"[j]}: ${name} ${item.margins_pct[j] === null ? "unavailable" : item.margins_pct[j] + "%"}`).join(" · ")}</p>
      <p>{item.gap ?? `Base: ${item.base.join(" and ")}. Disputed: ${item.disputed.join(" and ")}.`}</p>
      <details><summary>Frozen evidence</summary>
        <small>Comparison receipt: {item.parent_digest}</small>
        <small>Snapshot: {item.snapshot_digest}</small>
        {item.refs.map(ref => <code key={ref}>{ref}</code>)}
      </details>
    </div>)}
    <small>{plan.version} · Grader {plan.grader} · {plan.budget.calls} calls, {plan.budget.seconds} seconds
      and {plan.budget.repairs} repairs at most per trial.</small>
  </>;
}

function UsageLine({ usage: u }: { usage: Usage }) {
  return <small>{u.calls ?? "unknown"} model calls · {u.repairs ?? "unknown"} repairs · Tokens: {u.tokens ?? "unknown"}
    {" · "}{u.latency_ms === null ? "Latency unknown" : `${u.latency_ms} ms`}
    {" · "}Cost: {u.cost ?? "unknown"}</small>;
}

function Findings({ study }: { study: Study }) {
  const r = study.result;
  const interrupted = r.trials.filter(t => t.reason === "interrupted").length;
  return <>
    <h2>{r.covered} of {r.attempts} trials checked both scenarios</h2>
    <p>{r.model ? `Copilot · ${r.model}` : "Local rehearsal · fixed rules, no model"} · Saved {utc(study.created_at)}</p>
    <p>{r.failures} failed · {r.blocked} blocked · {r.abstentions} abstained · {r.regressions} regressions</p>
    {interrupted > 0 && <p>Interrupted trials: {interrupted}. These count as failures and were not sent again.</p>}
    <UsageLine usage={r} />
    <p>Coverage counts all scheduled trials. A resolved dispute means the checks exposed a tie or reversal.
      Neither projection is verified.</p>
    <table aria-label="Protocol comparison">
      <thead><tr><th>Protocol</th><th>Covered</th><th>Resolved</th><th>Failed</th><th>Regressions</th></tr></thead>
      <tbody>{arms.map(p => {
        const arm = r.protocols[p];
        return <tr key={p}>
          <th scope="row">{protocols[p]}</th>
          <Metric label="Covered">{arm.covered}/{arm.attempts}</Metric>
          <Metric label="Resolved">{arm.disputes ? `${arm.resolved_disputes}/${arm.disputes}` : "None"}</Metric>
          <Metric label="Failed">{arm.failures}</Metric>
          <Metric label="Regressions">{arm.regressions}</Metric>
        </tr>;
      })}</tbody>
    </table>
    <details>
      <summary>Errors, abstentions and usage by protocol</summary>
      <p>Unsupported means one check alone suggests a unique leader that the other check contests.
        This measures selection risk, not a published claim.</p>
      {arms.map(p => {
        const arm = r.protocols[p];
        return <div key={p}>
          <p><strong>{protocols[p]}</strong> · {arm.unsupported} unsupported · {arm.introduced_errors} introduced errors
            {" · "}{arm.abstentions} abstained · {arm.blocked} blocked</p>
          {p !== "single" && <small>Disputes versus single analyst: {arm.gained_disputes} gained, {arm.lost_disputes} lost.</small>}
          <UsageLine usage={arm} />
        </div>;
      })}
    </details>
    <Cases plan={r} />
    <div className={styles.section}>
      <h3>Trial order</h3>
      <p>Each difference compares the same case and repetition with the single analyst. Open a trial for its evidence.</p>
      <ol aria-label="Trial order">
        {r.trials.map(t => <li key={t.run_id}>
          <details>
            <summary>
              Case {t.case} · Repeat {t.repetition} · {protocols[t.protocol]}
              <span>{t.regression && "Regression · "}{t.status === "completed" ?
                t.grade.selected.join(" + ") || "Abstained" : t.reason === "interrupted" ?
                  "failed · interrupted" : t.status}{t.grade.cause && ` · ${t.grade.cause}`}</span>
            </summary>
            <p>{t.grade.finding} {t.grade.unsupported && "A unique lead would be unsupported."}</p>
            {t.protocol !== "single" && <p>Compared with trial {1 + r.trials.findIndex(b => b.run_id === t.baseline_id)}:
              {" "}coverage {signed(t.difference.covered)}, calls {signed(t.difference.calls)},
              tokens {signed(t.difference.tokens)}, latency {signed(t.difference.latency_ms)} ms.</p>}
            <UsageLine usage={t.usage} />
            {t.exchange.map((m, i) => <p key={i}><strong>{m.actor} · {m.kind}:</strong> {m.text}</p>)}
            {t.attempts.map((a, i) => <small key={i}>Call {i + 1} · {a.actor} · {a.kind}
              {a.repair && " repair"} · {a.outcome} · Tokens: {a.tokens ?? "unknown"}</small>)}
            <small>Run: {t.run_id}</small>
            {t.prompt_digest && <small>Prompt digest: {t.prompt_digest}</small>}
          </details>
        </li>)}
      </ol>
      <details><summary>Review receipt and prompts</summary>
        <small>Study: {study.study_id}</small><small>Receipt: {study.snapshot_digest}</small>
        {r.outbound ? <pre tabIndex={0}>{JSON.stringify(r.outbound, null, 2)}</pre> : <p>No outbound requests.</p>}
      </details>
    </div>
  </>;
}

const cohorts = { forward: "Forward shadow", historical: "Historical simulation", simulated: "Simulated clock" };

function JournalContext({ context }: { context: Context }) {
  return <section className="answer" aria-label="Separate evidence">
    <h2>Elsewhere in this journal</h2>
    <p>Current results, separate from the frozen review. A favorable return cannot repair a failed process.
      Small samples are descriptive only.</p>
    <div className={styles.section}>
      <h3>Held-out cases</h3>
      {!context.holdouts ? <p>Correction history unavailable.</p> : context.holdouts.length === 0 ?
        <p>No correction lab evaluations yet. Insufficient sample.</p> :
        context.holdouts.map(h => <div key={h.candidate_id}>
          <p><strong>Candidate {h.candidate_id.slice(0, 8)}</strong> · {h.status}
            {h.mode && (h.mode === "replay" ? " · Offline rehearsal" : ` · Copilot ${h.model}`)}</p>
          {h.scores ? (["baseline", "candidate"] as const).map(side => {
            const s = h.scores![side];
            return <small key={side}>{side}: {s.draft_correct}/{s.n} drafts correct · Coverage {fraction(s.coverage)}
              {" · "}{s.failures} failures · {s.published_errors} published errors</small>;
          }) : <small>Evaluation pending. No score yet.</small>}
        </div>)}
    </div>
    {context.outcomes ? (Object.keys(cohorts) as (keyof typeof cohorts)[]).map(key => {
      const c = context.outcomes![key];
      return <div className={styles.section} key={key}>
        <h3>{cohorts[key]}</h3>
        <p>{c.resolved} of {c.total} resolved · {c.pending} pending · {c.expired} expired · {c.abstained} abstained</p>
        {c.resolved < 2 && <small>Insufficient sample: fewer than two resolved forecasts.</small>}
        <small>Process failures: {c.process_failed} · Coverage: {fraction(c.coverage)} · Brier: {c.brier ?? "unavailable"}</small>
        {c.resolved > 0 && <small>{c.first_session} to {c.last_session} · Mean net return {fraction(c.mean_net_return)}
          {" · "}Excess {fraction(c.mean_excess_return)} · Simulated fills: {c.setup_count}
          {" · "}Expectancy: {fraction(c.expectancy)}</small>}
      </div>;
    }) : <p>Outcome history could not be verified. Counts and scores are unavailable.</p>}
    <a className="link" href="/?tool=outcomes">Inspect outcomes</a>
    <div className={styles.section}>
      <h3>Investigate a claim</h3>
      <p>Only the correction lab can propose a change. Open a saved follow-up to report a claim.
        These results grant no release authority.</p>
      {context.followups.length ? context.followups.map(f =>
        <a className="link" key={f.study_id} href={`/?run=${f.parent_id}&study=${f.study_id}`}>
          Correction lab · {utc(f.decision_at)} · {f.study_id.slice(0, 8)}
        </a>) : <a className="link" href="/">Save a follow-up on the research desk</a>}
    </div>
  </section>;
}

function option(c: Comparison) {
  return <option key={c.study_id} value={c.study_id}>
    {c.issuers.join(", ")} · {c.shock_pp} pp · {utc(c.decision_at)} · {c.study_id.slice(0, 8)}
  </option>;
}

export function Learning() {
  const [context, setContext] = useState<Context>();
  const [input, setInput] = useState<Inputs>({
    comparison_id: "", additional_ids: [], repetitions: 2, calls: 8, mode: "local",
  });
  const [plan, setPlan] = useState<Plan>();
  const [submission, setSubmission] = useState("");
  const [study, setStudy] = useState<Study>();
  const [matched, setMatched] = useState(false);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const active = useRef(false);

  useEffect(() => {
    active.current = true;
    let cancelled = false;
    const params = new URLSearchParams(location.search);
    const record = params.get("record");
    Promise.allSettled([
      request<Context>(`${endpoint}/context`),
      record === null ? undefined : read(record),
    ]).then(([journal, saved]) => {
      if (cancelled) return;
      if (journal.status === "fulfilled") setContext(journal.value);
      if (saved.status === "rejected") {
        setError("Saved review could not be verified. Check the link or choose another comparison.");
      } else if (saved.value) {
        setStudy(saved.value);
        setInput({ ...saved.value.result.inputs, mode: "local" });
      } else {
        setInput(current => ({ ...current, comparison_id: params.get("comparison") ?? "" }));
      }
      setBusy(false);
    });
    return () => { cancelled = true; active.current = false; };
  }, []);

  useEffect(() => {
    if (!submission || !plan) return;
    function warn(e: BeforeUnloadEvent) { e.preventDefault(); e.returnValue = ""; }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [submission, plan]);

  const comparisons = context?.comparisons ?? [];
  const others = comparisons.filter(c => c.study_id !== input.comparison_id);
  const ready = !!input.comparison_id && input.additional_ids.length <= 2;
  function edit(change: Partial<Inputs>) {
    const next = { ...input, ...change };
    history.replaceState(null, "", next.comparison_id ?
      `${route}&comparison=${encodeURIComponent(next.comparison_id)}` : route);
    setInput(next);
    setStudy(undefined);
    setPlan(undefined);
    setError("");
    setSubmission("");
    setMatched(false);
  }

  async function perform(action: "preview" | "submit" | "replay", retry?: Unfinished) {
    if (busy) return;
    setBusy(true);
    setMatched(false);
    setError("");
    try {
      if (action === "preview") {
        const draft = retry?.inputs ?? input;
        edit(draft);
        const preview = await request<Plan>(`${endpoint}/preview`, draft);
        if (!active.current) return;
        checkPlan(preview, draft);
        if (retry) {
          if (!retry.submission_id || preview.preview_digest !== retry.preview_digest) throw new Error();
          setSubmission(retry.submission_id);
        }
        setPlan(preview);
      } else if (action === "submit" && plan) {
        const id = submission || crypto.randomUUID();
        setSubmission(id);
        const saved = verify(await request<Study>(endpoint, {
          ...input, submission_id: id, preview_digest: plan.preview_digest,
        }));
        if (!active.current) return;
        checkPlan(saved.result, input);
        if (saved.result.run_id !== id || saved.result.preview_digest !== plan.preview_digest ||
            saved.result.model !== plan.model) throw new Error();
        history.replaceState(null, "", `${route}&record=${saved.study_id}`);
        setContext(c => c && { ...c, unfinished: c.unfinished.filter(u => u.submission_id !== id) });
        setStudy(saved);
        setPlan(undefined);
        setSubmission("");
      } else if (action === "replay" && study) {
        const saved = await read(study.study_id, true);
        if (!active.current) return;
        if (saved.snapshot_digest !== study.snapshot_digest) throw new Error();
        setStudy(saved);
        setMatched(true);
      }
    } catch (failure) {
      if (!active.current) return;
      setStudy(undefined);
      if (action === "submit" && (failure instanceof TypeError || failure instanceof Response && failure.status >= 500)) {
        setError("Save not confirmed. Retry the same submission to finish any trials that have not started.");
      } else {
        setPlan(undefined);
        setSubmission("");
        setError(action === "replay" ? "Replay could not be verified. Check the journal before continuing." :
          "Review could not be verified. Choose distinct comparisons with different evidence or shocks and preview again.");
      }
    } finally {
      if (active.current) setBusy(false);
    }
  }

  if (busy && !context && !study && !input.comparison_id) return <p role="status">Opening learning review…</p>;
  return <div className={styles.desk} aria-busy={busy}>
    {!!context?.unfinished.length && !plan && !study && <section className="answer" aria-label="Unfinished reviews">
      <h2>Unfinished reviews</h2>
      {context.unfinished.map(u => <div className={styles.section} key={u.submission_id}>
        <p>{u.model ?? "Local rehearsal"} · {u.recorded} of {u.scheduled} trials recorded · {u.failures} failed</p>
        {u.unconfirmed && <p>Case {u.unconfirmed.case} · Repeat {u.unconfirmed.repetition} · {protocols[u.unconfirmed.protocol]}:
          no outcome yet. If interrupted, this trial will count as failed and won’t run again.</p>}
        <button className="link" disabled={busy} onClick={() => perform("preview", u)}>
          Preview retry · {u.submission_id.slice(0, 8)}
        </button>
      </div>)}
    </section>}
    <form className="composer" aria-label="Learning review" onSubmit={e => {
      e.preventDefault();
      if (ready && !plan) void perform("preview");
    }}>
      <h2>Learning review</h2>
      <p>Did peer review catch a tie or reversal the single analyst missed? Compare four ways to check the same operating margins.</p>
      {!context && <p role="alert">Journal context unavailable. Check the local server and reload.</p>}
      {!comparisons.length && !input.comparison_id ?
        <p><a className="link" href="/?tool=compare">Save a comparison</a> to start a review.</p> :
        <fieldset disabled={busy} className={styles.fields}>
          <label>Saved comparison
            <select required value={input.comparison_id} onChange={e => edit({ comparison_id: e.target.value, additional_ids: [] })}>
              <option value="" disabled>Choose a recent comparison</option>
              {input.comparison_id && !comparisons.some(c => c.study_id === input.comparison_id) &&
                <option value={input.comparison_id}>Linked comparison · {input.comparison_id}</option>}
              {comparisons.map(option)}
            </select>
          </label>
          {input.comparison_id && (others.length > 0 || input.additional_ids.length > 0) &&
            <label>Additional comparisons (optional, up to two)
              <select multiple size={Math.min(4, Math.max(2, others.length))} value={input.additional_ids}
                onChange={e => edit({ additional_ids: Array.from(e.target.selectedOptions, o => o.value) })}>
                {others.map(option)}
                {input.additional_ids.filter(id => !others.some(c => c.study_id === id)).map(id =>
                  <option value={id} key={id}>Saved case · {id}</option>)}
              </select>
            </label>}
          {input.additional_ids.length > 2 && <p role="alert">Choose at most two additional cases.</p>}
          <div className={styles.controls}>
            <label>Review mode
              <select value={input.mode} onChange={e => edit({ mode: e.target.value as Inputs["mode"] })}>
                <option value="local">Local rehearsal (no model)</option>
                <option value="copilot">Copilot</option>
              </select>
            </label>
            <label>Repetitions
              <select value={input.repetitions} onChange={e => edit({ repetitions: Number(e.target.value) })}>
                {[1, 2, 3, 4].map(n => <option key={n}>{n}</option>)}
              </select>
            </label>
            <label>Call limit per trial
              <select value={input.calls} onChange={e => edit({ calls: Number(e.target.value) })}>
                {[1, 2, 3, 4, 5, 6, 7, 8].map(n => <option key={n}>{n}</option>)}
              </select>
            </label>
          </div>
          {input.mode === "copilot" && <small>Copilot may forward data off this device. Check every input before confirming.</small>}
          {!plan && <button className="primary" disabled={!ready} type="submit">
            {busy && !study ? "Preparing preview…" : "Preview trials"}
          </button>}
        </fieldset>}
    </form>
    {error && <p role="alert" tabIndex={-1} ref={focus}>{error}</p>}
    {plan && <section className="answer" aria-label="Trial preview">
      <h2 tabIndex={-1} ref={focus}>{plan.order.length} trials · {plan.model ?? "Local rehearsal"}</h2>
      {submission && <p>Retrying keeps recorded outcomes. Only trials that have not started can run.</p>}
      <p>Single analyst, sealed parallel reviews, targeted questions and challenger. The starting protocol rotates.</p>
      <Cases plan={plan} />
      {plan.outbound ? <>
        <h3>Copilot may send these requests off this device</h3>
        <p>At most {plan.order.length * plan.budget.calls} calls. Monetary cost unknown. Later checks depend on earlier
          choices. Repetitions and repairs reuse these inputs.</p>
        <pre className="proof" aria-label="Possible Copilot requests" tabIndex={0}>{JSON.stringify(plan.outbound, null, 2)}</pre>
      </> : <p>{plan.model ? "No eligible cases. All trials will be recorded as blocked." :
        "Fixed rules only. This rehearsal does not measure model performance."}</p>}
      <button className="primary" disabled={busy} onClick={() => perform("submit")}>
        {busy ? "Recording trials…" : submission ? "Retry submission" : plan.outbound ?
          "Confirm Copilot trials" : plan.model ? "Record blocked trials" : "Run local rehearsal"}
      </button>
    </section>}
    {study && <section className="answer" aria-label="Learning results" ref={focus} tabIndex={-1}>
      <Findings study={study} />
      <button className="link" disabled={busy} onClick={() => perform("replay")}>Replay review</button>
      {matched && <p role="status">Replay matched the saved review.</p>}
    </section>}
    {context && <JournalContext context={context} />}
  </div>;
}
