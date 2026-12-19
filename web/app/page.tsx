"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Feedback } from "./feedback";
import { Evidence, FilingDetails } from "./evidence";
import { FollowUp, readFollowUp, type FollowUpStudy } from "./desk/FollowUp";
import { Comparison } from "./desk/Comparison";
import { Lab } from "./desk/Lab";
import { Valuation } from "./desk/Valuation";
import { Portfolio } from "./desk/Portfolio";
import { Setups } from "./desk/Setups";
import { Outcomes } from "./desk/Outcomes";
import { Backtest } from "./desk/Backtest";
import { Forecast } from "./desk/Forecast";
import { Monthly } from "./desk/Monthly";
import { Learning } from "./desk/Learning";
import { request, type FilingSet, type Run } from "./research";

const QUESTION = "How did operating margin change?";
const DEFAULT_TIME = "2026-02-02T00:00:00";

async function openSaved(id: string, studyId: string | null) {
  const run = await request<Run>(`/api/runs/${encodeURIComponent(id)}`);
  if (run.run_id !== id) throw new Error("Wrong research run");
  const study = studyId === null ? undefined : await readFollowUp(run, studyId);
  return { run, study };
}

type AnswerProps = {
  run: Run;
  study?: FollowUpStudy;
  onDraft: (dirty: boolean) => void;
  onFollowUpDraft: (dirty: boolean) => void;
};

function Answer({ run, study, onDraft, onFollowUpDraft }: AnswerProps) {
  const [mismatch, setMismatch] = useState(false);
  const { metrics, status, summary } = run.answer;
  const verified = status === "verified" && !mismatch;
  const change = metrics?.delta_pp;

  return (
    <section aria-label="Research answer" className="answer">
      <div className="row">
        <h2>Operating margin</h2>
        <span className={`verdict ${verified ? "verified" : ""}`}>
          {verified ? "Verified" : mismatch || status === "blocked" ? "Blocked" : "Abstained"}
        </span>
      </div>
      <p className="as-of">As of {run.decision_at.replace("T", " ").replace("Z", " UTC")}</p>
      {verified && metrics && change && (
        <div className="comparison">
          <div><span>{run.filing?.periods[0] ?? "FY1"}</span><strong>{metrics.fy1_pct}%</strong></div>
          <svg width="44" height="26" viewBox="0 0 44 26" aria-hidden="true">
            <path d="M2 13h38m-10-10 10 10-10 10" />
          </svg>
          <div><span>{run.filing?.periods[1] ?? "FY2"}</span><strong>{metrics.fy2_pct}%</strong></div>
          <div className="delta">
            <span>Change</span>
            <strong>{change.startsWith("-") || change === "0.0" ? "" : "+"}{change} percentage points</strong>
          </div>
        </div>
      )}
      {mismatch ? <p role="alert">Replay could not be verified.</p> : <p>{summary}</p>}
      {verified && <Evidence run={run} onMismatch={() => setMismatch(true)} />}
      {run.filing && !mismatch && <FilingDetails filing={run.filing} />}
      <Feedback runId={run.run_id} onDraft={onDraft} />
      {status === "verified" && <FollowUp run={run} initialStudy={study} blocked={mismatch}
        renderClaimFeedback={child => child.result.claims.length ? <Lab key={child.study_id} study={child} /> : null}
        onDraft={onFollowUpDraft} onMismatch={() => setMismatch(true)} />}
    </section>
  );
}

const workspaces = [
  { key: "research", name: "Research", panel: MarginDesk },
  { key: "compare", name: "Compare", panel: Comparison },
  { key: "valuation", name: "Valuation", panel: Valuation },
  { key: "portfolio", name: "Portfolio", panel: Portfolio },
  { key: "setups", name: "Setups", panel: Setups },
  { key: "outcomes", name: "Outcomes", panel: Outcomes },
  { key: "backtest", name: "Backtest", panel: Backtest },
  { key: "forecast", name: "Forecast Lab", panel: Forecast },
  { key: "monthly", name: "Monthly selection", panel: Monthly },
  { key: "learning", name: "Learning", panel: Learning },
];

export default function ResearchDesk() {
  const [selected, setSelected] = useState<string>();
  useEffect(() => {
    setSelected(new URLSearchParams(location.search).get("tool") ?? "research");
  }, []);
  const active = workspaces.find(item => item.key === selected);
  return (
    <>
      <header>
        <div className="row wrap">
          <div className="brand">
            <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true">
              <path fill="currentColor" stroke="none" d="M2 12 15 4v6L2 18zm0 10 13-8v6L2 28zm17-10 11-7v6L19 18zm0 10 11-7v6l-11 7z" />
            </svg>
            G-Style Research
          </div>
          <span className="demo">Local research journal</span>
        </div>
        <nav className="wrap tools" aria-label="Research tools">
          {workspaces.map(({ key, name }) => <a key={key} href={key === "research" ? "/" : `/?tool=${key}`}
            aria-current={selected === key ? "page" : undefined}>{name}</a>)}
        </nav>
      </header>
      <main className="wrap workspace">
        {selected === undefined ? <p role="status">Opening…</p> :
          active ? <active.panel /> : <p role="alert">Unknown research tool. Choose a tool above.</p>}
      </main>
    </>
  );
}

