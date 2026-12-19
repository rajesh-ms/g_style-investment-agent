"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Feedback } from "./feedback";
import { Evidence } from "./evidence";
import { request, type Run } from "./research";

const QUESTION = "How did operating margin change?";
const DEFAULT_TIME = "2026-02-02T00:00:00";

function Answer({ run, onDraft }: { run: Run; onDraft: (dirty: boolean) => void }) {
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
          <div><span>FY1</span><strong>{metrics.fy1_pct}%</strong></div>
          <svg width="44" height="26" viewBox="0 0 44 26" aria-hidden="true">
            <path d="M2 13h38m-10-10 10 10-10 10" />
          </svg>
          <div><span>FY2</span><strong>{metrics.fy2_pct}%</strong></div>
          <div className="delta">
            <span>Change</span>
            <strong>{change.startsWith("-") || change === "0.0" ? "" : "+"}{change} percentage points</strong>
          </div>
        </div>
      )}
      {mismatch ? <p role="alert">Replay could not be verified.</p> : <p>{summary}</p>}
      {verified && <Evidence run={run} onMismatch={() => setMismatch(true)} />}
      <Feedback runId={run.run_id} onDraft={onDraft} />
    </section>
  );
}

export default function ResearchDesk() {
  const [question, setQuestion] = useState(QUESTION);
  const [cutoff, setCutoff] = useState(DEFAULT_TIME);
  const [run, setRun] = useState<Run>();
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(true);
  const [hasDraft, setHasDraft] = useState(false);

  useEffect(() => {
    const id = new URLSearchParams(location.search).get("run");
    if (!id) {
      setPending(false);
      return;
    }
    let active = true;
    request<Run>(`/api/runs/${encodeURIComponent(id)}`)
      .then(saved => {
        if (active) {
          setRun(saved);
          setCutoff(saved.decision_at.replace(/Z$/, ""));
        }
      })
      .catch(error => {
        if (active) setMessage(error.status === 409 ? "Replay could not be verified." :
          "Could not open this run. Check the link and the local server.");
      })
      .finally(() => { if (active) setPending(false); });
    return () => { active = false; };
  }, []);

  async function ask(event: FormEvent) {
    event.preventDefault();
    if (pending) return;
    if (hasDraft && !window.confirm("Discard your unsent feedback and ask another question?")) return;
    setHasDraft(false);
    setRun(undefined);
    setMessage("");
    history.replaceState(null, "", location.pathname);
    if (!/^how did operating margin change\s*\??$/i.test(question.trim().replace(/\s+/g, " "))) {
      setMessage("This demo supports operating margin only.");
      return;
    }
    setPending(true);
    try {
      const result = await request<Run>("/api/runs", {
        intent: "margin_change", decision_at: `${cutoff}Z`,
      });
      setRun(result);
      history.replaceState(null, "", `?run=${result.run_id}`);
    } catch {
      setMessage("Could not save a run. Check the UTC time and local server, then try again.");
    } finally {
      setPending(false);
    }
  }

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
          <span className="demo">Synthetic demo</span>
        </div>
      </header>
      <main className="wrap">
        <div className="row title">
          <h1>Research desk</h1>
          <span className="issuer">Issuer <strong>EXAMPLE-01</strong></span>
        </div>
        <form className="composer" onSubmit={ask}>
          <label htmlFor="question">Research question</label>
          <input id="question" value={question} onChange={e => setQuestion(e.target.value)}
            required disabled={pending} autoComplete="off" />
          <div className="row controls">
            <label>Decision time (UTC)
              <input type="datetime-local" step="1" required value={cutoff}
                onChange={e => setCutoff(e.target.value)} disabled={pending} />
            </label>
            <button className="primary" disabled={pending || !question.trim()}>
              {pending ? "Opening…" : "Ask"}
              <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true">
                <path d="M3 10h14m-6-6 6 6-6 6" />
              </svg>
            </button>
          </div>
        </form>
        <div aria-live="polite" aria-busy={pending}>
          {message && <p role="alert">{message}</p>}
          {run && <Answer key={run.run_id} run={run} onDraft={setHasDraft} />}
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
        <footer>Fictional issuer · Local research only</footer>
      </main>
    </>
  );
}
