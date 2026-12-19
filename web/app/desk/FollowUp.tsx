import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { request, type Run } from "../research";
import styles from "./followup.module.css";

type Mode = "local" | "copilot";
type Action = "preview" | "submit" | "replay";
type Preview = { preview_digest: string; model: string | null; outbound: object | null };
type Claim = { id: string; kind: string; text: string; refs: string[] };
export type FollowUpStudy = {
  study_id: string;
  kind: "followup";
  parent_id: string;
  parent_digest: string;
  decision_at: string;
  snapshot_digest: string;
  status: string;
  result: {
    question: string;
    mode: Mode;
    model: string | null;
    operation: string;
    claims: Claim[];
    reason: string | null;
    usage: { calls: number; tokens: number | null; latency_ms: number | null; cost: string | null };
  };
};

type Props = {
  run: Run;
  initialStudy?: FollowUpStudy;
  blocked: boolean;
  onDraft: (dirty: boolean) => void;
  onMismatch: () => void;
  renderClaimFeedback?: (study: FollowUpStudy) => ReactNode;
};

class Mismatch extends Error {
  readonly status = 409;
}

function verify(run: Run, study: FollowUpStudy, id?: string) {
  if (run.answer.status !== "verified" || study.kind !== "followup" || !study.study_id ||
      (id !== undefined && study.study_id !== id) || study.parent_id !== run.run_id ||
      study.parent_digest !== run.snapshot_digest || study.decision_at !== run.decision_at ||
      !study.snapshot_digest) {
    throw new Mismatch();
  }
  return study;
}

export async function readFollowUp(run: Run, id: string, replay = false) {
  if (!id || id === "." || id === "..") throw new Mismatch();
  const url = `/api/desk/studies/${encodeURIComponent(id)}`;
  const study = await request<FollowUpStudy>(replay ? `${url}/replay` : url, replay ? {} : undefined);
  return verify(run, study, id);
}

function label(value: string) {
  return value.charAt(0).toUpperCase() + value.slice(1).replaceAll("_", " ");
}

function focusOnMount(node: HTMLElement | null) {
  node?.focus();
}

function Findings({ study }: { study: FollowUpStudy }) {
  const { question, mode, model, operation, claims, reason, usage } = study.result;
  return (
    <>
      <div className="row">
        <h3>{question}</h3>
        <span className={`verdict ${study.status === "verified" ? "verified" : ""}`}>{label(study.status)}</span>
      </div>
      <small>{label(operation)} · {mode === "local" ? "Local only" : `Copilot · ${model}`}</small>
      {claims.map(claim => (
        <div key={claim.id} className={styles.claim}>
          <h4>{label(claim.kind)}</h4>
          <p>{claim.text}</p>
          {claim.refs.map(ref => <code key={ref}>{ref}</code>)}
        </div>
      ))}
      {reason && <p><strong>Limitation:</strong> {reason}</p>}
      <small className={styles.usage}>
        Recorded usage: {usage.calls} model {usage.calls === 1 ? "call" : "calls"} · Tokens: {usage.tokens ?? "unknown"}
        {" · "}Latency: {usage.latency_ms == null ? "unknown" : `${usage.latency_ms} ms`} · Cost: {usage.cost ?? "unknown"}
      </small>
    </>
  );
}