function MarginDesk() {
  const [question, setQuestion] = useState(QUESTION);
  const [cutoff, setCutoff] = useState(DEFAULT_TIME);
  const [run, setRun] = useState<Run>();
  const [study, setStudy] = useState<FollowUpStudy>();
  const [parentLink, setParentLink] = useState("");
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(true);
  const [hasDraft, setHasDraft] = useState(false);
  const [followUpDraft, setFollowUpDraft] = useState(false);
  const [catalog, setCatalog] = useState<FilingSet[]>([]);
  const [catalogError, setCatalogError] = useState(false);
  const [source, setSource] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const selected = catalog.find(item => item.set_id === source);
  const archived = run?.filing ?? selected;
  const unavailable = !!source && !selected;

  useEffect(() => {
    if (!hasDraft && !followUpDraft) return;
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [hasDraft, followUpDraft]);

  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const id = params.get("run");
    const studyId = params.get("study");
    let active = true;
    Promise.allSettled([
      request<FilingSet[]>("/api/filing-sets"),
      id ? openSaved(id, studyId) : undefined,
    ]).then(([sets, saved]) => {
      if (!active) return;
      if (sets.status === "fulfilled") setCatalog(sets.value);
      else setCatalogError(true);
      if (saved.status === "fulfilled" && saved.value) {
        const { run, study } = saved.value;
        setRun(run);
        setStudy(study);
        setSource(run.filing?.set_id ?? "");
        setCutoff(run.decision_at.replace(/Z$/, ""));
      } else if (saved.status === "rejected") {
        if (id && studyId !== null) setParentLink(`?run=${encodeURIComponent(id)}`);
        setMessage(saved.reason.status === 409 ? "Replay could not be verified." :
          "Could not open this research. Check the link and the local server.");
      } else if (studyId !== null) {
        setMessage("This follow-up link needs its parent run.");
      } else if (sets.status === "fulfilled") {
        setSource("");
      }
      setLoading(false);
      setPending(false);
    });
    return () => { active = false; };
  }, []);

  function clearAnswer() {
    if ((hasDraft || followUpDraft) && !window.confirm("Discard unsent drafts and leave this run?")) return false;
    setHasDraft(false);
    setFollowUpDraft(false);
    setStudy(undefined);
    setParentLink("");
    setRun(undefined);
    setMessage("");
    history.replaceState(null, "", location.pathname);
    return true;
  }

  async function ask(event: FormEvent) {
    event.preventDefault();
    if (pending || source === null || unavailable || catalogError || !clearAnswer()) return;
    if (!/^how did operating margin change\s*\??$/i.test(question.trim().replace(/\s+/g, " "))) {
      setMessage("This demo supports operating margin only.");
      return;
    }
    setPending(true);
    try {
      const result = await request<Run>("/api/runs", {
        intent: "margin_change", decision_at: `${cutoff}Z`,
        ...(source && { filing_set_id: source }),
      });
      if ((result.filing?.set_id ?? "") !== source) throw new Error("Source mismatch");
      setRun(result);
      history.replaceState(null, "", `?run=${result.run_id}`);
    } catch {
      setMessage(source ? "Could not verify the archived filings. Check the local archive and try again." :
        "Could not save a run. Check the UTC time and local server, then try again.");
    } finally {
      setPending(false);
    }
  }

  return (
    <>
        <div className="row title">
          <h1>Research desk</h1>
          <div className="origin">
            <span>{loading ? "Opening…" : source === null ? "No source selected" :
              archived ? "Historical reconstruction" : "Synthetic demo"}</span>
            {source !== null && <span className="issuer">Issuer <strong>{archived?.issuer ?? "EXAMPLE-01"}</strong></span>}
          </div>
        </div>
        <form className="composer" onSubmit={ask}>
          <label htmlFor="question">Research question</label>
          <input id="question" value={question} onChange={e => setQuestion(e.target.value)}
            required disabled={pending} autoComplete="off" />
          <div className="row controls">
            {catalog.length > 0 && <label>Source
              <select value={source ?? "_choose"} disabled={pending} onChange={e => {
                if (clearAnswer()) setSource(e.target.value);
              }}>
                {source === null && <option disabled value="_choose">Choose a source</option>}
                <option value="">Sample reports</option>
                {unavailable && source && <option disabled value={source}>Saved archive</option>}
                {catalog.map(item => <option key={item.set_id} value={item.set_id}>Archived filings</option>)}
              </select>
            </label>}
            <label>Decision time (UTC)
              <input type="datetime-local" step="1" required value={cutoff}
                onChange={e => {
                  if (!run || clearAnswer()) setCutoff(e.target.value);
                }} disabled={pending || unavailable} />
            </label>
            <button className="primary" disabled={pending || source === null || catalogError || unavailable || !question.trim()}>
              {pending ? "Opening…" : "Ask"}
              <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true">
                <path d="M3 10h14m-6-6 6 6-6 6" />
              </svg>
            </button>
          </div>
        </form>
        <div aria-live="polite" aria-busy={pending}>
          {catalogError && <p role="alert">Could not load the filing catalog. Check the archive and reload.</p>}
          {!loading && source === null && !catalogError && !catalog.length &&
            <button className="link" onClick={() => { clearAnswer(); setSource(""); }}>Use sample reports</button>}
          {unavailable && !catalogError && <p>This saved archive is no longer enabled for new runs.
            <button className="link" onClick={() => { if (clearAnswer()) setSource(""); }}>Return to sample reports</button>
          </p>}
          {message && <p role="alert">{message}</p>}
          {parentLink && <a className="link" href={parentLink}>Parent run</a>}
          {run && <Answer key={run.run_id} run={run} study={study}
            onDraft={setHasDraft} onFollowUpDraft={setFollowUpDraft} />}
        </div>
        {!run && !pending && (
          <section className="guide">
            <h2>Comparing two annual reports</h2>
            <p>Ask the sample question to compare operating income as a share of revenue.
              Only reports available by your decision time count.</p>
            {question !== QUESTION && (
              <button className="link" onClick={() => setQuestion(QUESTION)}>Use sample question</button>
            )}
          </section>
        )}
        <footer>{source !== null && (archived ? "Archived evidence · " : "Fictional issuer · ")}Research only</footer>
    </>
  );
}
