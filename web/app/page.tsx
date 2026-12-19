"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Feedback } from "./feedback";
import { Evidence, FilingDetails } from "./evidence";
import { request, type FilingSet, type Run } from "./research";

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
  const [catalog, setCatalog] = useState<FilingSet[]>([]);
  const [catalogError, setCatalogError] = useState(false);
  const [source, setSource] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const selected = catalog.find(item => item.set_id === source);
  const archived = run?.filing ?? selected;
  const unavailable = !!source && !selected;

  useEffect(() => {
    const id = new URLSearchParams(location.search).get("run");
    let active = true;
    Promise.allSettled([
      request<FilingSet[]>("/api/filing-sets"),
      id ? request<Run>(`/api/runs/${encodeURIComponent(id)}`) : undefined,
    ]).then(([sets, saved]) => {
      if (!active) return;
      if (sets.status === "fulfilled") setCatalog(sets.value);
      else setCatalogError(true);
      if (saved.status === "fulfilled" && saved.value) {
        setRun(saved.value);
        setSource(saved.value.filing?.set_id ?? "");
        setCutoff(saved.value.decision_at.replace(/Z$/, ""));
      } else if (saved.status === "rejected") {
        setMessage(saved.reason.status === 409 ? "Replay could not be verified." :
          "Could not open this run. Check the link and the local server.");
      } else if (sets.status === "fulfilled") {
        setSource("");
      }
      setLoading(false);
      setPending(false);
    });
    return () => { active = false; };
  }, []);

  function clearAnswer() {
    if (hasDraft && !window.confirm("Discard your unsent feedback and leave this run?")) return false;
    setHasDraft(false);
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
      <header>
        <div className="row wrap">
          <div className="brand">
            <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true">
              <path fill="currentColor" stroke="none" d="M2 12 15 4v6L2 18zm0 10 13-8v6L2 28zm17-10 11-7v6L19 18zm0 10 11-7v6l-11 7z" />
            </svg>
            G-Style Research
          </div>
          <span className="demo">{loading ? "Opening…" : source === null ? "No source selected" :
            archived ? "Historical reconstruction" : "Synthetic demo"}</span>
        </div>
      </header>
      <main className="wrap">
        <div className="row title">
          <h1>Research desk</h1>
          {source !== null && <span className="issuer">Issuer <strong>{archived?.issuer ?? "EXAMPLE-01"}</strong></span>}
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
        <footer>{source !== null && (archived ? "Archived evidence · " : "Fictional issuer · ")}Local research only</footer>
      </main>
    </>
  );
}