export function FollowUp({ run, initialStudy, blocked, onDraft, onMismatch, renderClaimFeedback }: Props) {
  const [study, setStudy] = useState(initialStudy);
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState<Mode>("local");
  const [preview, setPreview] = useState<Preview>();
  const [retryId, setRetryId] = useState<string>();
  const [pending, setPending] = useState<Action>();
  const [error, setError] = useState("");
  const [matched, setMatched] = useState(false);
  const active = useRef(false);
  const parent = `?run=${encodeURIComponent(run.run_id)}`;
  const input = { run_id: run.run_id, question: question.trim(), mode };

  // A response from a run the reader left must never replace the current URL or draft.
  useLayoutEffect(() => {
    active.current = !blocked;
    return () => { active.current = false; };
  }, [blocked]);

  function edit(text: string, nextMode: Mode) {
    if (study) history.replaceState(null, "", parent);
    setStudy(undefined);
    setPreview(undefined);
    setRetryId(undefined);
    setError("");
    setMatched(false);
    setQuestion(text);
    setMode(nextMode);
    onDraft(!!text.trim());
  }

  async function perform(action: Action) {
    if (pending || blocked) return;
    setPending(action);
    setError("");
    setMatched(false);
    try {
      if (action === "replay" && study) {
        const saved = await readFollowUp(run, study.study_id, true);
        if (!active.current) return;
        if (saved.snapshot_digest !== study.snapshot_digest) throw new Mismatch();
        setStudy(saved);
        setMatched(true);
      } else if (action === "preview") {
        const review = await request<Preview>("/api/desk/followups/preview", input);
        if (!active.current) return;
        if (!review.preview_digest || (mode === "copilot"
          ? !review.model || !review.outbound || typeof review.outbound !== "object"
          : review.model !== null || review.outbound !== null)) throw new Error("Invalid preview");
        setPreview(review);
      } else if (action === "submit" && preview) {
        const submission_id = retryId ?? crypto.randomUUID();
        setRetryId(submission_id);
        const saved = await request<FollowUpStudy>("/api/desk/followups", {
          ...input, preview_digest: preview.preview_digest, submission_id,
        });
        if (!active.current) return;
        verify(run, saved);
        if (saved.result.mode !== mode || saved.result.question !== input.question ||
            saved.result.model !== preview.model) throw new Mismatch();
        history.replaceState(null, "", `${parent}&study=${encodeURIComponent(saved.study_id)}`);
        setStudy(saved);
        setPreview(undefined);
        setRetryId(undefined);
        setQuestion("");
        setMode("local");
        onDraft(false);
      }
    } catch (failure) {
      if (!active.current) return;
      if (failure instanceof Mismatch || (failure instanceof Response &&
          (failure.status === 409 || failure.status === 404))) {
        onMismatch();
      } else {
        setError(action === "submit" ? "Save not confirmed. Retry to check the same submission." :
          action === "replay" ? "Could not replay this follow-up. Check the local server and retry." :
          "Could not preview this question. Check the question and selected mode, then retry.");
      }
    } finally {
      if (active.current) setPending(undefined);
    }
  }

  if (blocked) return (
    <div className={styles.followUp}>
      {question && <label>Unsent follow-up<textarea value={question} readOnly /></label>}
      <a className="link" href={parent}>Parent run</a>
    </div>
  );

  return (
    <section className={styles.followUp} aria-label="Follow-up" aria-busy={!!pending}>
      <label>Follow-up question
        <textarea rows={2} maxLength={500} value={question} disabled={!!pending} aria-describedby="follow-up-help"
          onChange={event => edit(event.target.value, mode)} />
      </label>
      <small id="follow-up-help">Try “Why did operating margin change?” or “Show the calculation”.</small>
      <div className="row controls">
        <label>Follow-up mode
          <select value={mode} disabled={!!pending} onChange={event => edit(question, event.target.value as Mode)}>
            <option value="local">Local only</option>
            <option value="copilot">Copilot</option>
          </select>
        </label>
        {!preview && <button className="primary" disabled={!!pending || !input.question}
          onClick={() => perform("preview")}>
          {pending === "preview" ? "Preparing preview…" : "Preview follow-up"}
        </button>}
      </div>
      {mode === "copilot" && <p>Copilot may send data off this device. Review the payload before confirming.</p>}
      {preview && <div className="proof">
        <h3 tabIndex={-1} ref={focusOnMount}>
          {mode === "local" ? "Local preview" : "Copilot preview"}
        </h3>
        {mode === "local" ? <p>{input.question}<br />Uses this saved run without a model call.</p> :
          <>
            <p>Model: <strong>{preview.model}</strong></p>
            <pre aria-label="Outbound payload">{JSON.stringify(preview.outbound, null, 2)}</pre>
          </>}
        <button className="primary" disabled={!!pending} onClick={() => perform("submit")}>
          {pending === "submit" ? "Saving…" : retryId ? "Retry follow-up" : "Confirm follow-up"}
        </button>
      </div>}
      {error && <p role="alert" tabIndex={-1} ref={focusOnMount}>{error}</p>}
      {study && <section className={styles.result} aria-label="Follow-up answer"
        tabIndex={-1} ref={study.study_id === initialStudy?.study_id ? undefined : focusOnMount}>
        <Findings study={study} />
        {renderClaimFeedback?.(study)}
        <div className="row">
          <a className="link" href={parent}>Parent run</a>
          <button className="link" disabled={!!pending} onClick={() => perform("replay")}>
            {pending === "replay" ? "Checking follow-up…" : "Replay follow-up"}
          </button>
        </div>
        {matched && <p role="status">Follow-up replay matched.</p>}
      </section>}
    </section>
  );
}
